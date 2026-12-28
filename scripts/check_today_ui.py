"""Exercise the production desktop over loopback, using disposable instances only.

No clipboard, personal instance, external origin, model, or relay is used. Playwright
uses a fresh profile. Do not log request bodies, full URLs, dialog content or secrets.
"""

import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import httpx
from app.core.config import Config, Paths
from app.main import create_app
from app.models.briefs import Issue
from app.models.library import Entry, Project, SyncRun
from app.models.tables import Job
from demo_today import AT, MINUTE, NOON, application, prepare
from desk_host import FRONTEND, api_server, ensure_build, web_server
from example_data import COMPETITOR, MISSING, QA, STUDY
from playwright.sync_api import expect, sync_playwright
from sqlalchemy import func, select

EVIDENCE = FRONTEND.parent / "docs/evidence/阶段3-1"
VIEWPORTS = {1440: 960, 1280: 900, 768: 1024, 390: 844}
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def check(value, message):
    if not value:
        raise RuntimeError(message)


def snapshot(app):
    with app.state.db() as db:
        return tuple(
            db.scalar(select(func.count()).select_from(model))
            for model in (Entry, Issue, Project, SyncRun, Job)
        )


@contextmanager
def browser_for(name):
    with sync_playwright() as driver:
        if name == "webkit":
            runner = driver.webkit
            path = FRONTEND / "node_modules/.cache/playwright"
            if not Path(runner.executable_path).is_file() and path.is_dir():
                raise RuntimeError(
                    "请设置 PLAYWRIGHT_BROWSERS_PATH 指向本产品的 WebKit 测试目录。"
                )
            browser = runner.launch(headless=True)
        elif name == "chrome":
            browser = driver.chromium.launch(channel="chrome", headless=True)
        else:
            browser = driver.chromium.launch(headless=True)
        try:
            yield browser
        finally:
            browser.close()


