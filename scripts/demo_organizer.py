"""Stage 2-5. Loopback-only, self-contained, fictional replay of an actual organizer run."""

import argparse
import os
import sys
import time
import webbrowser
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.testclient import TestClient
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


from app.api.routes import browser_cookie
from app.core.config import BACKEND, OWNER, Config, Paths
from app.core.errors import AppError
from app.main import create_app
from app.models.insights import Article, ArticleOrigin
from app.models.library import Edition, Entry, Origin, Project, ProjectEvent, Source
from app.repositories import sessions
from app.repositories.owned import writing
from app.schemas.library import ProjectCreate
from app.services import briefs, library, projects
from app.services.research import SHANGHAI, Message, digest, pair
from app.tools.daily import Report, day
from demo_insights import REPORTS
from desk_host import api_server
from example_data import invoke
from project_fixture import fictional_observation

PORT = 0
PRODUCT = Path(__file__).resolve().parents[1]
ROOT = PRODUCT / "data" / "home-2-5"
MINUTE = 60_000
HOUR = 60 * MINUTE
NOON = int(datetime(2026, 12, 24, 12, 0, tzinfo=SHANGHAI).timestamp() * 1000)
AT = NOON + 4 * HOUR + 8 * MINUTE
ASSETS = BACKEND / "static/home"


def isolated(root=ROOT):
    if any(
        p.is_symlink()
        for p in [
            PRODUCT / "data",
            root,
            root / "data",
            root / ".env",
            root / "data/shizhi.sqlite3",
        ]
    ):
        raise RuntimeError("体验目录不能指向其他位置。")
    if root.resolve() == (PRODUCT / "data").resolve():
        raise RuntimeError("不能使用个人库。")
    return Paths(root / "data", root / ".env")


def fixture_report(rows, when, ref):
    body = ["# Grok Bot 每日资讯 · " + day(when)]
    for role, title, text, facts, loc in rows:
        parts = [
            title,
            text,
            facts,
            day(when) if role == "官方发布" else "",
            "https://fixture.example/" + loc if loc else "",
        ]
        body.append("- 【" + role + "】" + "｜".join(x for x in parts if x))
    return Report(ref, body[0].lstrip("# "), "\n".join(body), when)


