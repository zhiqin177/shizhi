"""Check the rebuilt workbench on disposable databases and real loopback servers.

Never inspect the owner's library. Only screenshots from controlled fixtures can
be captured. Errors report a step number, not HTML, URLs, request bodies or codes.
"""

import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import check_journal_ui as journal
import demo_journal
import demo_today
from app.core.config import OWNER, Config, Paths
from app.main import create_app
from app.repositories.owned import writing
from app.services.library import put_report
from check_operations_ui import (
    DeskProbe,
    SyntheticAccounts,
    button,
    check_project_decisions,
    source_state,
)
from check_today_ui import VIEWPORTS, browser_for, check, snapshot
from desk_host import FRONTEND, api_server, ensure_build, web_server
from playwright.sync_api import expect

EVIDENCE = Path(__file__).resolve().parents[1] / "docs/evidence/阶段3-8"
TERM = "落叶松样方"


def never_send(*args, **kwargs):
    raise RuntimeError("交互测试禁止调用外部模型")


def seed_reports(app):
    # Older than the first screen. The search target is in the body only.
    with writing(app.state.db) as db:
        for i in range(37):
            when = demo_today.AT - (i + 1) * 3 * 60_000
            if i == 36:
                title = "林间观测手册 · 核对记录"
                excerpt = TERM + "的记录已完成。需要在下次复测时核对海拔和坡向。"
            else:
                region = ["北坡", "南坡", "山脊", "溪谷", "林缘", "湿地"][i % 6]
                season = ["冬季", "秋季", "夏季", "春季", "前一年冬季", "前一年秋季"][
                    i // 6
                ]
                title = region + " · " + season + "植被观测记录"
                excerpt = [
                    "对照固定照片和标记点，记录植被覆盖率的变化。",
                    "复查样方边缘，确认记录中的坡度、光照与林下温度。",
                    "把手写编号与采集记录逐项比对，保留原始观察时间。",
                ][i % 3]
            text = f"# {title}\n{excerpt}\n样方编号 {i + 1:02d}"
            outcome, row = put_report(
                db,
                OWNER,
                f"林间观测-{i + 1:02d}.md",
                text,
                len(text.encode()),
                stamp=when,
            )
            check(outcome == "added", "虚构材料重复")
            row.created_at = row.updated_at = when


def private(pr):
    p = pr.page
    check(
        TERM not in unquote(p.url) and "植被" not in unquote(p.url),
        "关键词出现在页面地址",
    )
    check(
        not p.evaluate("localStorage.length + sessionStorage.length"),
        "浏览器写入了检索内容",
    )
    history = p.evaluate("JSON.stringify(history.state)")
    check(TERM not in history and "植被" not in history, "检索词进入了历史状态")


def lookup(pr, widths):
    p = pr.page
    p.keyboard.press("Control+k")
    field = pr.dialog.get_by_role("textbox")
    expect(field).to_be_focused()
    field.fill("林间")
    field.fill(TERM)
    expect(pr.dialog).to_contain_text("知识库匹配 1 条")
    expect(pr.dialog.locator(".matches button")).to_have_count(1)
    private(pr)
    pr.inspect("全库查找", widths)
    field.press("Enter")
    expect(pr.dialog.locator(".original")).to_contain_text(TERM)
    button(pr.dialog, "返回结果").click()
    expect(field).to_have_value(TERM)
    expect(field).to_be_focused()
    expect(pr.dialog).to_contain_text("知识库匹配 1 条")
    field.fill("植被")
    expect(pr.dialog).to_contain_text("知识库匹配 36 条")
    field.press("ArrowDown")
    second = pr.dialog.locator(".matches strong").nth(1).inner_text()
    field.press("Enter")
    expect(pr.dialog.locator(".sheet-title")).to_have_text(second)
    button(pr.dialog, "下一条资料").click()
    expect(pr.dialog.locator(".sheet-title")).not_to_have_text(second)
    button(pr.dialog, "上一条资料").click()
    expect(pr.dialog.locator(".sheet-title")).to_have_text(second)
    pr.close()
    private(pr)


