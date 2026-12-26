"""Production desktop ↔ local API ↔ independent mobile browser. No real account or relay.

From a built product: backend/.venv/bin/python -IB scripts/check_device_integration_browser.py
Use --frontend for an independent production build, --evidence for a new output directory.
"""

import argparse
import os
import sys
import tempfile
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
BACKEND = ROOT / "backend"


def local_only(event, args):
    if event in {
        "socket.connect",
        "socket.bind",
        "socket.sendto",
        "socket.getaddrinfo",
    }:
        address = args[0] if event == "socket.getaddrinfo" else args[1]
        if isinstance(address, tuple):
            address = address[0]
        if isinstance(address, str) and address not in (
            "localhost",
            "::1",
            "127.0.0.1",
        ):
            raise RuntimeError("Only loopback is permitted")


def no_model(*_args, **_kwargs):
    raise AssertionError("Device management must stay local")


@contextmanager
def host(frontend, folder):
    from unittest.mock import patch

    from conftest import FakeAccounts, open_client, sign_in
    from desk_host import api_server, desktop_server
    from fastapi.testclient import TestClient
    from reader_host import listener, run_reader

    from app.core.config import Paths
    from app.main import create_app
    from app.models.library import now_ms
    from app.reader import reader_app

    @contextmanager
    def mobile_site(state):
        with (
            listener() as sock,
            patch("app.reader.READER", frontend / ".next/reader"),
        ):
            origin = f"http://localhost:{sock.getsockname()[1]}"
            with run_reader(state, sock, "preview", origin, formal=True) as endpoint:
                yield endpoint

    paths = Paths.local()
    assert paths.data.parent == folder and paths.env.parent == folder
    app = create_app(
        paths,
        reader=mobile_site,
        accounts=FakeAccounts(),
        generate=no_model,
        legacy_ui=False,
    )
    with (
        api_server(app) as api,
        desktop_server(frontend / ".next/standalone", api, demo=False) as (url, _),
    ):
        admin = open_client(app)
        try:
            sign_in(admin)
            site = app.state.endpoint.origin
            app_reader = reader_app(app.state.db, app.state.endpoint, now_ms)
            with TestClient(
                app_reader,
                base_url=site,
                client=("127.0.0.1", 41234),
                headers={"Origin": site, "X-Shizhi-Action": "1"},
            ) as phone:
                yield SimpleNamespace(client=admin, state=app.state, phone=phone), url
        finally:
            admin.close()


def button(region, label):
    return region.get_by_role("button", name=label, exact=True)


def progress(msg):
    print(msg, flush=True)


