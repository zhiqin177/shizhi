"""Single-request DeepSeek account transport for selecting local source sentences."""

import json
import time
from decimal import Decimal
from pathlib import Path

from app.core.errors import AppError
from app.services.companion_routing import SYSTEM
from app.tools import accounts, process

_VERSION = "0.3.0-rc.5"
_PATCH = Path(__file__).with_suffix(".yml")
_MODEL = "deepseek-flash"
_RESERVE = Decimal("0.023")
_TOKENS = ("input", "cached", "write", "output")
_PREFIX = b"SZE:"


def _verified_client() -> str:
    exe = process.executable("dsh")
    if not exe or process.version(exe) != _VERSION:
        raise ValueError("unsupported client")
    accounts.check_dispatch()
    state = accounts.harness_request(exe, _VERSION, 20)
    if state.get("status") != "verified":
        raise ValueError("unverified")
    amount = Decimal(0)
    for wallet in ("bonus", "recharge"):
        for row in state.get(wallet, []):
            if row["currency"] != "CNY":
                continue
            value = row["balance"]
            if type(value) not in (str, int, float):
                raise ValueError("unverified")
            number = Decimal(str(value))
            if not number.is_finite() or abs(number) > 10**11:
                raise ValueError("unverified")
            amount += number
    if amount < _RESERVE:
        raise ValueError("insufficient")
    return exe


def _event(pipe: process.Pipe) -> dict:
    while (line := pipe.line()) is not None:
        if line.startswith(_PREFIX):
            obj = json.loads(line[len(_PREFIX) :])
            if type(obj) is not dict:
                break
            return obj
    raise ValueError("client stopped")


def _result(reply: dict, record: dict, limit: int = 256) -> str:
    if type(reply.get("id")) is not int or reply["id"] != 1:
        raise ValueError("wrong frame")
    status = reply.get("status")
    if status in ("stop", "max-tokens", "error", "cancelled", "other"):
        record["status"] = status
    ms, first = reply.get("ms"), reply.get("first")
    if type(ms) is not int or ms < 0:
        raise ValueError("invalid duration")
    record["ms"] = ms
    if type(first) is int and 0 <= first <= ms:
        record["first"] = first
    for key in _TOKENS:
        value = reply.get(key)
        if type(value) is int and 0 <= value <= 20000:
            record[key] = value
    record["error"] = "response"
    if ms > 45000:
        raise TimeoutError
    error = reply.get("error")
    if error in ("stream", "finish", "bounds"):
        record["error"] = error
    if status != "stop" or reply["error"] is not None:
        raise ValueError("bad finish")
    if any(record[k] is None for k in _TOKENS) or (first is not None and record["first"] is None):
        raise ValueError("unknown usage")
    units = (record["input"] + record["write"] + 4 * record["output"]) * 100 + 2 * record["cached"]
    if units > 2_300_000:
        raise ValueError("usage limit")
    raw = reply["text"]
    if type(raw) is not str or not raw.strip() or len(raw) > limit:
        raise ValueError("bad response")
    record["error"] = None
    return raw


class _FlashTransport:
    """No credentials or model text are retained in the per-attempt usage ledger."""

    def __init__(self):
        self.records: list[dict] = []

    def _send(self, arm, system, user, instructions, limit):
        record = None
        try:
            if (
                type(arm) is not str
                or arm not in instructions
                or type(system) is not str
                or system != instructions[arm]
                or type(user) is not str
                or not user.strip()
                or len(user.encode("utf-16-le")) > 7600
            ):
                raise ValueError("request rejected")
            exe = _verified_client()
            with process.client([exe, "sdk", "--patch", str(_PATCH)], 50) as pipe:
                ready = _event(pipe)
                if ready.get("ready") is not True or ready.get("model") != _MODEL or ready.get("error"):
                    raise ValueError("not ready")
                accounts.check_dispatch()
                started = time.monotonic()
                record = {
                    "arm": arm,
                    "ms": 0,
                    "first": None,
                    **dict.fromkeys(_TOKENS),
                    "status": "error",
                    "error": "transport",
                }
                self.records.append(record)
                pipe.send({"id": 1, "system": system, "user": user})
                response = _event(pipe)
                if time.monotonic() - started > 50:
                    raise TimeoutError
                return _result(response, record, limit)
        except AppError:
            raise
        except Exception as error:
            if record is not None:
                if isinstance(error, TimeoutError):
                    record["error"] = "timeout"
                elif record["error"] is None:
                    record["error"] = "transport"
                if not record["ms"]:
                    record["ms"] = max(0, round((time.monotonic() - started) * 1000))
        raise RuntimeError("Flash selection unavailable")


class FlashSelector(_FlashTransport):
    def __call__(self, arm: str, system: str, user: str) -> str:
        return self._send(arm, system, user, SYSTEM, 256)


class TranslationFlash(_FlashTransport):
    """Fixed English selection only. This path does not run evidence selection."""

    def __call__(self, system: str, user: str) -> str:
        from app.services import translation_text as text

        try:
            lines = json.loads(user)
            if (
                type(lines) is not list
                or user != text.payload(tuple(lines))
                or text.split(" ".join(lines)) != tuple(lines)
            ):
                raise ValueError()
        except (ValueError, TypeError, RecursionError):
            raise RuntimeError("Invalid translation input") from None
        return self._send("T", system, user, {"T": text.SYSTEM}, 4096)


class TopicFlash(_FlashTransport):
    """Accept the canonical short-report request only. Reject malformed replies."""

    def __call__(self, system: str, user: str) -> str:
        from app.services import topic_signal as signal

        try:
            if type(user) is not str or len(user) > 680:
                raise ValueError()
            data = json.loads(user)
            if type(data) is not dict or user != signal.payload(data.get("报告")):
                raise ValueError()
        except (ValueError, TypeError, RecursionError):
            raise RuntimeError("Invalid topic input") from None
        raw = self._send("P", system, user, {"P": signal.SYSTEM}, signal.MAX_REPLY)
        try:
            signal.parse(raw)
        except ValueError:
            self.records[-1]["error"] = "schema"
            raise RuntimeError("Invalid topic decision") from None
        return raw


class AskFlash(_FlashTransport):
    """One reviewed question plus up to six numbered excerpts, never source metadata."""

    def __call__(self, system: str, user: str) -> str:
        from app.services import ask_signal as signal

        try:
            if type(user) is not str or len(user) > 3800:
                raise ValueError()
            obj = json.loads(user)
            quotes = tuple(item["内容"] for item in obj["原文"])
            if user != signal.payload(obj["问题"], quotes):
                raise ValueError()
        except (KeyError, TypeError, ValueError, RecursionError):
            raise RuntimeError("Invalid evidence input") from None
        raw = self._send("Q", system, user, {"Q": signal.SYSTEM}, signal.MAX_REPLY)
        try:
            signal.parse(raw, len(quotes))
        except ValueError:
            if self.records:
                self.records[-1]["error"] = "schema"
            raise RuntimeError("Invalid evidence selection") from None
        return raw