def archive(pr, config, app, widths):
    p = pr.login(config)
    expect(p.locator(".recent")).to_contain_text("37 条资料")
    expect(p.locator(".recent")).not_to_contain_text("林间观测手册")
    check(
        p.locator(".recent").evaluate(
            "el=>el.previousElementSibling.className==='intro'"
        ),
        "资料未优先显示",
    )
    pr.inspect("无项目的今日", widths)
    before = snapshot(app)
    lookup(pr, widths)
    pr.visit("/projects")
    lookup(pr, widths)
    # Keep the keyword only across a same-tab navigation, never after a reload.
    p.keyboard.press("Control+k")
    pr.dialog.get_by_role("textbox").fill(TERM)
    expect(pr.dialog).to_contain_text("知识库匹配 1 条")
    pr.dialog.get_by_role("link", name="在知识库继续筛选").click()
    search = p.get_by_label("搜索知识库")
    expect(search).to_have_value(TERM)
    expect(p.locator(".library-row")).to_have_count(1)
    expect(p.locator(".library-row")).to_contain_text("林间观测手册")
    private(pr)
    p.locator(".work-finder").click()
    pr.dialog.get_by_role("textbox").fill("植被")
    expect(pr.dialog).to_contain_text("知识库匹配 36 条")
    pr.dialog.get_by_role("link", name="在知识库继续筛选").click()
    expect(search).to_have_value("植被")
    expect(p.locator(".result-head")).to_contain_text("36 条")
    private(pr)
    p.reload()
    expect(search).to_have_value("")
    expect(p.locator(".result-head")).to_contain_text("37 条")
    check(snapshot(app) == before, "只读查找发生写入")
    for name, title in [
        ("新建项目", "新建项目"),
        ("添加来源", "添加资料来源"),
        ("导入报告", "导入一份报告"),
    ]:
        button(p, "快捷添加").click()
        if name == "新建项目":
            pr.inspect("快捷添加", widths)
        pr.dialog.get_by_role("link", name=name).click()
        expect(pr.dialog.locator("h2").first).to_have_text(title)
        p.wait_for_function("!location.search.includes('action')")
        pr.close()
        p.reload()
        p.locator("main h1").first.wait_for()
        expect(pr.dialog).to_have_count(0)
    check(
        snapshot(app) == before
        and not any(method != "GET" and path != "session" for method, path in pr.log),
        "打开表单触发业务写入",
    )
    rows = p.locator(".catalogue-record")
    expect(rows).to_have_count(12)
    button(p, "紧凑显示").click()
    jump = p.get_by_label("跳转页码")
    jump.fill("5")
    expect(button(p, "跳转")).to_be_disabled()
    jump.fill("4")
    jump.press("Enter")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("林间观测手册")
    button(p, "上一页").click()
    expect(jump).to_have_value("3")
    button(p, "显示摘要").click()
    search = p.get_by_label("搜索知识库")
    search.fill("植被")
    search.press("Enter")
    expect(p.locator(".result-head")).to_contain_text("36 条")
    button(p, "报告").click()
    expect(p.get_by_role("button", name="移除筛选 · 报告")).to_be_visible()
    jump.fill("2")
    jump.press("Enter")
    expect(jump).to_have_value("2")
    expect(p.locator(".pager")).to_contain_text("第 2 / 3 页")
    pr.inspect("资料筛选与跳页", widths)
    trigger = rows.nth(2).locator(".preview-trigger")
    trigger.focus()
    trigger.press("Enter")
    expect(pr.dialog.locator(".original")).to_be_visible()
    button(pr.dialog, "下一条资料").click()
    expect(pr.dialog.locator(".sheet-title")).to_have_text(
        rows.nth(3).locator("strong").first.inner_text()
    )
    pr.inspect("连续预览", widths)
    button(pr.dialog, "回到列表").click()
    expect(search).to_have_value("植被")
    expect(jump).to_have_value("2")
    expect(trigger).to_be_focused()
    # Full details, including native browser Back, should return to the same row.
    for width, via_preview in ((1440, False), (390, True)):
        pr.resize(width)
        record = rows.nth(8)
        entry = record.locator(".library-row")
        title = entry.locator("strong").first.inner_text()
        entry.evaluate("a=>a.scrollIntoView({block:'center'})")
        original = p.evaluate("window.scrollY")
        check(original > 80, "未选中滚动区域")
        if via_preview:
            record.locator(".preview-trigger").click()
            pr.dialog.get_by_role("link", name="在知识库打开").click()
        else:
            entry.click()
        expect(p.locator(".work-heading h1")).to_have_text(title)
        private(pr)
        if via_preview:
            p.go_back()
        else:
            p.locator(".crumb a").click()
        expect(search).to_have_value("植被")
        expect(jump).to_have_value("2")
        expect(p.get_by_role("button", name="移除筛选 · 报告")).to_be_visible()
        expect(entry).to_be_focused()
        expect(entry).to_be_in_viewport()
        p.wait_for_function(
            "y => Math.abs(scrollY - y) < 4", arg=original, timeout=3500
        )
        private(pr)
    pr.resize(1440)
    button(p, "移除筛选 · 报告").click()
    expect(search).to_have_value("植被")
    expect(jump).to_have_value("1")
    record = rows.first
    name = record.locator("strong").first.inner_text()
    record.locator(".record-tools .icon-button").evaluate("b=>{b.click();b.click()}")
    expect(record.locator(".record-tools .icon-button")).to_have_attribute(
        "aria-pressed", "true"
    )
    check(pr.log.count(("PATCH", "library/{id}")) == 1, "重复收藏")
    private(pr)
    p.get_by_role("link", name="我的收藏").click()
    expect(p.locator(".saved-switch [aria-pressed=true]")).to_have_text("问答与报告")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text(name)
    pr.inspect("我的收藏", widths)
    button(p, "资讯与方法").click()
    expect(p.locator(".empty-box")).to_contain_text("还没有收藏")
    button(p, "问答与报告").click()
    record.locator(".record-tools .icon-button").click()
    expect(p.locator(".empty-box")).to_contain_text("还没有收藏问答")
    pr.visit("/library")
    expect(p.locator(".result-head")).to_contain_text("37 条")
    expect(record.locator(".record-tools .icon-button")).to_have_attribute(
        "aria-pressed", "false"
    )
    pr.visit("/projects?action=new")
    pr.dialog.get_by_label("项目名称").fill("林间记录")
    pr.dialog.get_by_label("加入跟进").check()
    button(pr.dialog, "创建并跟进").click()
    expect(p.locator("main h1")).to_have_text("林间记录")
    p.get_by_role("link", name="为此项目选择进度文件").click()
    expect(pr.dialog.get_by_label("对应项目").locator("option:checked")).to_have_text(
        "林间记录"
    )
    pr.close()
    check(not source_state(app), "预填项目自动接入来源")
    pr.verify()
    print(
        "跨 37 条资料的正文查找、接续筛选、详情与预览回位、快速切词、跳页、收藏、防重入、表单只预填通过。",
        flush=True,
    )