class Probe:
    def __init__(self, browser, address, *, capture=False, audit=False, touch=False):
        self.touch = touch
        self.root = address
        self.capture = capture
        self.audit = audit
        self.log = []
        self.errors = []
        self.failed = []
        self.console = []
        self.visits = 0
        self.context = browser.new_context(
            has_touch=touch,
            locale="zh-CN",
            timezone_id="America/Los_Angeles",
            viewport={"width": 1440, "height": 960},
            service_workers="block",
        )
        self.context.route("**/*", self.guard)
        self.page = self.context.new_page()
        self.page.set_default_timeout(6500)
        self.page.on("pageerror", lambda _: self.errors.append("浏览器运行异常"))
        self.page.on("console", self.record_console)
        self.page.on("response", self.response)
        self.page.on("requestfailed", self.network_failure)
        self.page.add_init_script("""document.addEventListener('securitypolicyviolation',
            e => console.warn('policy-rejected:' + e.effectiveDirective));""")
        self.dialog = self.page.get_by_role("dialog")
        self.axe = (
            (FRONTEND / "node_modules/axe-core/axe.min.js").read_text()
            if audit
            else None
        )

    def record_console(self, message):
        if message.type == "error":
            self.console.append(
                "网络" if "Failed to load resource" in message.text else "控制台报错"
            )
        if message.type == "warning" and message.text.startswith("policy-rejected:"):
            self.errors.append("出现内容策略拦截")
        if message.type == "warning" and "navigation attempts blocked" in message.text:
            self.errors.append("浏览器限制了页内定位")

    def network_failure(self, request):
        group = self.group(request.url)
        if group == "页面":
            route = urlsplit(request.url).path
            group = (
                route
                if route in ("/icon.svg", "/today", "/login", "/favicon.ico")
                else request.resource_type
            )
        self.failed.append(
            (request.method, group, request.resource_type, request.failure)
        )

    @staticmethod
    def group(url):
        path = urlsplit(url).path
        return path.split("/")[3] if path.startswith("/api/v1/") else "页面"

    def guard(self, route):
        req = route.request
        if not req.url.startswith(self.root + "/"):
            self.errors.append("页面请求了其他来源")
            route.abort()
            return
        if req.url.startswith(self.root + "/api/v1/"):
            self.log.append((req.method, self.group(req.url)))
            if req.method != "GET" and urlsplit(req.url).path != "/api/v1/session":
                self.errors.append("出现业务写入请求")
                route.abort()
                return
        route.continue_()

    def response(self, res):
        if res.status >= 400:
            self.failed.append((res.request.method, self.group(res.url), res.status))
        if "/api/v1/" in res.url and "no-store" not in res.headers.get(
            "cache-control", ""
        ):
            self.errors.append("私有响应缺少缓存限制")

    def verify(self):
        check(not self.errors, self.errors)
        check(not self.failed, "非预期网络错误 " + str(self.failed))
        check(not self.console, "非预期控制台错误 " + str(self.console))

    def resize(self, width):
        self.page.set_viewport_size(
            {"width": width, "height": VIEWPORTS.get(width, 820)}
        )
        self.page.wait_for_function("w=>window.innerWidth===w", arg=width)
        self.page.evaluate("() => document.fonts.ready.then(()=>true)")

    def shot(self, name):
        p = self.page
        width = p.viewport_size["width"]
        self.visits += 1
        check(
            not p.locator("input[type=password]").count()
            or not p.locator("input[type=password]").input_value(),
            "拒绝截取含邀请码的页面",
        )
        p.evaluate(
            "()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))"
        )
        problems = p.evaluate("""() => {
           const issues=[];
           if (document.documentElement.scrollWidth>innerWidth+1) issues.push('page-width');
           const label=document.querySelector('.account > span:nth-child(2)');
           if (label?.clientWidth && label.offsetHeight > parseFloat(getComputedStyle(label).lineHeight)*2+1)
             issues.push('workspace-label-wrap');
           const sidebar=document.querySelector('.sidebar');
           if(sidebar && sidebar.scrollWidth>sidebar.clientWidth+1)issues.push('sidebar-width');
           const dialog=document.querySelector("dialog[open]");
           const box=dialog?.querySelector(".modal-body");
           if(box && box.scrollWidth>box.clientWidth+1) issues.push('dialog-width');
           if (dialog && !dialog.contains(document.activeElement)) issues.push("focus");
           const active=dialog||document;
           for(const item of active.querySelectorAll('button,input,summary')) {
             const r=item.getBoundingClientRect();
             if(r.width===0 && r.height===0)continue;
             if(r.left < -1 || r.right>innerWidth+1) issues.push('overflow '+item.className);
             if (r.height<43.9 || r.width<43.9) issues.push('target '+item.tagName+' '+item.className+' '+Math.round(r.width)+'x'+Math.round(r.height));
           }
           return issues;
        }""")
        check(not problems, f"{name} {width} 布局核对失败 {problems}")
        if self.audit:
            if not p.evaluate("Boolean(window.axe)"):
                p.evaluate(self.axe)
            findings = p.evaluate("""async()=> (await window.axe.run()).violations.map(
                item=>[item.id,item.nodes.slice(0,5).map(n=>n.target)])""")
            check(not findings, f"{name} {width} 无障碍问题 {findings}")
        if self.capture and width in VIEWPORTS:
            EVIDENCE.mkdir(parents=True, exist_ok=True)
            p.mouse.move(1, 1)
            p.screenshot(
                path=EVIDENCE / f"{name}-{width}px.png",
                full_page=not self.dialog.count(),
                caret="initial",
            )

    def start(self):
        response = self.page.goto(self.root + "/login", wait_until="load")
        check(
            response.status == 200
            and "frame-ancestors 'none'"
            in response.headers.get("content-security-policy", ""),
            "登录页安全策略缺失",
        )
        self.page.get_by_text("本机服务已连接").wait_for()

    def activate(self, target):
        if self.touch:
            target.tap()
        else:
            target.click()

    def enter(self, config, *, double=False):
        p = self.page
        expect(p.get_by_role("button", name="进入拾知")).to_be_disabled()
        code = config.read().invite
        p.locator("#invitation").fill(code)
        submit = p.get_by_role("button", name="进入拾知")
        expect(submit).to_be_enabled()
        before = self.log.count(("POST", "session"))
        if double:
            submit.evaluate("b=>{b.click();b.click()}")
        else:
            self.activate(submit)
        p.locator("#today").wait_for()
        check(self.log.count(("POST", "session")) == before + 1, "登录重复提交")
        check(code not in p.url and code not in p.content(), "登录信息残留")
        check(p.url == self.root + "/today", "意外跳转")
        cookies = [r for r in self.context.cookies() if r["name"].startswith("shizhi_")]
        check(
            len(cookies) == 1
            and cookies[0]["httpOnly"]
            and cookies[0]["sameSite"] == "Strict"
            and cookies[0]["path"] == "/api/v1",
            "会话 Cookie 不符合约定",
        )
        check(
            p.evaluate("localStorage.length + sessionStorage.length") == 0,
            "浏览器出现持久化内容",
        )

    def open(self, button, name, needle, *, keyboard=False):
        if keyboard:
            button.focus()
            button.press("Enter")
        else:
            button.click()
        self.dialog.wait_for()
        expect(self.dialog).to_contain_text(needle)
        self.shot(name)

    def close(self, button=None):
        self.page.keyboard.press("Escape")
        self.dialog.wait_for(state="hidden")
        if button is not None:
            expect(button).to_be_focused()

    def logout(self):
        p = self.page
        if p.locator(".sidebar").is_visible():
            self.activate(p.get_by_role("button", name="退出登录"))
        else:
            self.activate(p.get_by_role("button", name="打开导航"))
            self.activate(self.dialog.get_by_role("button", name="退出登录"))
        p.get_by_text("本机服务已连接").wait_for()
        p.wait_for_load_state("networkidle")
        check(self.log.count(("DELETE", "session")) == 1, "退出重复提交")
        check(not p.locator("#login-error").count(), "本人退出误显示已过期")
        check(
            not any(c["name"].startswith("shizhi_") for c in self.context.cookies()),
            "退出后仍有会话 Cookie",
        )
        p.goto(self.root + "/today")
        p.get_by_text("本机服务已连接").wait_for()
        p.wait_for_load_state("networkidle")
        check(not p.locator(".desk").count(), "已退出仍显示资料")