def populate(db):
    orca = Source(
        owner_id=OWNER,
        kind="orca_export",
        label="Orca · 虚构问答",
        identity=digest("demo-qa"),
        created_at=NOON - 52 * HOUR,
    )
    daily = Source(
        owner_id=OWNER,
        kind="grok_daily",
        label="Grok Bot · 虚构日报",
        identity=digest("demo-daily"),
        created_at=NOON - 52 * HOUR,
    )
    db.add_all([daily, orca])
    db.flush()
    for name, stage, step, due in [
        ("语音笔记", "内测验证", "用地铁录音复测转写延迟", "2026-12-24"),
        ("拾知", "首页原型", "核对日报摘要与原文出处", "2026-12-25"),
    ]:
        projects.create(
            db,
            OWNER,
            ProjectCreate(
                confirm=True,
                name=name,
                stage=stage,
                next_step=step,
                follow=True,
                due=due,
            ),
            observation=fictional_observation(db),
        )
    for project in db.scalars(select(Project)):
        project.created_at = project.updated_at = NOON - 32 * HOUR
    for event in db.scalars(select(ProjectEvent)):
        event.created_at = NOON - 32 * HOUR

    earlier = [
        (
            "产品方法",
            "先从失败样本开始复盘",
            "从用户放弃的位置找回原始任务，区分识别错误和找不到操作入口。",
            "",
            "review",
        ),
        (
            "独立评测",
            "星图 1.3 的文档检索",
            "星图 1.3 在 20 份短文档中找回 17 份目标文档，未测跨语言场景。",
            "任务：检索｜条件：同语种短文档｜结果：找回 17 份｜局限：未测跨语言",
            "retrieval",
        ),
    ]
    for rows, when, ref in [
        (earlier, NOON - 27 * HOUR, "yesterday"),
        (
            [
                (
                    "产品方法",
                    "先记录用户在哪里停下",
                    "在访谈中重放中断前最后一次操作，区分卡顿与主动退出。",
                    "",
                    "exit",
                )
            ],
            NOON - 21 * HOUR,
            "evening",
        ),
        (
            [
                *REPORTS,
                (
                    "资讯",
                    "长会议自动分段正在小范围试用",
                    "日报提到，部分团队开始试用按话题拆分长会议的功能。尚未给出产品版本和实测数据。",
                    "",
                    "chapter",
                ),
            ],
            NOON - 3 * HOUR,
            "today",
        ),
    ]:
        library.put_daily(db, OWNER, daily, fixture_report(rows, when, ref), when)

    # The real collector sees complete, incomplete, administrative and repeated conversations.
    conversations = [
        (
            -26 * 60,
            "评测转写质量时应如何抽样？",
            ["按录音场景分层抽样，单独记录人名、数字和否定词识别错误。"],
        ),
        (
            -19 * 60,
            "用户为何不愿从头听会议录音？",
            ["从回访看，用户往往只想确认一个人名或一句承诺，逐字回听的成本太高。"],
        ),
        (
            -122,
            "为什么语音识别在地铁里会出错？",
            [
                "我已找到两份环境测试记录，正在核实采样条件。",
                "列车的持续低频噪声和短促报站声会掩盖部分音素。建议把安静、行驶和进站三种场景分开评测，并单独记录人名识别率。",
            ],
        ),
        (-118, "梳理语音笔记的项目，然后列出需要复核的点。", ["正在检查项目。"]),
        (-112, "下一阶段要做什么了？", ["请先验收。"]),
        (-80, "测试命令：npm run build", ["已执行。"]),
        (
            24,
            "如何判断摘要是否忠实于原文？",
            [
                "把摘要拆成可核对的断言，逐一回到原文查找证据。数字、主体和否定词需分别核验，无法回溯的内容先标记为待核。"
            ],
        ),
        (
            38,
            "如何判断摘要是否忠实于原文？",
            [
                "把摘要拆成可核对的断言，逐一回到原文查找证据。数字、主体和否定词需分别核验，无法回溯的内容先标记为待核。"
            ],
        ),
        (
            62,
            "在访谈中如何避免引导用户？",
            [
                "先请对方描述最近一次真实经历，再追问具体操作。把解决方案放到最后谈，可减少受访者迎合产品设想的机会。"
            ],
        ),
        (
            148,
            "嘈杂环境中，哪种麦克风更合适？",
            ["我已找到两份环境测试记录，正在核实采样条件。"],
        ),
    ]
    count = 0
    for i, (delta, q, replies) in enumerate(conversations):
        when = NOON + delta * MINUTE
        thread = f"case-{i}"
        messages = [Message(thread, "u", "user", q, when, 0)]
        messages.extend(
            Message(thread, str(k), "assistant", text, when + k * 1000, k)
            for k, text in enumerate(replies, 1)
        )
        research, blocked, _ = pair(messages, "orca")
        count += blocked
        for record in research:
            library.put_research(db, OWNER, orca, record)
    if count != 3:
        raise ValueError("验收输入的分拣与预期不符。")
    for entry in db.scalars(select(Entry)):
        entry.created_at = entry.updated_at = entry.published_at
        for cls in (Origin, Edition):
            for item in db.scalars(select(cls).where(cls.entry_id == entry.id)):
                item.created_at = item.observed_at = entry.published_at
    for ref in db.scalars(select(ArticleOrigin)):
        ref.created_at = db.get(Article, ref.article_id).created_at
    db.flush()
    for at in (NOON - 24 * HOUR, NOON - 18 * HOUR, NOON):
        briefs.write_issue(db, OWNER, at, at + 1000)
        db.flush()


