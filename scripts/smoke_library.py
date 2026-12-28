"""2-2 smoke runner. Default action is completely offline. A single-use consent is required to send."""

import os
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import OWNER, Config, Paths, secret_in
from app.main import create_app
from app.schemas.contracts import JobView, Material, Provider, State
from app.services.permissions import verified_examples
from example_data import MISSING, OTHER, PENDING, A, B, C, invoke, seed
from fastapi.testclient import TestClient
from smoke import CLOCK, PRODUCT, append_record, markdown, reserve

STAGE = "阶段2-2"
EVIDENCE = PRODUCT / "docs/evidence" / STAGE
BATCH = "library-2-2-once-20261223"
NAMES = {
    "R1": "研究回答",
    "R2": "竞品报告",
    "R3": "项目调研",
    "P1": "已确认期限",
    "P2": "期限未定",
}


def service(paths):
    return TestClient(
        create_app(paths),
        base_url="http://127.0.0.1:8421",
        client=("127.0.0.1", 41022),
        headers={"X-Shizhi-Action": "1"},
    )


def materials(client, ids):
    def get(path):
        return invoke(client, "GET", path)

    cards = get("library")
    if cards["total"] != 5:
        raise ValueError("unexpected library size")
    selection = {}
    for card in cards["items"]:
        item = get("library/" + card["id"])
        if (
            item["missing"]
            or not item["body"]
            or item["corrected"]
            or item["title"] == OTHER
        ):
            continue
        ref = {"question": "R1", "competitor": "R2", "investigation": "R3"}[
            item["category"]
        ]
        expected = ids[1 if ref == "R3" else 0]
        if item["project_ids"] != [expected] or ref in selection:
            raise ValueError("unexpected link")
        text = item["body"] if ref == "R1" else item["body"].partition("\n")[2]
        selection[ref] = Material(ref=ref, category="research", text=text)
    for key, ref in zip(ids, ("P1", "P2"), strict=True):
        project = get("projects/" + key)
        if project["state"] != "active":
            raise ValueError("only followed projects")
        if ref == "P1" and (
            project["pending"] != 1
            or project["changes"][0]["fields"] != {"due": PENDING}
        ):
            raise ValueError("expected a separate pending proposal")
        # The source suggestion is deliberately not a field of the confirmed project snapshot.
        deadline = "截止日未定"
        if project["due"]:
            due = date.fromisoformat(project["due"])
            deadline = f"已确认截止日为 {due.month} 月 {due.day} 日"
        text = f"项目 {ref} 处于{project['stage']}阶段，{deadline}。下一步是{project['next_step']}。"
        selection[ref] = Material(ref=ref, category="project", text=text)
    result = verified_examples([selection[ref] for ref in NAMES if ref in selection])
    if any(
        value in item.text
        for item in result
        for value in (A, B, C, MISSING, OTHER, "27 日", PENDING)
    ):
        raise ValueError("disallowed content")
    return result


def offline():
    with tempfile.TemporaryDirectory(prefix="shizhi-preview-") as temporary:
        root = Path(temporary).resolve()
        paths = Paths(root / "data", root / ".env")
        settings = Config(paths).read()
        with service(paths) as client:
            invoke(client, "POST", "session", invite_code=settings.invite)
            preview = materials(client, seed(client, root / "虚构输入"))
            invoke(client, "DELETE", "session")
        print("离线检查通过。没有检查真实账户、确认请求或写冒烟记录。")
        for m in preview:
            print(m.ref, m.text)
    return 0


def preflight(view, settings, expected):
    if (
        view.provider != Provider.CHATGPT
        or view.target != "ChatGPT · Codex"
        or not view.model
        or not view.can_confirm
        or view.state != State.WAITING
        or view.error
        or view.purpose != "summary"
        or not view.revision
        or settings.public.metered_allowed
        or settings.public.has_key
        or view.materials != verified_examples(expected)
        or any(secret_in(m.text, settings.invite) for m in view.materials)
    ):
        raise SystemExit("未能确认订阅额度或虚构材料。已停止，未确认推理请求。")