def workbench(pr, config, app, widths):
    p = pr.login(config)
    pr.inspect("今日与优先事项", widths)
    controls = p.get_by_role("group", name="按优先事项筛选")
    urgent = controls.get_by_role("button", name="到期与逾期")
    pr.activate(urgent)
    expect(p.locator(".actions .project-row")).to_have_count(1)
    expect(p.locator(".actions .project-row")).to_contain_text("今天")
    pr.activate(controls.get_by_role("button", name="待核对"))
    expect(p.locator(".actions .project-row")).to_have_count(1)
    pr.inspect("今日待核对", widths)
    pending = p.locator(".review-now")
    pr.activate(pending)
    expect(p.locator(".comparison")).to_contain_text("12 月 25 日")
    before = len(pr.log)
    # Only explicit ignore removes the deadline suggestion from the queue.
    button(p, "忽略期限建议").click()
    button(pr.dialog, "确认忽略").evaluate("b=>{b.click();b.click()}")
    expect(p.locator(".review-next")).to_contain_text("全部核对")
    expect(p.locator(".progress-summary")).to_contain_text("12 月 25 日")
    check_project_decisions(pr.log[before:], 1)
    pr.inspect("核对完成", widths)
    pr.activate(p.locator(".review-next a"))
    expect(p.locator(".review-now")).to_have_count(0)
    expect(p.locator(".actions .project-row")).to_have_count(3)
    pr.visit("/projects")
    expect(controls.get_by_role("button", name="待核对")).to_be_disabled()
    pr.activate(urgent)
    expect(p.locator(".project-link")).to_have_count(1)
    pr.inspect("到期项目", widths)
    pr.visit("/sources")
    before = source_state(app)
    pr.activate(p.locator(".source-overview").get_by_role("button", name="已启用"))
    check(
        p.locator(".source-card:visible").count()
        == sum(bool(x[1]) for x in before.values()),
        "来源筛选不符",
    )
    pr.activate(p.locator(".daily .source-links a").first)
    expect(p.get_by_role("combobox", name="来自")).to_have_value("grok_daily")
    expect(p.locator(".library-row").first).to_contain_text("Grok Bot")
    check(source_state(app) == before, "资料筛选改动了授权")
    pr.visit("/methods")
    pr.resize(390)
    methods = p.locator(".journal-options button")
    pr.activate(methods.nth(1))
    expect(p.locator(".selection-detail")).to_be_focused()
    pr.activate(button(p, "返回列表"))
    expect(methods.nth(1)).to_be_focused()
    pr.visit("/preferences")
    p.get_by_label("优先阅读", exact=True).fill("采样，录音")
    pr.activate(button(p, "移除主题 录音"))
    expect(p.get_by_label("优先阅读", exact=True)).to_have_value("采样")
    pr.activate(button(p, "7 天"))
    expect(p.get_by_label("提前几天标为临期")).to_have_value("7")
    pr.inspect("偏好待核对", widths)
    pr.activate(button(p, "放弃修改"))
    pr.verify()
    print(
        "今日待核对、到期筛选、保留原日期、返回队列、来源到资料、方法列表回位、偏好草稿通过。",
        flush=True,
    )


