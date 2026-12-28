"""Exercise the phone-only Vite bundle and the real paired API, on a loopback-only listener.

Run with backend/.venv/bin/python -B scripts/check_phone_integration.py.
Only synthetic data and temporary nonpersistent browser contexts are used. No external
relay, real account, installed application, model, or desktop build is involved.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend/tests"))

import pytest
from app.core.config import OWNER, Paths
from app.main import create_app
from app.services import phones
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, project, upload
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import expect, sync_playwright
from reader_host import listener, run_reader
from test_phone_continuity import counts, project_clock
from test_phone_projects import FIRST, SECOND, save
from test_phone_scope import configure
from test_phone_summary_preview import confirm, draft, preview
from test_reading_devices import approve, offer
from test_reading_time import stamp
from test_topic_frontier import seed

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "frontend"


def offline(event, args):
    if event == "socket.bind" and args[1][0] == "127.0.0.1":
        return
    if event in {
        "socket.connect",
        "socket.bind",
        "socket.sendto",
        "socket.getaddrinfo",
    }:
        raise RuntimeError("Only the phone loopback listener is allowed")


@contextmanager
def phone_service(state):
    with listener() as sock:
        site = f"http://127.0.0.1:{sock.getsockname()[1]}"
        with run_reader(state, sock, "preview", site, formal=True) as endpoint:
            yield endpoint


@contextmanager
def endpoints(paths, moment, mp):
    def now():
        return moment.now

    mp.setattr(phones, "now_ms", now)
    server = create_app(
        paths,
        accounts=FakeAccounts(),
        reader=phone_service,
        clock=now,
        generate=lambda *_: pytest.fail("unexpected generation"),
    )
    with open_client(server) as admin:
        sign_in(admin)
        yield SimpleNamespace(client=admin, state=server.state)


def build(folder):
    node = shutil.which("node")
    assert node
    args = [
        node,
        "node_modules/vite/bin/vite.js",
        "build",
        "--config",
        "vite.reader.mts",
        "--outDir",
        str(folder),
        "--logLevel",
        "warn",
    ]
    env = {
        k: os.environ[k] for k in ("PATH", "TMPDIR", "LANG", "HOME") if k in os.environ
    }
    env.update(NEXT_TELEMETRY_DISABLED="1", npm_config_offline="true")
    subprocess.run(args, check=True, cwd=WEB, env=env)
    assert {
        p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()
    } == {
        "index.html",
        "assets/reader.js",
        "assets/reader.css",
    }
    content = (folder / "assets/reader.js").read_text()
    assert all(
        x in content for x in ("phone.feed.v1", "phone.projects.v1", "扫码连接你的电脑")
    )
    assert not any(
        x in content
        for x in (
            "试读示例",
            "exampleProgress",
            FIRST["latest"],
            SECOND["alias"],
            "/api/v1/session",
            "生成配对二维码",
            "确认配对",
            "授权来源",
            "MODEL_API_KEY",
            "/api/v1/desk",
            "/api/v1/journal",
            str(ROOT),
        )
    )


def publish(t, moment):
    releases = [
        "【官方发布】南岸备忘上线离线搜索｜离线时可检索本机已下载的文档。｜2026-12-31 07:45｜https://source.example/local",
        "【官方发布】午间速写支持批量标注｜选中多条摘记即可统一添加标签。｜2026-12-31 00:00｜https://source.example/midnight",
        "【产品方法】怎样验证检索结果的完整性｜先人工标记目标，再比较遗漏的条目。｜2026-12-30｜https://source.example/measure",
        "【官方发布】望远镜增加表格阅读功能｜选中表格后可单独查看列名和单位。｜https://source.example/table",
    ]
    releases.extend(
        f"【官方发布】云桥 {i}.2 增加第 {i} 组检索条件｜按来源和日期筛选，减少重复结果。｜"
        f"2026-12-30｜https://source.example/news{i}"
        for i in range(1, 14)
    )
    seed(t.state.db, releases, OWNER, stamp("2026-12-31T08:48"))
    moment.now = stamp("2026-12-31T12:00")
    t.state.scheduler.publish()


def allow(t, scope):
    tasks = [
        project(t, name=n, next_step="仅电脑可见的下一步", due="2031-08-12")
        for n in ("内部甲组", "内部乙组", "内部丙组")
    ]
    doc = upload(t, "北坡留存.md", "独立的电脑原件，不对手机开放。")["entry"]
    enabled = configure(t, scope, call(t, scope))
    review = draft(enabled, doc, "抽取的四组问题已完成核对。", "research")
    confirm(t, scope, review, preview(t, scope, review))
    only_day = dict(
        FIRST,
        alias="材料整理",
        stage="确认中",
        latest="完成了第一轮分组。",
        updated="2026-12-31T23:59",
        next="",
        due="2027-01-01",
        history=[],
    )
    for task, progress in zip(tasks, (FIRST, SECOND, only_day), strict=True):
        save(t, scope, task, progress)
    return tasks


class BrowserCheck:
    def __init__(self, site, ctx, evidence, name):
        self.site, self.ctx, self.evidence, self.name = site, ctx, evidence, name
        self.errors, self.results = [], []
        self.block_read = False
        self.posts = 0
        ctx.route("**/*", self.fulfill)
        ctx.on(
            "page",
            lambda p: p.on(
                "pageerror", lambda exc: self.errors.append(type(exc).__name__)
            ),
        )

    def fulfill(self, route):
        req = route.request
        path = urlsplit(req.url).path
        allowed = {"/", "/assets/reader.js", "/assets/reader.css"}
        reading = {"/api/v1/pair", "/api/v1/reading"}
        if req.url != self.site + path or path not in (
            allowed if req.method == "GET" else reading
        ):
            self.errors.append("unexpected request")
            return route.abort()
        if self.block_read and path == "/api/v1/reading":
            return route.abort("failed")
        headers = req.all_headers()
        assert not headers.get("cookie") and not headers.get("authorization")
        if path in reading:
            assert req.method == "POST" and not headers.get("referer")
            assert (
                headers.get("origin") == self.site
                and headers.get("x-shizhi-action") == "1"
            )
            assert set(req.post_data_json) == (
                {"id", "public_key"}
                if path.endswith("pair")
                else {"id", "iv", "encrypted"}
            )
            self.posts += 1
        route.continue_()

    def step(self, label):
        assert not self.errors, self.errors
        self.results.append(label)
        print(self.name, label, flush=True)

    def screenshot(self, p, name):
        assert not p.locator(".phone-digits,[data-private]").count()
        assert not any(
            s in p.locator("body").inner_text()
            for s in (
                "内部甲组",
                "内部乙组",
                "内部丙组",
                "仅电脑可见",
                "2031",
                "北坡留存",
                "独立的电脑原件",
                "试读示例",
            )
        )
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if self.evidence:
            p.screenshot(
                path=self.evidence / f"{self.name}-{name}.png", animations="disabled"
            )

    def pair(self, t):
        p = self.ctx.new_page()
        p.set_default_timeout(6500)
        code = offer(t)
        try:
            p.goto(code["url"])
        except BrowserError:
            raise RuntimeError("Cannot open temporary pairing page") from None
        digits = p.locator(".phone-digits")
        digits.wait_for()
        assert (
            p.url == self.site + "/"
            and not p.locator(".reading-room,.edition-body").count()
        )
        approve(t, SimpleNamespace(id=code["id"], digits=digits.text_content()))
        p.locator(".stream-rows article").first.wait_for()
        assert not digits.count() and not self.ctx.cookies()
        assert p.evaluate("""() => new Promise((resolve,reject)=>{
          const request=indexedDB.open("shizhi-reading",1);
          request.onerror=()=>reject(Error("device storage unavailable"));
          request.onsuccess=()=>{
            const db=request.result;
            const table=db.transaction("device","readonly").objectStore("device");
            const read=table.get("active");
            read.onsuccess=()=>{
              const d=read.result;
              resolve(!!d && Object.keys(d).sort().join(",")==="id,inbound,outbound" &&
                d.outbound.extractable===false && d.inbound.extractable===false &&
                db.objectStoreNames.length===1 && !localStorage.length && !sessionStorage.length);
              db.close()
            }
          }
        })""")
        self.step("设备只存不可导出的配对凭据，读取接口独立")
        return p, "phones/" + code["id"] + "/scope"

    def exercise(self, t):
        p, scope = self.pair(t)
        row = p.locator(".stream-rows article")
        self.screenshot(p, "阅读")
        assert row.count() == 12
        assert not p.evaluate("localStorage.length+sessionStorage.length")

        def nav(route):
            p.locator(f'.phone-nav a[href="#{route}"]').tap()

        def hit(label):
            p.get_by_role("button", name=label, exact=True).tap()

        def scroll(offset):
            p.evaluate("n=>window.scrollTo(0,n)", offset)
            p.wait_for_function("n=>Math.abs(window.scrollY-n)<3", arg=offset)
            p.wait_for_timeout(125)

        def assert_no_history():
            assert p.evaluate("()=>localStorage.length+sessionStorage.length") == 0
            assert p.evaluate("()=>history.state===null && !location.search")
            assert not self.ctx.cookies()

        def width_check():
            assert p.evaluate("""() => ![document.documentElement,...document.querySelectorAll(
              ".stream-head,.stream-top nav,.phone-nav,.progress-item,.stream-rows article,.stream-pager,.stream-search"
            )].some(e=>e.scrollWidth>e.clientWidth+1)""")

        for w, h in ((320, 568), (360, 740), (390, 844), (430, 914), (768, 900)):
            p.set_viewport_size({"width": w, "height": h})
            width_check()
            if w == 320:
                self.screenshot(p, "窄屏阅读")
        p.set_viewport_size({"width": 390, "height": 844})
        self.step("已获准的资讯在五档阅读宽度下均可直接查看")
        first = row.first
        precise = row.filter(has_text="南岸备忘").locator("time")
        midnight = row.filter(has_text="午间速写").locator("time")
        fallback = first.locator("time")
        assert precise.get_attribute("datetime") == "2026-12-31T07:45+08:00"
        assert (
            "原文" in precise.inner_text()
            and "12 月 31 日 07:45" in precise.inner_text()
        )
        assert "00:00" in midnight.inner_text()
        assert (
            fallback.get_attribute("datetime") == "2026-12-31T08:48+08:00"
            and "日报" in first.inner_text()
        )
        dates = row.locator('time[datetime="2026-12-30"]')
        assert dates.count() > 0 and all(
            ":" not in s and "12 月 30 日" in s for s in dates.all_inner_texts()
        )
        self.step("原文日期、零点、明确分钟和日报时间分别呈现")
        first.locator("button").tap()
        prev = p.locator(".stream-pager button").first
        following = p.locator(".stream-pager button").last
        title = p.locator(".stream-article h1")
        expect(prev).to_be_disabled()
        self.screenshot(p, "详情")
        assert "日报 日报" not in p.locator(".stream-meta").inner_text()
        assert not p.locator(".stream-article a").count()
        assert_no_history()
        viewed = []
        for _ in range(17):
            expect(title).to_be_visible()
            current = title.inner_text()
            assert current not in viewed
            viewed.append(current)
            if len(viewed) == 17:
                break
            following.tap()
            expect(title).not_to_have_text(current)
        expect(following).to_be_disabled()
        prev.tap()
        expect(title).to_have_text(viewed[-2])
        hit("返回")
        expect(row).to_have_count(17)
        assert p.evaluate("window.scrollY") < 2
        self.step("上下篇跨越真实分页，17 条逐一核对，首尾不循环，一次返回")
        hit("AI 动态")
        hit("搜索资讯")
        search = p.get_by_role("searchbox")
        search.fill("不会命中的查询")
        expect(row).to_have_count(0)
        assert p.locator(".stream-empty").is_visible()
        assert "不会命中" not in p.url
        search.fill("云桥")
        expect(row).to_have_count(13)
        scroll(240)
        row.nth(3).locator("button").tap()
        following.tap()
        assert "云桥" in title.inner_text() and "云桥" not in p.url
        p.go_back()
        expect(search).to_have_value("云桥")
        assert p.evaluate("Math.abs(scrollY-240)<3")
        self.screenshot(p, "搜索返回")
        width_check()
        assert_no_history()
        self.step("筛选后搜索并切换文章，系统后退恢复关键词与滚动位置")
        nav("projects")
        p.get_by_text("暂无可查看的项目进度", exact=True).wait_for()
        self.screenshot(p, "初始授权")
        self.step("初始授权没有任何旧项目")
        p.get_by_role("link", name="返回阅读").tap()
        expect(row).to_have_count(13)
        assert p.url == self.site + "/"
        expect(search).to_have_value("云桥")
        assert p.evaluate("Math.abs(scrollY-240)<3")
        hit("关闭搜索")
        hit("全部")
        self.step("项目页返回重新读取已授权页，保留原分类与位置")
        nav("projects")
        p.get_by_text("暂无可查看的项目进度", exact=True).wait_for()
        tasks = allow(t, scope)
        p.get_by_role("button", name="刷新项目进度").tap()
        cards = p.locator(".progress-item")
        expect(cards).to_have_count(3)
        self.screenshot(p, "项目")
        self.step("预览并确认后读到三份项目进度")

        due, full, missing = (
            cards.filter(has_text=alias)
            for alias in ("材料整理", "知识库检索", "访谈摘记")
        )
        expect(due.locator("dl time")).to_have_attribute("datetime", "2027-01-01")
        expect(due.locator(".progress-updated")).to_have_attribute(
            "datetime", "2026-12-31T23:59"
        )
        assert "下一步" not in due.inner_text() and not due.locator("details").count()
        expect(missing.locator("dl dd").last).to_have_text("未提供")
        assert (
            not missing.locator("dl time").count()
            and not cards.locator("input,textarea,a,button").count()
        )
        assert "暂未确定" not in missing.inner_text()
        full.locator("summary").tap()
        expect(full.locator("details li:visible")).to_have_count(3)
        self.screenshot(p, "历程")
        missing.locator("summary").tap()
        expect(cards.locator("details[open] li")).to_have_count(6)
        full.locator("summary").tap()
        expect(missing.locator("details[open]")).to_have_count(1)
        for w, h in ((320, 568), (360, 740), (430, 914), (768, 900)):
            p.set_viewport_size({"width": w, "height": h})
            width_check()
            if w == 320:
                self.screenshot(p, "窄屏项目")
            assert cards.evaluate_all("a=>a.every(e=>e.scrollWidth<=e.clientWidth+1)")
            assert p.locator(".phone-nav").evaluate("e=>e.scrollWidth<=innerWidth")
        p.set_viewport_size({"width": 390, "height": 844})
        self.step("仅期限不补下一步、空期限未提供、两条历程独立、五档宽度")
        nav("feed")
        p.get_by_text("研究摘要", exact=True).first.wait_for()
        hit("研究问答")
        expect(row).to_have_count(1)
        assert "摘要确认" in first.inner_text() and "四组问题" in first.inner_text()
        assert "北坡" not in p.locator("body").inner_text()
        self.screenshot(p, "确认时间")
        hit("全部")
        hit("阅读设置")
        hit("夜间模式")
        hit("放大文字")
        hit("关闭")
        nav("projects")
        expect(cards).to_have_count(3)
        self.screenshot(p, "夜间")
        p.set_viewport_size({"width": 320, "height": 568})
        width_check()
        p.set_viewport_size({"width": 390, "height": 844})
        assert p.locator(".room-dark.room-large").count() == 1
        self.step("授权摘要使用确认时间，夜间大字和项目阅读一致")
        assert_no_history()
        self.block_read = True
        hit("刷新项目进度")
        retry = p.get_by_role("button", name="重新连接")
        retry.wait_for()
        assert not cards.count() and "材料整理" not in p.content()
        self.screenshot(p, "读取中断")
        self.block_read = False
        retry.tap()
        expect(cards).to_have_count(3)
        self.ctx.set_offline(True)
        retry.wait_for()
        assert not cards.count() and "访谈摘记" not in p.content()
        self.ctx.set_offline(False)
        expect(cards).to_have_count(3)
        self.step("读取失败、真实离线均清空项目，恢复后重新核准再读")
        nav("home")
        p.locator(".phone-cover").wait_for()
        p.locator('.phone-shortcuts a[href="#history"]').tap()
        p.locator(".press-archive").wait_for()
        nav("connection")
        p.locator(".phone-connection").wait_for()
        hit("退出并撤销此设备")
        hit("取消")
        nav("projects")
        expect(cards).to_have_count(3)
        self.step("保留简报、往期、连接与退出确认")
        full.locator("summary").tap()
        configure(t, scope, call(t, scope), projects=False)
        p.get_by_text("暂无可查看的项目进度", exact=True).wait_for(timeout=26000)
        assert (
            not cards.count()
            and "知识库检索" not in p.content()
            and "2027" not in p.content()
        )
        self.screenshot(p, "撤下项目")
        configure(t, scope, call(t, scope), projects=True)
        hit("刷新项目进度")
        p.get_by_text("暂无可查看的项目进度", exact=True).wait_for()
        assert not cards.count()
        save(t, scope, tasks[0], FIRST)
        hit("刷新项目进度")
        expect(cards).to_have_count(1)
        self.step("前台定时核对发现项目权限收回，重开类别不恢复旧授权")
        p2, other = self.pair(t)
        p.bring_to_front()
        p.get_by_text("配对已失效或被撤销", exact=True).wait_for()
        assert not cards.count() and "知识库检索" not in p.content()
        p2.bring_to_front()
        p2.reload()
        p2.locator(".stream-rows article").first.wait_for()
        p2.locator('.phone-nav [href="#projects"]').tap()
        p2.get_by_text("暂无可查看的项目进度", exact=True).wait_for()
        self.step("同浏览器换设备后原标签页失效，旧标签不删除新配对")
        save_scope = configure(t, other, call(t, other))
        assert save_scope["projects"]
        save(t, other, tasks[1], SECOND)
        p2.get_by_role("button", name="刷新项目进度").tap()
        expect(p2.locator(".progress-item")).to_have_count(1)
        p2.locator(".progress-item summary").tap()
        self.screenshot(p2, "新配对")
        call(t, other.rsplit("/", 1)[0], "DELETE", confirm=True)
        p2.get_by_role("button", name="刷新项目进度").tap()
        p2.get_by_text("配对已失效或被撤销", exact=True).wait_for()
        assert not p2.locator(".reading-room,.phone-digits,.edition-body").count()
        assert "访谈摘记" not in p2.content()
        self.screenshot(p2, "设备撤销")
        p2.reload()
        p2.get_by_text("扫码连接你的电脑", exact=True).wait_for()
        self.step("设备撤权清空详情和凭据，刷新后需要重新配对")
        p3, third = self.pair(t)
        p3.evaluate("window.scrollTo(0,document.documentElement.scrollHeight)")
        expect(p3.locator(".stream-rows article")).to_have_count(17)
        self.step("滚动到底部后自动接上其余文章")
        configure(t, third, call(t, third))
        # 20 cards and five events per card are the server limits. A non-BMP
        # character takes two UTF-16 code units, but only one allowed character.
        unit = "𠀀"
        for i in range(20):
            internal = project(t, name=f"隔离压测项目{i:02}")
            save(
                t,
                third,
                internal,
                {
                    "alias": "山谷调查" + unit * 26 + f"{i:02}",
                    "stage": "正在核对" * 6,
                    "latest": "新" * 139 + unit,
                    "next": "核" * 119 + unit,
                    "updated": "2026-12-31T00:00",
                    "due": "2027-01-01",
                    "history": [
                        [f"12 月 {day} 日", unit * 64] for day in range(20, 15, -1)
                    ],
                },
            )
        p3.set_viewport_size({"width": 320, "height": 568})
        p3.locator('.phone-nav [href="#projects"]').tap()
        all_cards = p3.locator(".progress-item")
        expect(all_cards).to_have_count(20)
        assert p3.locator(".progress-item ol li").count() == 100
        assert p3.locator(".progress-updated").count() == 20
        assert p3.locator('.progress-item dl time[datetime="2027-01-01"]').count() == 20
        assert all_cards.first.locator("h2").inner_text().startswith("山谷调查")
        assert len(all_cards.last.locator("dd").first.inner_text()) == 120
        assert len(all_cards.first.locator("p").first.inner_text()) == 140
        all_cards.first.locator("summary").tap()
        expect(all_cards.first.locator("li:visible")).to_have_count(5)
        assert p3.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert all_cards.evaluate_all(
            "els=>els.every(e=>e.scrollWidth<=e.clientWidth+1)"
        )
        assert "隔离压测项目" not in p3.content()
        all_cards.last.locator("summary").tap()
        expect(all_cards.last.locator("li:visible")).to_have_count(5)
        assert p3.evaluate("document.documentElement.scrollWidth<=innerWidth")
        self.step(
            "320 像素下实读 20 个最长项目和 100 条历程，首尾均可展开，日期与正文完整"
        )
        p3.locator('.phone-nav [href="#connection"]').tap()
        p3.get_by_role("button", name="退出并撤销此设备").tap()
        p3.get_by_role("button", name="确认退出").tap()
        p3.get_by_text("已退出并撤销此设备", exact=True).wait_for()
        assert not p3.locator(".stream-rows,.progress-item,.phone-digits").count()
        p3.reload()
        p3.get_by_text("扫码连接你的电脑", exact=True).wait_for()
        self.step("用户主动退出后不会自动恢复")


def suite(name, browser, temp, evidence):
    from app import reader

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SHIZHI_INSTANCE_DIR", str(temp / ("store-" + name)))
        mp.setattr(reader, "READER", temp / "reader")
        moment = project_clock(mp)
        with endpoints(Paths.local(), moment, mp) as t:
            publish(t, moment)
            ctx = browser.new_context(
                viewport={"width": 390, "height": 844},
                has_touch=True,
                locale="zh-CN",
                service_workers="block",
                timezone_id="America/Los_Angeles"
                if name == "chromium"
                else "Pacific/Kiritimati",
            )
            run = BrowserCheck(t.state.endpoint.origin, ctx, evidence, name)
            try:
                old = counts(t)
                run.exercise(t)
                assert counts(t) == old and not t.state.accounts.calls
                assert not run.errors
                run.step("无额外收件、模型任务、页面异常或站外请求")
                return {
                    "engine": name,
                    "checks": run.results,
                    "requests": run.posts,
                    "errors": run.errors,
                }
            finally:
                ctx.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--engine", choices=("chromium", "webkit", "both"), default="chromium"
    )
    parser.add_argument("--evidence", type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("This check requires assertions")
    if args.evidence:
        args.evidence.mkdir(parents=True, exist_ok=True)
    sys.addaudithook(offline)
    with tempfile.TemporaryDirectory(prefix="reader-e2e-") as folder:
        temp = Path(folder)
        build(temp / "reader")
        with sync_playwright() as pw:
            engines = (
                ("chromium", "webkit") if args.engine == "both" else (args.engine,)
            )
            results = []
            for name in engines:
                launcher = getattr(pw, name)
                browser = launcher.launch(headless=True)
                try:
                    result = suite(name, browser, temp, args.evidence)
                    result["version"] = browser.version
                    results.append(result)
                finally:
                    browser.close()
            if args.evidence:
                (args.evidence / f"phone-{args.engine}.json").write_text(
                    json.dumps(results, ensure_ascii=False, indent=2) + "\n"
                )


if __name__ == "__main__":
    main()