def tour(probe, config, widths):
    p = probe.page
    probe.start()
    expect(p.locator(".login-box")).to_contain_text("虚构体验")
    for width in widths:
        probe.resize(width)
        p.locator(".login-box h1").click()
        probe.shot("登录")
        help_button = p.get_by_role("button", name="在哪里看？")
        probe.open(help_button, "登录帮助", "scripts/demo_journal.py", keyboard=True)
        probe.close(help_button)
    probe.enter(config, double=True)
    expect(p.locator(".intro")).to_contain_text("今天有 1 项到期")
    expect(p.locator(".intro")).to_contain_text("星期三")
    expect(p.locator(".sync-time")).to_contain_text("15:42")
    expect(p.locator(".actions")).not_to_contain_text("12 月 27 日")
    expect(p.locator(".actions .project-row")).to_have_count(3)
    expect(p.locator(".actions")).not_to_contain_text("书桌材料卡")
    for width in widths:
        probe.resize(width)
        p.locator(".intro h1").click()
        p.evaluate("window.scrollTo(0,0)")
        probe.shot("今日")
        cases = [
            (".actions .project-row:nth-child(2)", "项目依据", "试用进度.md"),
            (".actions .project-row:nth-child(3)", "期限未定", "待补充"),
            (".actions .text-link", "跟进中的项目", "语音笔记"),
            (".recent .entry-row:nth-child(1)", "报告与出处", COMPETITOR),
            (".recent .entry-row:nth-child(2)", "研究与回答", QA),
            (".recent .entry-row:nth-child(3)", "仅问题", "未收录可靠的对应回答"),
            (".recent .entry-row:nth-child(4)", "项目调研", STUDY),
            (".recent .text-link", "最近收录", "什么是 RAG"),
            (".sync-time", "同步情况", "有缺口的来源"),
            (".issue-card", "最近一期", "220 毫秒"),
            (".worth .highlight:nth-child(1)", "资讯摘录", "未测嘈杂环境"),
            (".worth .highlight:nth-child(2)", "方法摘录", "先暂缓上线"),
            (".worth > .highlight", "本机摘要与引用", "本机摘录"),
        ]
        for selector, name, needle in cases:
            button = p.locator(selector)
            probe.open(button, name, needle)
            if name == "项目依据":
                expect(probe.dialog).to_contain_text("12 月 25 日")
                expect(probe.dialog).not_to_contain_text("12 月 27 日")
                expect(probe.dialog).to_contain_text("变化待核对")
            if name == "本机摘要与引用":
                expect(probe.dialog.locator("summary")).to_have_count(5)
                probe.dialog.get_by_text("出处 N2", exact=True).click()
                expect(probe.dialog.locator("details[open]")).to_contain_text(
                    "220 毫秒"
                )
                probe.shot("展开本机出处")
            if name == "最近一期":
                expect(probe.dialog).not_to_contain_text(COMPETITOR)
                expect(probe.dialog).not_to_contain_text(MISSING)
                expect(probe.dialog).to_contain_text("12:00")
                expect(probe.dialog).to_contain_text("Grok Bot 日报")
                area = probe.dialog.locator(".modal-body")
                area.focus()
                p.keyboard.press("End")
                p.wait_for_function(
                    "()=>document.querySelector('dialog .modal-body').scrollTop>0"
                )
                p.wait_for_function(
                    "()=>{const d=document.querySelector('dialog .modal-body');return d.scrollTop+d.clientHeight>=d.scrollHeight-2}"
                )
                probe.shot("本期出处")
            probe.close()
        if p.locator(".sidebar").is_visible():
            nav = p.locator(".sidebar")
        else:
            trigger = p.get_by_role("button", name="打开导航")
            probe.open(trigger, "导航", "项目跟进")
            nav = probe.dialog
        probe.open(nav.get_by_role("button", name="值得一读"), "值得一读", "转写延迟")
        probe.close()
        trigger = p.locator(".finder")
        probe.open(trigger, "查找本页", "本页匹配", keyboard=True)
        search = probe.dialog.get_by_role("textbox", name="查找本页")
        expect(search).to_be_focused()
        search.fill("无匹配的检索词")
        expect(probe.dialog).to_contain_text("没有匹配项")
        expect(probe.dialog).to_contain_text("知识库没有匹配项")
        search.fill("RAG")
        expect(probe.dialog).to_contain_text("知识库匹配 1 条")
        expect(probe.dialog.locator(".matches .row")).to_have_count(1)
        probe.shot("查找结果")
        check("RAG" not in p.url, "查找词出现在网址")
        search.press("Enter")
        expect(probe.dialog).to_contain_text("检索增强生成")
        probe.shot("概念原回答")
        probe.close(trigger)
        trigger.click()
        probe.dialog.get_by_role("textbox", name="查找本页").fill("RAG")
        expect(probe.dialog).to_contain_text("知识库匹配 1 条")
        probe.dialog.get_by_role("button", name="什么是 RAG？", exact=False).click()
        expect(probe.dialog).to_contain_text("检索增强生成")
        expect(probe.dialog).to_contain_text("Orca")
        probe.close()
        probe.verify()
        print(f"{width} px 登录、导航、今日、资料、查找和简报通过", flush=True)
    p.keyboard.press("Meta+k")
    probe.dialog.wait_for()
    probe.close()
    p.locator(".recent .entry-row").first.click()
    expect(probe.dialog).to_contain_text(COMPETITOR)
    p.wait_for_load_state("networkidle")
    p.reload()
    expect(probe.dialog).to_contain_text(COMPETITOR)
    p.wait_for_load_state("networkidle")
    p.go_back()
    probe.dialog.wait_for(state="hidden")
    p.go_forward()
    expect(probe.dialog).to_contain_text(COMPETITOR)
    probe.close()
    p.locator(".issue-card").click()
    expect(probe.dialog).to_contain_text("220 毫秒")
    p.wait_for_load_state("networkidle")
    p.reload()
    expect(probe.dialog).to_contain_text("220 毫秒")
    p.wait_for_load_state("networkidle")
    probe.close()
    for _ in range(2):
        with p.expect_response(lambda res: "briefs?cutoff=" in res.url):
            p.locator(".refresh").click()
        expect(p.locator(".refresh")).to_be_enabled()
    probe.logout()
    probe.verify()