def reading(pr, mobile, config, app, widths):
    p = pr.login(config)
    pr.visit("/briefs")
    pr.contains(".edition-title", "拾知晚报")
    pr.inspect("电脑晚报阅读工具", widths)
    on_desk = len(pr.log)
    links = p.locator(".edition-spine .book-rows button:visible")
    expect(links).to_have_count(3)
    for index in [1, 2, 0]:
        pr.activate(links.nth(index))
        heading = p.locator(".edition-body>section").nth(index).locator("h2")
        expect(heading).to_be_focused()
        expect(heading).to_be_in_viewport()
        check(
            heading.evaluate("""h=>h.getBoundingClientRect().top>=
            document.querySelector('.reading-tools').getBoundingClientRect().bottom-1"""),
            "工具栏遮挡了目录指定的小节",
        )
    check(len(pr.log) == on_desk, "封面目录重复请求简报")
    pr.visit("/devices")
    before = snapshot(app), source_state(app)
    journal.pair(pr, mobile, widths, capture=False)
    phone = mobile.page
    mobile.contains(".phone-cover", "拾知晚报")
    mobile.inspect("手机今日", widths)
    mobile.activate(phone.locator(".phone-shortcuts a[href='#history']"))
    expect(phone.locator(".press-card")).to_have_count(2)
    mobile.activate(phone.locator(".press-card").last)
    mobile.contains(".edition-title", "拾知午报")
    mobile.inspect("手机午报", widths)
    origin = phone.url
    total = len(mobile.log)
    tools = phone.locator(".reading-tools")
    mobile.activate(tools.get_by_role("button", name="研究"))
    expect(phone.locator(".edition-body>section").nth(1).locator("h2")).to_be_focused()
    middle = (
        phone.locator(".edition-body>section").nth(1).locator(".edition-story").nth(1)
    )
    middle.evaluate("n=>window.scrollBy(0,n.getBoundingClientRect().top-72)")
    before_size = middle.evaluate("n=>n.getBoundingClientRect().top")
    mobile.activate(button(phone, "大字阅读"))
    phone.wait_for_function("() => !!document.querySelector('.reading-large')")
    check(
        abs(middle.evaluate("n=>n.getBoundingClientRect().top") - before_size) < 4,
        "字号切换后阅读位置变化过大",
    )
    expect(phone.locator(".reading-large")).to_have_count(1)
    check(
        phone.locator(".edition-story>p").first.evaluate(
            "n=>parseFloat(getComputedStyle(n).fontSize)>=19"
        ),
        "未切换正文字号",
    )
    for width in widths:
        mobile.resize(width)
        mobile.activate(tools.get_by_role("button", name="研究"))
        check(
            phone.locator(".edition-body>section")
            .nth(1)
            .locator("h2")
            .evaluate(
                """n=>n.getBoundingClientRect().top >= document.querySelector('.reading-tools').getBoundingClientRect().bottom-1"""
            ),
            "手机跳转标题被遮挡",
        )
        mobile.shot("简报分栏与大字")
    mobile.resize(390)
    story = phone.locator(".edition-body>section").nth(1).locator(".edition-story")
    check(story.count() >= 2, "缺少连续阅读样例")
    opener = story.first.get_by_role("button")
    mobile.activate(opener)
    mobile.activate(button(mobile.dialog, "下一条摘录"))
    expect(mobile.dialog.locator("h3")).to_have_text(
        story.nth(1).locator("h3").inner_text()
    )
    mobile.inspect("连续查阅出处", widths)
    mobile.activate(button(mobile.dialog, "上一条摘录"))
    expect(mobile.dialog.locator("h3")).to_have_text(
        story.first.locator("h3").inner_text()
    )
    mobile.close(opener)
    mobile.activate(tools.get_by_role("button", name="资讯"))
    mobile.activate(button(phone, "回到顶部"))
    phone.wait_for_function("window.scrollY<2")
    check(
        phone.url == origin and len(mobile.log) == total,
        "阅读工具改变地址或发起业务请求",
    )
    mobile.activate(phone.get_by_role("link", name="返回", exact=True))
    expect(phone.locator(".press-card")).to_have_count(2)
    mobile.activate(phone.locator(".press-card").first)
    mobile.contains(".edition-title", "拾知晚报")
    expect(button(phone, "大字阅读")).to_have_attribute("aria-pressed", "true")
    mobile.inspect("手机晚报大字", widths)
    mobile.activate(tools.get_by_role("button", name="研究"))
    phone.wait_for_function("window.scrollY>100")
    current = phone.evaluate("window.scrollY")
    mobile.activate(phone.locator(".phone-nav a[href='#home']"))
    mobile.contains(".phone-cover", "拾知晚报")
    mobile.activate(phone.locator(".phone-cover"))
    mobile.contains(".edition-title", "拾知晚报")
    phone.wait_for_function(
        "n=>Math.abs(window.scrollY-n)<4", arg=current, timeout=3500
    )
    journal.verify_storage(phone, paired=True)
    check(before == (snapshot(app), source_state(app)), "阅读操作改变原库")
    pr.activate(button(p, "撤销"))
    pr.activate(button(pr.dialog, "确认撤销"))
    p.get_by_text("已撤销", exact=True).wait_for()
    if button(phone, "刷新").count():
        mobile.activate(button(phone, "刷新"))
    phone.get_by_text("配对已失效或被撤销").wait_for()
    check(
        not phone.locator(".reading-tools,.edition-body,.edition-quote").count(),
        "失效时未清空阅读内容",
    )
    mobile.fail_as_expected("POST", "reading", 401)
    journal.verify_storage(phone, paired=False)
    pr.verify()
    mobile.verify()
    print(
        "电脑封面目录、手机往期返回、栏目定位、连续摘录、大字与阅读回位、回到顶部、无额外请求与撤销清屏通过。",
        flush=True,
    )