def save_examples(job):
    stamp = datetime.fromtimestamp(job.created_at / 1000, CLOCK).strftime(
        "%Y%m%d-%H%M%S"
    )
    path = PRODUCT / "docs/阶段文档" / f"{STAGE}样例对照-{stamp}.md"
    lines = [
        "# 拾知 · 五条虚构输入与真实摘要",
        "",
        f"使用 ChatGPT 订阅和 {job.model}。仅发出 1 次请求，重试 {job.usage.retries} 次。结果已从隔离库重新读回。",
        "",
        "核对时看摘要是否保留了原来的数字和限定条件。研究中无答案的问题、尚未采纳的改期、原始名称和文件位置均未发送。",
        "",
        "| 用途 | 发给模型的虚构材料 | 模型实际返回与出处 |",
        "| --- | --- | --- |",
    ]
    for m in job.materials:
        outputs = [
            markdown(item.text) + " （" + "、".join(item.refs) + "）"
            for item in job.summary.items
            if m.ref in item.refs
        ]
        lines.append(
            f"| {m.ref} · {NAMES[m.ref]} | {markdown(m.text)} | {' / '.join(outputs) or '缺失'} |"
        )
    lines.extend(["", "仅用于本轮质量核对。是否可以直接使用由本人判断。"])
    with path.open("x", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")
    print("已保存真实结果", path.name)


def once():
    if "SHIZHI_INSTANCE_DIR" in os.environ:
        raise SystemExit("真实验证不能使用外部指定的实例目录。")
    data = Paths.local().data
    if data.is_symlink() or (data / "smoke").is_symlink():
        raise SystemExit("数据位置不安全，停止。")
    if (data / "smoke" / (BATCH + ".json")).exists() or (
        EVIDENCE / "冒烟记录.md"
    ).exists():
        raise SystemExit("本次授权已使用，拒绝再次发送。")
    data.mkdir(exist_ok=True, mode=0o700)
    instance = Path(tempfile.mkdtemp(dir=data, prefix="check-library-"))
    paths = Paths(instance / "data", instance / ".env")
    settings = Config(paths).read()
    with (
        tempfile.TemporaryDirectory(prefix="shizhi-material-") as sample,
        service(paths) as client,
    ):
        invoke(client, "POST", "session", invite_code=settings.invite)
        expected = materials(client, seed(client, Path(sample).resolve() / "虚构输入"))
        job = client.app.state.agent.library_check(OWNER, expected)
        preflight(job, settings, expected)
        route = "jobs/" + job.id
        reserve(data, BATCH, job)
        invoke(
            client,
            "POST",
            route + "/confirm",
            confirm=True,
            revision=job.revision,
            accept_metered=False,
        )
        until = time.monotonic() + settings.timeout + 55
        while time.monotonic() < until:
            result = JobView.model_validate(invoke(client, "GET", route))
            if result.state not in (State.RUNNING, State.QUEUED):
                break
            time.sleep(0.2)
        else:
            raise SystemExit("验证超时，已停，禁止重发。")
        invoke(client, "DELETE", "session")
    verified = False
    try:
        with service(paths) as restarted:
            invoke(restarted, "POST", "session", invite_code=settings.invite)
            stored = JobView.model_validate(invoke(restarted, "GET", route))
            verified = (
                stored == result
                and stored.materials == expected
                and result.usage.retries == 0
                and stored.provider == Provider.CHATGPT
                and stored.usage.structure == "valid"
                and bool(stored.summary)
                and len(stored.summary.items) == 5
                and sorted(tuple(p.refs) for p in stored.summary.items)
                == sorted((r,) for r in NAMES)
            )
            invoke(restarted, "DELETE", "session")
    finally:
        passed = append_record(
            result,
            verified,
            stage=STAGE,
            evidence=EVIDENCE,
            description="研究、报告与已确认进度虚构摘要",
        )
    if not passed:
        print(
            "本轮未通过，已停止。",
            result.error.code if result.error else "结果结构或复核不合格",
        )
        return 1
    save_examples(result)
    print("一次真实请求，5 条独立引用均已校验。重启读回一致。")
    return 0