def empty_instance(probe, config, widths):
    probe.start()
    expect(probe.page.locator(".login-box")).not_to_contain_text("虚构体验")
    for width in widths:
        probe.resize(width)
        probe.shot("本机登录")
    probe.enter(config)
    p = probe.page
    expect(p.locator(".actions")).to_contain_text("跟进项目后")
    expect(p.locator(".recent")).to_contain_text("暂无资料")
    expect(p.locator(".edition-empty")).to_contain_text("还没有已出刊")
    expect(p.locator(".desk")).not_to_contain_text("虚构体验")
    expect(p.locator(".desk")).not_to_contain_text("语音笔记")
    for width in widths:
        probe.resize(width)
        probe.shot("空工作台")
    probe.logout()
    probe.verify()


def evening(browser, url, config, app, widths, *, capture, audit):
    # Cross one real issue boundary on the disposable database only. Loading
    # the web page must not initiate publishing or a new source check.
    app.state.scheduler.clock = lambda: NOON + 365 * MINUTE
    app.state.scheduler.publish()
    before = snapshot(app)
    probe = Probe(browser, url, capture=capture, audit=audit)
    probe.start()
    probe.enter(config)
    p = probe.page
    expect(p.locator(".intro")).to_contain_text("晚上好")
    expect(p.locator(".issue-card")).to_contain_text("拾知晚报")
    expect(p.locator(".edition-foot")).to_contain_text("12:00")
    for width in widths:
        probe.resize(width)
        p.locator(".intro h1").click()
        p.evaluate("window.scrollTo(0,0)")
        probe.shot("晚间今日")
        probe.open(p.locator(".issue-card"), "晚报", "18:00")
        expect(probe.dialog).to_contain_text("迟到收录")
        expect(probe.dialog).to_contain_text("语音笔记竞品分析")
        expect(probe.dialog).not_to_contain_text("地铁里漏掉了人名")
        probe.close()
    probe.logout()
    probe.verify()
    check(before == snapshot(app), "阅读晚报触发了写入")
    probe.context.close()
    print(
        f"晚报与迟到收录核对 {probe.visits} 处，控制台错误 0，失败请求 0。", flush=True
    )