def test(options, browser, phone_browser, t, origin):
    from library_support import call, project, upload
    from playwright.sync_api import expect
    from test_reading_devices import approve_migrated, begin, decrypt, send
    from test_reading_index import describe, timeline
    from test_reading_project_decisions import submit

    old = begin(t, call(t, "phones/code", "POST", confirm=True, label="旧版手机"))
    old.digits = decrypt(old, old.response, "pair")["digits"]
    approve_migrated(t, old)
    original = "云杉内部项目"
    private = "仅在电脑显示的访谈原稿"
    entry = upload(t, "春季研究.md", private)["entry"]
    plan = project(
        t, original, due="2031-02-26", stage="讨论样本", next_step="投递给原组员"
    )
    plan = describe(t, plan, "涉及原始报名人和个人日程。")
    context = browser.new_context(
        viewport={"width": 1320, "height": 936},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        service_workers="block",
    )
    issues, replies, writes = [], [], []

    drop_reply = False

    def route(req):
        nonlocal drop_reply
        request = req.request
        if not request.url.startswith(origin + "/"):
            issues.append("off-origin")
            req.abort()
            return
        path = urlsplit(request.url).path
        if "/scope" in path and request.method != "GET":
            writes.append((request.method, path.split("/scope", 1)[1]))
        if (
            drop_reply
            and path.endswith("/scope/summaries")
            and request.method == "POST"
        ):
            drop_reply = False
            upstream = req.fetch(max_retries=0, max_redirects=0)
            assert upstream.status == 200
            upstream.dispose()
            req.abort("failed")
            return
        req.continue_()

    context.route("**/*", route)
    page = context.new_page()
    page.set_default_timeout(6000)
    page.on("pageerror", lambda _: issues.append("runtime"))

    def response(r):
        if r.status >= 400:
            replies.append(r.status)
        if "/api/v1/" in r.url and "no-store" not in r.headers.get("cache-control", ""):
            issues.append("cache")

    page.on("response", response)
    page.goto(origin + "/login")
    page.get_by_text("本机服务已连接").wait_for()
    page.locator("#invitation").fill(t.state.config.read().invite)
    button(page, "进入拾知").click()
    page.locator("#today").wait_for()
    page.goto(origin + "/devices")
    page.get_by_label("设备名称").fill("随身手机")
    button(page, "生成配对二维码").click()
    page.get_by_alt_text("一次性配对二维码").wait_for()
    d = begin(t, call(t, "phones")["grant"])
    digits = decrypt(d, d.response, "pair")["digits"]
    page.get_by_label("手机上的六位数字").fill(digits)
    button(page, "确认配对").evaluate("b=>{b.click();b.click()}")
    current = page.locator(".device-row").filter(has_text="随身手机")
    previous = page.locator(".device-row").filter(has_text="旧版手机")
    dialog = page.get_by_role("dialog")
    button(current, "可见内容").wait_for()
    assert not page.locator(".qr-area,.verify-digits").count()
    assert digits not in page.locator("body").inner_text()
    del digits
    progress("01 配对并重复点击确认，只新增一台设备，核对数字和二维码已清除。")

    def screen(name):
        for width in [1320, 390, 320]:
            page.set_viewport_size(
                {"width": width, "height": 936 if width == 1320 else 844}
            )
            page.evaluate("()=>document.fonts.ready")
            for locator in [page.locator("html"), page.locator(".modal-body")]:
                if locator.count():
                    assert locator.evaluate(
                        "el=>el.scrollWidth <= el.clientWidth + 1"
                    ), (name, width)
            if options.audit:
                if not page.evaluate("Boolean(window.axe)"):
                    page.evaluate(
                        (ROOT / "frontend/node_modules/axe-core/axe.min.js").read_text()
                    )
                violations = page.evaluate(
                    """async ()=>(await window.axe.run()).violations.map(v=>v.id)"""
                )
                layout = page.evaluate("""() => {
                   const result=[], dialog=document.querySelector('dialog[open]');
                   if(dialog && !dialog.contains(document.activeElement))result.push('focus');
                   for(const link of (dialog || document).querySelectorAll("button, input, textarea, select, a:not(.skip)")){
                      const target=link.closest("label.work-check, label.device-option") || link;
                      const rect=target.getBoundingClientRect();
                      if(!rect.height && !rect.width)continue;
                      if(rect.left< -1 || rect.right>innerWidth+1)result.push('out-of-bounds');
                      if(rect.width<43.9 || rect.height<43.9)result.push(
                         target.tagName+' '+Math.round(rect.width)+'x'+Math.round(rect.height));
                   }
                   return result;
                }""")
                if violations or layout:
                    print("layout", name, width, violations, layout[:8], flush=True)
                    issues.append("accessibility")
            if options.evidence and width in (1320, 390):
                assert not page.locator(".qr-area,.verify-digits,#invitation").count()
                assert "#pair=" not in page.content()
                page.screenshot(
                    path=options.evidence / f"{name}-{width}.png", animations="disabled"
                )
        page.set_viewport_size({"width": 1320, "height": 936})

    def click(name):
        button(dialog, name).click()

    def scope(device=d):
        return call(t, "phones/" + device.id + "/scope")

    def mobile():
        return send(t, d, "projects")["items"]

    screen("devices")
    button(previous, "可见内容").click()
    dialog.get_by_text("旧版授权仍在生效").wait_for()
    assert scope(old)["legacy"] and not writes
    click("切换到逐条授权")
    click("取消")
    assert scope(old)["legacy"] and not writes
    click("切换到逐条授权")
    click("确认切换")
    button(dialog, "调整可见范围").wait_for()
    assert not scope(old)["legacy"] and not send(t, old)["actions"]
    click("完成")
    progress("02 旧设备读取与取消均保持原授权，确认后才转换，未带入项目。")

    button(current, "可见内容").click()
    click("调整可见范围")
    for key, initial in [("公开资讯", True), ("研究摘要", False), ("项目进度", False)]:
        toggle = dialog.get_by_role("switch", name=key)
        assert toggle.is_checked() == initial
        if not initial:
            toggle.check()
    assert not scope()["research"] and not scope()["projects"]
    screen("options")
    click("确认更改")
    button(dialog, "添加研究摘要").wait_for()
    assert scope()["projects"] and scope()["research"] and not mobile()
    assert not send(t, d)["items"] and not send(t, d)["actions"]
    progress("03 新设备默认仅公开。开启研究和项目后，未确认前两类内容均为空。")

    def preview():
        click("预览手机内容")
        button(dialog, "确认分享").wait_for()
        text = dialog.inner_text()
        assert all(
            s not in text
            for s in (original, private, entry["title"], plan["due"], plan["intro"])
        )

    def accept():
        button(dialog, "确认分享").evaluate("b=>{b.click();b.click()}")
        button(dialog, "调整可见范围").wait_for()

    click("添加研究摘要")
    dialog.get_by_role("button", name=entry["title"], exact=False).click()
    dialog.get_by_label("脱敏摘要").fill(private)
    click("预览手机内容")
    dialog.get_by_role("alert").wait_for()
    assert not scope()["summaries"]
    study = "三份访谈记录已完成交叉复核。"
    dialog.get_by_label("脱敏摘要").fill(study)
    preview()
    assert not scope()["summaries"]
    accept()
    assert [item["excerpt"] for item in send(t, d)["items"]] == [study]
    assert not send(t, old)["items"]
    progress("04 原文粘贴被拒绝，改写并确认后仅选中设备收到一条研究摘要。")

    def pick(name):
        click(name)
        dialog.get_by_role("button", name=original, exact=False).click()

    pick("添加项目摘要")
    dialog.get_by_label("脱敏摘要").fill("本周已完成第一批任务。")
    preview()
    accept()
    assert len(send(t, d)["actions"]) == 1 and not mobile()
    pick("添加项目进度")
    for name, value in [
        ("项目别名", "春季走访"),
        ("近期进度", "已整理三场访谈的共同发现。"),
        ("当前阶段", "待复核"),
        ("下一步", "核对原话与摘要。"),
        ("更新时间", "2026-12-26T16:40"),
        ("截止日", "2026-12-28"),
    ]:
        box = dialog.get_by_label(name)
        assert not box.input_value()
        box.fill(value)
    screen("draft")
    click("添加历程")
    dialog.get_by_label("日期 1").fill("12 月 25 日")
    dialog.get_by_label("历程 1", exact=True).fill("完成第一轮整理。")
    preview()
    assert not mobile() and len(send(t, d)["actions"]) == 1
    assert "替换" in dialog.inner_text()
    expect(button(dialog, "确认分享")).to_be_disabled()
    dialog.get_by_role("checkbox").check()
    click("返回修改")
    preview()
    expect(button(dialog, "确认分享")).to_be_disabled()
    screen("preview")
    dialog.get_by_role("checkbox").check()
    accept()
    result = mobile()
    assert len(result) == 1 and result[0]["due"] == "2026-12-28"
    assert result[0]["history"] == [["12 月 25 日", "完成第一轮整理。"]]
    assert not send(t, d)["actions"] and not send(t, old, "projects")["items"]
    assert all(
        x not in str(result) for x in (original, plan["intro"], plan["id"], plan["due"])
    )
    screen("shared")
    progress(
        "05 摘要转换为进度，确认前仍显示旧摘要。截止日单独核准，返回修改后需再次勾选。"
    )

    def edit_progress():
        button(
            dialog.locator(".device-saved").filter(has_text="春季走访"), "修改"
        ).click()
        dialog.get_by_label("截止日").wait_for()

    edit_progress()
    click("清空截止日")
    preview()
    assert not dialog.get_by_role("checkbox").count()
    accept()
    assert mobile() == [dict(result[0], due="")]
    edit_progress()
    dialog.get_by_label("下一步").fill("")
    dialog.get_by_label("截止日").fill("2027-01-04")
    preview()
    dialog.get_by_role("checkbox").check()
    accept()
    assert mobile() == [dict(result[0], due="2027-01-04", next="")]
    progress("06 单独清空截止日，保留其余进度。无下一步时也可单独显示已核准的截止日。")

    edit_progress()
    click("清空截止日")
    preview()
    describe(t, plan, "修订后仅供本组复查。", rev=plan["intro_version"])
    click("确认分享")
    dialog.get_by_role("alert").wait_for()
    assert not mobile() and not button(dialog, "确认分享").count()
    click("重新读取")
    pick("添加项目进度")
    dialog.get_by_label("项目别名").fill("春季走访")
    dialog.get_by_label("近期进度").fill("第二轮走访结束。")
    preview()
    submit(t, timeline(t, plan), "record", "progress", progress={"stage": "比对旧版本"})
    click("确认分享")
    dialog.get_by_role("alert").wait_for()
    assert not mobile() and not button(dialog, "确认分享").count()
    click("重新读取")
    assert len(scope()["summaries"]) == 1
    progress(
        "07 修改简介与项目进度分别使旧预览失效。两次冲突均未重投，研究摘要仍保留。"
    )

    click("撤下")
    click("取消")
    assert len(scope()["summaries"]) == 1
    click("撤下")
    click("确认撤下")
    button(dialog, "添加项目摘要").wait_for()
    assert not send(t, d)["items"]
    pick("添加项目摘要")
    dialog.get_by_label("脱敏摘要").fill("进度已提交复查。")
    preview()
    accept()
    click("全部关闭并撤下")
    click("确认全部关闭")
    button(dialog, "调整可见范围").wait_for()
    assert (
        not scope()["summaries"]
        and not scope()["public_news"]
        and not scope()["projects"]
    )
    click("调整可见范围")
    dialog.get_by_role("switch", name="项目进度").check()
    click("确认更改")
    button(dialog, "添加项目摘要").wait_for()
    assert not send(t, d)["actions"] and not mobile()
    click("完成")
    progress("08 取消撤下无影响，逐条撤下、全部关闭、重新开启均符合预期。")

    button(current, "可见内容").click()
    pick("添加项目摘要")
    text = "补充意见正在整理。"
    dialog.get_by_label("脱敏摘要").fill(text)
    preview()
    drop_reply = True
    click("确认分享")
    dialog.get_by_text("暂时无法核实是否已分享", exact=False).wait_for()
    assert not button(dialog, "确认分享").count()
    assert not drop_reply and len(scope()["summaries"]) == 1
    click("重新读取")
    dialog.get_by_text(text, exact=True).wait_for()
    assert writes.count(("POST", "/summaries")) == 4
    progress("09 已保存但浏览器没收到回执时，未显示成功、未重发，重读后只出现一条。")
    # Use an independent, signed-in desktop client to withdraw this grant.
    row = scope()
    call(
        t,
        "phones/" + d.id + "/scope/summaries/" + row["summaries"][0]["id"],
        "DELETE",
        version=row["version"],
        confirm=True,
    )
    with page.expect_response("**/scope"):
        page.evaluate("()=>document.dispatchEvent(new Event('visibilitychange'))")
    button(dialog, "添加项目摘要").wait_for()
    assert not dialog.get_by_text(text, exact=True).count()
    click("完成")
    button(previous, "可见内容").click()
    button(dialog, "调整可见范围").wait_for()
    call(t, "phones/" + old.id, "DELETE", confirm=True)
    click("重新读取")
    click("刷新设备列表")
    previous.get_by_text("已撤销", exact=True).wait_for()
    assert not button(previous, "可见内容").count()
    progress("10 另一窗口撤下内容后再读已清空，配对被撤销时会引导刷新设备列表。")

    button(current, "撤销").click()
    click("确认撤销")
    current.get_by_text("已撤销", exact=True).wait_for()
    send(t, d, "projects", 401)
    assert not button(current, "可见内容").count()
    assert not button(previous, "可见内容").count()
    assert writes.count(("POST", "/progress")) == 5
    assert writes.count(("POST", "/summaries")) == 4
    assert replies == [422, 409, 409, 409] and not issues, (replies, issues)
    assert not t.state.accounts.calls
    assert not page.evaluate(
        "()=>Object.values(localStorage).concat(Object.values(sessionStorage)).some(v=>v.includes('走访')||v.includes('交叉复核'))"
    )
    if options.audit:
        progress("5 个页面 × 3 种宽度，布局、点击区域、焦点和 axe 检查通过。")
    progress(
        "11 旧版整机撤销仍有效。没有重复提交、站外请求、模型调用或授权文本存入浏览器存储。"
    )

    # Pair the production reader in a fresh browser profile. No desktop cookies,
    # pairing numbers, or URLs are persisted in the evidence.
    site = t.state.endpoint.origin
    phone_context = phone_browser.new_context(
        viewport={"width": 390, "height": 844},
        has_touch=True,
        is_mobile=True,
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        service_workers="block",
    )

    def allow_phone(route):
        req = route.request
        path = urlsplit(req.url).path
        safe = {
            "GET": {"/", "/assets/reader.js", "/assets/reader.css"},
            "POST": {"/api/v1/pair", "/api/v1/reading"},
        }
        headers = req.all_headers()
        if (
            req.url != site + path
            or path not in safe.get(req.method, set())
            or headers.get("cookie")
            or headers.get("authorization")
        ):
            issues.append("unexpected reader route")
            return route.abort()
        if req.method == "POST":
            expected = (
                {"id", "public_key"}
                if path.endswith("pair")
                else {"id", "iv", "encrypted"}
            )
            if (
                set(req.post_data_json) != expected
                or headers.get("referer")
                or headers.get("origin") != site
            ):
                issues.append("unexpected reader body")
                return route.abort()
        route.continue_()

    phone_context.route("**/*", allow_phone)
    phone = phone_context.new_page()
    phone.set_default_timeout(8500)
    phone.on("pageerror", lambda _: issues.append("reader runtime"))
    page.get_by_label("设备名称").fill("联调手机")
    button(page, "生成配对二维码").click()
    link = page.get_by_role("link", name="打开手机预览").get_attribute("href")
    assert link.startswith(site + "/#pair=")
    phone.goto(link)
    del link
    digits = phone.locator(".phone-digits")
    digits.wait_for()
    assert phone.url == site + "/"
    page.get_by_label("手机上的六位数字").fill(digits.text_content())
    button(page, "确认配对").click()
    paired = page.locator(".device-row").filter(has_text="联调手机")
    button(paired, "可见内容").wait_for()
    nav = phone.locator(".phone-nav")
    nav.wait_for()
    cards = phone.locator(".progress-item")
    stories = phone.locator(".stream-rows article")
    no_project = phone.get_by_text("暂无可查看的项目进度", exact=True)

    def capture(label):
        assert not issues and not phone_context.cookies()
        assert not phone.locator(".phone-digits,[data-private]").count()
        assert not phone.evaluate("localStorage.length + sessionStorage.length")
        assert phone.evaluate("document.documentElement.scrollWidth<=innerWidth")
        content = phone.content()
        assert all(
            x not in content
            for x in (
                original,
                private,
                plan["intro"],
                plan["due"],
                entry["title"],
                plan["id"],
                entry["id"],
                "#pair=",
            )
        )
        if options.evidence:
            phone.screenshot(
                path=options.evidence / ("phone-" + label + "-390.png"),
                animations="disabled",
            )

    def navigate(tab):
        nav.locator('a[href="#' + tab + '"]').tap()

    navigate("projects")
    no_project.wait_for()
    capture("empty")
    button(paired, "可见内容").click()
    click("调整可见范围")
    dialog.get_by_role("switch", name="研究摘要").check()
    dialog.get_by_role("switch", name="项目进度").check()
    click("确认更改")
    click("添加研究摘要")
    dialog.get_by_role("button", name=entry["title"], exact=False).click()
    dialog.get_by_label("脱敏摘要").fill(study)
    preview()
    navigate("feed")
    phone.get_by_text("暂无可阅读的内容", exact=True).wait_for()
    assert not stories.count()
    accept()
    note = "本周走访任务已提交复查。"
    pick("添加项目摘要")
    dialog.get_by_label("脱敏摘要").fill(note)
    preview()
    accept()
    button(phone, "刷新").tap()
    expect(stories).to_have_count(2)
    for word in (note, study):
        expect(stories.filter(has_text=word)).to_have_count(1)
    capture("digest")
    navigate("projects")
    no_project.wait_for()
    progress(
        "12 电脑与手机阅读页分开配对。两份摘要仅确认后进入今日阅读，手机未把文字推成项目进度。"
    )

    pick("添加项目进度")
    for name, value in (
        ("项目别名", "松林走访"),
        ("近期进度", "已核对三份走访摘要。"),
        ("当前阶段", "整理"),
        ("更新时间", "2026-12-27T00:32"),
        ("截止日", "2027-01-05"),
    ):
        dialog.get_by_label(name).fill(value)
    preview()
    expect(button(dialog, "确认分享")).to_be_disabled()
    button(phone, "刷新项目进度").tap()
    no_project.wait_for()
    dialog.get_by_role("checkbox").check()
    accept()
    button(phone, "刷新项目进度").tap()
    expect(cards).to_have_count(1)
    expect(cards).to_contain_text("松林走访")
    expect(cards).to_contain_text("已核对三份走访摘要。")
    expect(cards.locator(".progress-updated")).to_have_attribute(
        "datetime", "2026-12-27T00:32"
    )
    expect(cards.locator("dl time")).to_have_attribute("datetime", "2027-01-05")
    assert "下一步" not in cards.inner_text()
    capture("progress")
    navigate("feed")
    expect(stories).to_have_count(1)
    expect(stories).to_contain_text(study)
    assert note not in phone.content()
    navigate("projects")
    expect(cards).to_have_count(1)
    button(dialog.locator(".device-saved").filter(has_text="松林走访"), "修改").click()
    click("清空更新时间")
    preview()
    dialog.get_by_role("checkbox").check()
    accept()
    button(phone, "刷新项目进度").tap()
    expect(cards.locator(".progress-updated")).to_have_count(0)
    expect(cards.locator("dl time")).to_have_attribute("datetime", "2027-01-05")
    assert "2026-12-27T00:32" not in phone.content()
    capture("due")
    progress(
        "13 桌面确认替换后，手机只保留新进度与独立研究摘要。清空更新时间不影响单独核准的截止日。"
    )

    click("全部关闭并撤下")
    click("确认全部关闭")
    button(dialog, "调整可见范围").wait_for()
    button(phone, "刷新项目进度").tap()
    no_project.wait_for()
    assert "松林走访" not in phone.content()
    navigate("feed")
    phone.get_by_text("暂无可阅读的内容", exact=True).wait_for()
    assert all(word not in phone.content() for word in (study, note))
    capture("cleared")
    click("完成")
    button(paired, "撤销").click()
    click("确认撤销")
    paired.get_by_text("已撤销", exact=True).wait_for()
    button(phone, "刷新").tap()
    phone.get_by_text("配对已失效或被撤销", exact=True).wait_for()
    assert not phone.locator(".reading-room,.progress-item,.phone-digits").count()
    assert not issues and not t.state.accounts.calls
    assert replies == [422, 409, 409, 409]
    phone_context.close()
    context.close()
    progress(
        "14 电脑清空后，手机重读时摘要、项目进度均已撤下。撤销整机后，手机提示配对失效。"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frontend", type=Path, default=ROOT / "frontend")
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument(
        "--phone-browser",
        choices=("same", "chromium", "webkit"),
        default="same",
        help="Run the isolated reader in the same or a different browser engine",
    )
    parser.add_argument(
        "--chromium-executable",
        type=Path,
        help="Optional Chromium executable when both engines use separate Playwright caches",
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Check accessibility, focus and touch target sizes",
    )
    options = parser.parse_args()
    options.frontend = options.frontend.resolve()
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("Use the backend Python with -IB")
    if not (options.frontend / ".next/standalone/server.js").is_file():
        parser.error("Build the desktop first")
    if not (options.frontend / ".next/reader/index.html").is_file():
        parser.error("Build the reader first")
    if options.evidence:
        options.evidence.mkdir(mode=0o700, exist_ok=False)
    sys.path[:0] = [str(SCRIPTS), str(BACKEND), str(BACKEND / "tests")]
    sys.addaudithook(local_only)
    from playwright.sync_api import sync_playwright

    with (
        tempfile.TemporaryDirectory(prefix="device-ui-") as base,
        sync_playwright() as driver,
    ):
        folder = Path(base).resolve()
        os.environ["SHIZHI_INSTANCE_DIR"] = str(folder)
        with ExitStack() as stack:

            def launch(name):
                engine = getattr(driver, name)
                opts = {}
                if name == "chromium" and options.chromium_executable:
                    executable = options.chromium_executable.resolve()
                    if not executable.is_file() or not os.access(executable, os.X_OK):
                        parser.error("Chromium executable is unavailable")
                    opts["executable_path"] = str(executable)
                    opts["env"] = {
                        k: v
                        for k, v in os.environ.items()
                        if k != "PLAYWRIGHT_BROWSERS_PATH"
                    }
                instance = engine.launch(headless=True, **opts)
                stack.callback(instance.close)
                return instance

            browser = launch(options.browser)
            phone_browser = (
                browser
                if options.phone_browser in ("same", options.browser)
                else launch(options.phone_browser)
            )
            progress(
                f"桌面 {browser.browser_type.name} {browser.version}，阅读页 {phone_browser.browser_type.name} {phone_browser.version}"
            )
            with host(options.frontend, folder) as (t, origin):
                test(options, browser, phone_browser, t, origin)


if __name__ == "__main__":

    def failure(kind, _value, tb):
        print("Check stopped:", kind.__name__)
        for frame in traceback.extract_tb(tb):
            if Path(frame.filename).name == Path(__file__).name:
                print(frame.name, frame.lineno)

    sys.excepthook = failure
    main()
