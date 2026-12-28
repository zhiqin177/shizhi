import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from app.core.config import ALLOWED_MODEL, secret_in
from app.schemas.contracts import Account, Accounts, Wallet, Window
from app.tools.process import client, executable, version

PATCH = Path(__file__).with_name("harness.yml")
_dispatch_check = ContextVar("dispatch_check", default=None)


@contextmanager
def guard_dispatch(check):
    """Recheck this job only, including after asynchronous transport setup."""
    check()
    token = _dispatch_check.set(check)
    try:
        yield
    finally:
        _dispatch_check.reset(token)


def check_dispatch():
    if check := _dispatch_check.get():
        check()


def inspect_chatgpt(exe: str, emit):
    with client([exe, "app-server", "--stdio"], 16) as pipe:
        pipe.rpc(
            1,
            "initialize",
            {"clientInfo": {"name": "shizhi", "title": "Shizhi", "version": "2.0.0+rc12"}},
        )
        pipe.send({"method": "initialized", "params": {}})
        account = pipe.rpc(2, "account/read", {"refreshToken": False}).get("account")
        if not account:
            return emit("signed_out", "请先在官方 Codex 客户端登录 ChatGPT。", authenticated=False)
        if account.get("type") != "chatgpt":
            return emit(
                "other_auth", "当前不是 ChatGPT 订阅登录，不会使用其他凭据。", authenticated=False
            )
        plan = account.get("planType")
        if (
            not isinstance(plan, str)
            or not re.fullmatch("[a-zA-Z0-9_.-]{1,32}", plan)
            or secret_in(plan)
        ):
            plan = None
        evidence = {"authenticated": True, "plan": plan}
        try:
            limits = pipe.rpc(3, "account/rateLimits/read", {})
            bucket = (
                (limits.get("rateLimitsByLimitId") or {}).get("codex") or limits.get("rateLimits") or {}
            )
            windows = [
                Window(
                    minutes=w["windowDurationMins"],
                    used_percent=w["usedPercent"],
                    resets_at=w.get("resetsAt"),
                )
                for w in (bucket.get("primary"), bucket.get("secondary"))
                if w
            ]
            evidence["windows"] = windows
            if (
                bucket.get("rateLimitReachedType")
                or bucket.get("spendControlReached")
                or any(w.used_percent >= 100 for w in windows)
            ):
                return emit("exhausted", "已达当前限额。等待重置，不会使用额外积分。", **evidence)
            if not windows:
                return emit("unknown", "已登录，但没有返回可核对的用量窗口。", **evidence)
            models = pipe.rpc(4, "model/list", {"limit": 50}).get("data", [])
            default = next((x["model"] for x in models if x.get("isDefault")), "")
            if default and ALLOWED_MODEL.fullmatch(default) and not secret_in(default):
                evidence["model"] = default
            if not evidence.get("model"):
                return emit("unknown", "账户已登录，未能核实可用模型。", **evidence)
            return emit("available", "当前订阅有剩余额度，尚未发起推理。", **evidence)
        except (TimeoutError, ValueError, OSError, KeyError, TypeError):
            return emit("unknown", "已登录，暂时无法核实套餐额度或可用模型。", **evidence)


def harness_request(exe: str, release: str, timeout: float, request: dict | None = None) -> dict:
    env = {"SHIZHI_DSH_VERSION": release}
    if request:
        env["SHIZHI_DSH_ACTION"] = "generate"
    with client([exe, "sdk", "--patch", str(PATCH)], timeout, env) as pipe:
        if request:
            check_dispatch()
            pipe.send(request)
        while (line := pipe.line()) is not None:
            if line.startswith(b"SHIZHI:"):
                return json.loads(line.removeprefix(b"SHIZHI:"))
        raise ValueError("no account response")


def inspect_deepseek(exe, release, emit):
    data = harness_request(exe, release, 15)
    if data.get("status") == "signed_out":
        return emit("signed_out", "打开 DeepSeek Harness 的账号与余额页面登录。", authenticated=False)
    if data.get("status") != "verified":
        return emit("unknown", "请到 DeepSeek Harness → 设置 → 账号与余额核对。")
    wallets, available = [], False
    for kind in ("recharge", "bonus"):
        for row in data.get(kind, []):
            number = Decimal(row["balance"])
            if not number.is_finite() or abs(number) > 10**11:
                raise ValueError("bad balance")
            available |= number > 0
            wallets.append(Wallet(kind=kind, currency=row["currency"], balance=f"{number:.2f}"))
    if not wallets:
        return emit("unknown", "已登录，暂未取得可核对的钱包。", authenticated=True)
    return emit(
        "metered" if available else "exhausted",
        "按量扣款，使用前须另行授权。" if available else "没有可用余额，不会自动充值。",
        authenticated=True,
        wallets=wallets,
        plan="prepaid",
    )


def probe(provider: str) -> Account:
    exe = executable("codex" if provider == "chatgpt" else "dsh")
    release = None

    def emit(state, detail, **kwargs):
        return Account(
            provider=provider,
            installed=bool(exe),
            checked_at=datetime.now(UTC),
            state=state,
            detail=detail,
            version=release,
            **kwargs,
        )

    if not exe:
        return emit("missing", "未检测到官方命令行工具，仍可使用自填 API。")
    try:
        release = version(exe)
        if not release:
            return emit("unknown", "未能核验客户端版本。")
        if provider == "chatgpt":
            return inspect_chatgpt(exe, emit)
        return inspect_deepseek(exe, release, emit)
    except Exception:
        return emit("unknown", "未能核实账户，检查客户端和网络后重试。")


class AccountMonitor:
    """A short-lived display cache. It never authorizes an external action."""

    def __init__(self):
        self.lock = threading.Lock()
        self.current: Accounts | None = None
        self.checked = 0.0

    def refresh(self) -> Accounts:
        with self.lock:
            if self.current and time.monotonic() - self.checked < 3:
                return self.current
            with ThreadPoolExecutor(max_workers=2) as pool:
                gpt, ds = pool.map(probe, ("chatgpt", "deepseek"))
            self.current = Accounts(chatgpt=gpt, deepseek=ds)
            self.checked = time.monotonic()
            return self.current