def access_boundaries(url, api):
    with httpx.Client(trust_env=False, base_url=url, timeout=4) as client:
        for route in ("jobs?limit=1", "projects", "briefs", "library", "workspace"):
            res = client.get("/api/v1/" + route)
            check(
                res.status_code == 401
                and res.json()["error"]["code"] == "login_required",
                "匿名读取未正确拒绝",
            )
        for path in (
            "sources",
            "phones",
            "settings",
            "news",
            "materials",
            "library?limit=999",
        ):
            res = client.get("/api/v1/" + path)
            check(
                res.status_code == 404 and res.json()["error"]["code"] == "not_found",
                "超出前端范围",
            )
        for headers in (
            {"host": "example.org"},
            {"origin": "https://example.org"},
            {"sec-fetch-site": "cross-site"},
        ):
            check(
                client.get("/api/v1/health", headers=headers).status_code == 403,
                "来源或 Host 校验未生效",
            )
        res = client.post("/api/v1/session", json={}, headers={"Origin": url})
        check(res.status_code == 403, "缺少操作标志")
        check(client.get(api + "/").status_code == 404, "正式服务仍分发旧页面")
        check(
            client.get(api + "/assets/app.js").status_code == 404,
            "正式服务仍分发旧脚本",
        )
        print(
            "API 边界通过，5 次未登录、6 次越界读取、4 次请求来源或标记不符、2 个旧入口均被拒绝。",
            flush=True,
        )