def run(engine, capture, quick=False, section="all"):
    if "SHIZHI_INSTANCE_DIR" in os.environ or EVIDENCE.is_symlink():
        raise SystemExit("不接受外部实例或证据链接。")
    if engine == "webkit" and (FRONTEND / "node_modules/.cache/playwright").is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(
            FRONTEND / "node_modules/.cache/playwright"
        )
    if capture and (quick or engine != "chrome"):
        raise SystemExit("交付截图须使用 Chrome 四档完整检查。")
    ensure_build()
    widths = [1440, 390] if quick else list(VIEWPORTS)
    journal.EVIDENCE = EVIDENCE
    count = 0
    with (
        tempfile.TemporaryDirectory(prefix="shizhi-ux-") as folder,
        browser_for(engine) as browser,
    ):
        root = Path(folder).resolve()
        if section in ("all", "archive"):
            cfg = Config(Paths(root / "user", root / ".local-config"))
            app = create_app(
                cfg.paths,
                legacy_ui=False,
                clock=lambda: demo_today.AT,
                accounts=SyntheticAccounts(),
                generate=never_send,
            )
            with api_server(app) as api, web_server(api, demo=False) as (url, _):
                seed_reports(app)
                pr = DeskProbe(browser, url, capture=capture, audit=True)
                pr.evidence = EVIDENCE
                archive(pr, cfg, app, widths)
                count += pr.visits
                pr.context.close()
        if section in ("all", "desk"):
            desk = root / "desk"
            desk.mkdir()
            cfg = demo_today.prepare(Paths(desk / "data", desk / ".env"), desk)
            app = demo_today.application(cfg)
            with api_server(app) as api, web_server(api, demo=True) as (url, _):
                pr = DeskProbe(browser, url, capture=capture, audit=True)
                pr.evidence = EVIDENCE
                workbench(pr, cfg, app, widths)
                count += pr.visits
                pr.context.close()
        if section in ("all", "reader"):
            directory = root / "reader"
            directory.mkdir()
            cfg = demo_journal.prepare(directory)
            app = demo_journal.application(cfg)
            with api_server(app) as api, web_server(api, demo=True) as (url, _):
                pr = journal.JournalProbe(browser, url, capture=capture, audit=True)
                mobile = journal.Mobile(
                    browser,
                    app.state.endpoint.origin,
                    capture=capture,
                    audit=True,
                    touch=True,
                )
                reading(pr, mobile, cfg, app, widths)
                count += pr.visits + mobile.visits
                pr.context.close()
                mobile.context.close()
    print(f"{engine} 交互专项核对 {count} 处，布局、无障碍、控制台及请求边界通过。")