@contextmanager
def account(config):
    app = create_app(config.paths, clock=lambda: AT, legacy_ui=False)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8475",
        client=("127.0.0.1", 51025),
        headers={"X-Shizhi-Action": "1"},
    ) as client:
        invoke(client, "POST", "session", invite_code=config.read().invite)
        try:
            yield client
        finally:
            invoke(client, "DELETE", "session")


def prepare(root=ROOT):
    paths = isolated(root)
    marker = root / "fictional-v1"
    if paths.data.exists() or paths.env.exists():
        if (
            not marker.is_file()
            or marker.is_symlink()
            or marker.read_text() != "fictional-home-25"
            or not (paths.data / "shizhi.sqlite3").is_file()
            or not paths.env.is_file()
        ):
            raise RuntimeError("体验目录已有其他内容，已停止。")
        return Config(paths)
    config = Config(paths)
    with account(config) as client, writing(client.app.state.db) as db:
        populate(db)
    with marker.open("x") as stream:
        stream.write("fictional-home-25")
    return config


def application(config):
    if (
        config.paths != isolated(config.paths.data.parent)
        or not (config.paths.data.parent / "fictional-v1").is_file()
    ):
        raise ValueError("只允许虚构体验库。")
    app = create_app(
        config.paths, demonstration=True, clock=lambda: AT, legacy_ui=False
    )

    app.state.demo_cookie = "shizhi_home_demo"
    app.state.simulated_collection = True
    icons = (
        (ASSETS / "icons.svg")
        .read_text()
        .replace("<svg ", '<svg id="sprite" aria-hidden="true" ', 1)
    )
    page = (ASSETS / "index.html").read_text().replace("<!-- home-icons -->", icons)

    @app.get("/home-demo/health")
    def health():
        return {"name": "shizhi-home-25"}

    @app.get("/")
    def landing(request: Request):
        # A development-only guest session in a fixture DB. Never use the personal cookie.
        response = HTMLResponse(page)
        try:
            sessions.owner_for(
                app.state.db,
                request.cookies.get(browser_cookie(request)),
                config.read().invite,
            )
        except AppError:
            invite = config.read().invite
            token = sessions.login(app.state.db, invite, invite)
            response.set_cookie(
                browser_cookie(request),
                token,
                max_age=sessions.LIFETIME,
                httponly=True,
                samesite="strict",
                path="/",
            )
        return response

    @app.get("/home-assets/{name}")
    def asset(name: str):
        if name not in {
            "home.css",
            "home.js",
            "frequency.css",
            "frequency.js",
            "icons.svg",
            "hills.svg",
            "noon.svg",
            "evening.svg",
            "press.svg",
            "bench.svg",
            "field.svg",
            "method.svg",
            "lead.svg",
            "logo.svg",
        }:
            raise AppError("not_found", "没有这个资源。", 404)
        return FileResponse(ASSETS / name)

    return app


def main():
    parser = argparse.ArgumentParser(description="拾知 · 信息整理与今日首页")
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    if "SHIZHI_INSTANCE_DIR" in os.environ:
        raise SystemExit("体验入口只使用专属虚构资料库。")
    url = f"http://127.0.0.1:{args.port}"
    if args.port:
        try:
            probe = httpx.get(url + "/home-demo/health", timeout=1, trust_env=False)
        except httpx.HTTPError:
            pass
        else:
            if probe.status_code != 200 or probe.json() != {"name": "shizhi-home-25"}:
                raise SystemExit("预览端口由其他服务使用，请改用 --port 0。")
            if not args.no_open:
                webbrowser.open(url + "/")
            return
    with api_server(application(prepare()), args.port) as address:
        print("拾知首页体验版（仅此电脑，虚构资料）", address, flush=True)
        print("按 Control + C 关闭体验服务。", flush=True)
        if not args.no_open:
            webbrowser.open(address + "/")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