def paired_tabs(browser, url, config):
    probe = Probe(browser, url)
    probe.start()
    probe.enter(config)
    peer = probe.context.new_page()
    peer.on("pageerror", lambda _: probe.errors.append("第二个标签页运行异常"))
    peer.on("console", probe.record_console)
    peer.on("requestfailed", probe.network_failure)
    peer.on("response", probe.response)
    peer.goto(url + "/today")
    peer.locator(".recent .entry-row").first.click()
    expect(peer.get_by_role("dialog")).to_contain_text(COMPETITOR)
    probe.page.bring_to_front()
    probe.page.wait_for_load_state("networkidle")
    probe.logout()
    peer.get_by_text("本机服务已连接").wait_for()
    expect(peer.locator("#login-error")).to_contain_text("已失效")
    check(
        "语音笔记" not in peer.locator("body").inner_text(), "另一个标签页未清除旧内容"
    )
    probe.verify()
    probe.context.close()
    print("同一会话两个标签页退出后同步清屏，发起方仅退出一次。", flush=True)


def simulated_faults(browser, url, config, *, capture):
    probe = Probe(browser, url, capture=capture)
    p = probe.page
    probe.start()
    p.locator("#invitation").fill("wrong-code")
    p.locator("button.primary").click()
    p.get_by_text("邀请码不正确", exact=False).wait_for()
    check(p.locator("#invitation").input_value() == "", "失败后未清除邀请码")
    probe.shot("邀请码错误")
    probe.enter(config)

    # Force each failure once in an isolated profile. All surrounding reads are real.
    def reject(path, status, code):
        p.route(
            url + "/api/v1/" + path,
            lambda route: route.fulfill(
                status=status,
                json={"error": {"code": code, "message": "内部异常不应回显"}},
                headers={"cache-control": "no-store"},
            ),
            times=1,
        )

    reject("library/*", 404, "not_found")
    p.locator(".recent .entry-row").first.click()
    expect(probe.dialog).to_contain_text("已不存在")
    expect(probe.dialog).not_to_contain_text("内部异常")
    probe.shot("资料不存在")
    probe.dialog.get_by_text("重新读取").click()
    expect(probe.dialog).to_contain_text(COMPETITOR)
    probe.close()
    reject("projects", 503, "offline")
    p.locator(".refresh").click()
    expect(p.locator(".actions")).to_contain_text("连不上")
    expect(p.locator(".recent")).to_contain_text("竞品分析")
    probe.shot("项目暂不可读")
    p.locator(".actions").get_by_text("重新读取").click()
    expect(p.locator(".actions")).to_contain_text("语音笔记")
    p.route(
        url + "/api/v1/session/status",
        lambda route: route.abort("internetdisconnected"),
        times=1,
    )
    p.locator(".refresh").click()
    p.get_by_text("当前显示上次读取", exact=False).wait_for()
    probe.shot("离线保留")
    p.get_by_text("重新读取").click()
    expect(p.locator(".read-problem")).to_have_count(0)
    reject("projects", 403, "permission_denied")
    p.locator(".refresh").click()
    expect(p.locator("body")).to_contain_text("无法读取此内容")
    expect(p.locator("body")).not_to_contain_text("语音笔记")
    probe.shot("权限受限")
    p.get_by_text("重新连接", exact=True).click()
    expect(p.locator(".actions")).to_contain_text("语音笔记")
    probe.context.clear_cookies()
    p.locator(".refresh").click()
    p.locator("#login-error").wait_for()
    expect(p.locator("#login-error")).to_contain_text("已失效")
    check(not p.locator(".desk").count(), "已失效仍有私有信息")
    probe.shot("登录失效")
    check(not probe.errors, probe.errors)
    # A 403 must immediately clear the desk and cancel any parallel reads that
    # haven't finished. Count only cancellation of these four specific peers.
    cancelled = probe.failed[5:]
    check(
        all(
            method == "GET"
            and group in ("workspace", "library", "briefs", "jobs")
            and rest == ["fetch", "net::ERR_ABORTED"]
            for method, group, *rest in cancelled
        )
        and len(cancelled) == len({r[1] for r in cancelled}),
        "出现非预期的额外请求失败",
    )
    check(
        [(method, group) for method, group, *_ in probe.failed[:5]]
        == [
            ("POST", "session"),
            ("GET", "library"),
            ("GET", "projects"),
            ("GET", "session"),
            ("GET", "projects"),
        ],
        "故障与预期不符 " + str(probe.failed),
    )
    check(
        probe.failed[3][2:] == ("fetch", "net::ERR_INTERNET_DISCONNECTED"),
        "未出现预期断线",
    )
    check(
        [r[2] for r in probe.failed if len(r) == 3] == [401, 404, 503, 403],
        "错误状态与预期不符",
    )
    check(
        len(probe.console) <= 5 and all(s == "网络" for s in probe.console),
        "额外的控制台报错",
    )
    print(
        f"单独的故障验证通过，预期网络失败 5 次，权限被拒后取消 {len(cancelled)} 个在途读取，浏览器网络报错 {len(probe.console)} 条，脚本异常 0。",
        flush=True,
    )
    probe.context.close()


def run(name, *, capture=False, audit=False, quick=False):
    if name == "webkit" and (FRONTEND / "node_modules/.cache/playwright").exists():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(
            FRONTEND / "node_modules/.cache/playwright"
        )
    ensure_build()
    widths = [1440, 390] if quick else list(VIEWPORTS)
    with (
        tempfile.TemporaryDirectory(prefix="shizhi-qa-") as temp,
        browser_for(name) as browser,
    ):
        root = Path(temp).resolve()
        paths = Paths(root / "data", root / ".env")
        config = prepare(paths, root)
        app = application(config)
        with api_server(app) as api, web_server(api, demo=True) as (url, _):
            probe = Probe(browser, url, capture=capture, audit=audit)
            before = snapshot(app)
            tour(probe, config, widths)
            check(before == snapshot(app), "阅读触发了新增业务数据")
            print(
                f"{name} 虚构体验核对 {probe.visits} 处，用户路径控制台错误 0，失败请求 0",
                flush=True,
            )
            probe.context.close()
            access_boundaries(url, api)
            paired_tabs(browser, url, config)
            if name != "webkit":
                simulated_faults(browser, url, config, capture=capture)
            check(before == snapshot(app), "重连后业务记录数发生变化")
            evening(browser, url, config, app, widths, capture=capture, audit=audit)
        isolated = Config(Paths(root / "other-data", root / ".other-env"))
        clean = create_app(isolated.paths, legacy_ui=False, clock=lambda: AT)
        with api_server(clean) as api, web_server(api, demo=False) as (url, _):
            probe = Probe(browser, url, capture=capture, audit=audit)
            empty_instance(probe, isolated, widths)
            print(
                f"{name} 空白工作台核对 {probe.visits} 处，用户路径控制台错误 0，失败请求 0",
                flush=True,
            )
            probe.context.close()
