"""Stage 3-3 on two isolated origins. Never expose a QR, URL, digits or invitation in evidence."""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import Config, Paths
from app.main import create_app
from check_operations_ui import DeskProbe, button, source_state
from check_today_ui import VIEWPORTS, browser_for, check, snapshot
from demo_journal import AT, application, prepare
from desk_host import FRONTEND, api_server, ensure_build, web_server
from playwright.sync_api import expect

EVIDENCE = FRONTEND.parent / "docs/evidence/阶段3-3"


class JournalProbe(DeskProbe):
    @staticmethod
    def group(url):
        path = urlsplit(url).path
        if path.startswith("/api/v1/journal/"):
            return re.sub(
                r"[a-f0-9]{32}", "{id}", path.removeprefix("/api/v1/journal/")
            )
        return DeskProbe.group(url)

    def shot(self, name):
        capture = self.capture
        self.capture = False
        try:
            super().shot(name)
        finally:
            self.capture = capture
        if capture:
            p = self.page
            width = p.viewport_size["width"]
            EVIDENCE.mkdir(parents=True, exist_ok=True)
            p.mouse.move(1, 1)
            p.screenshot(
                path=EVIDENCE / f"{name}-{width}px.png",
                full_page=not self.dialog.count() and not p.locator(".pocket").count(),
                mask=[p.locator("[data-private]")],
                mask_color="#d3e5db",
                caret="initial",
            )

    def visit(self, path):
        super().visit(path)
        self.page.locator(".work-main h1").first.wait_for()
        self.page.locator(".work-loading").wait_for(state="hidden")

    def contains(self, selector, text):
        expect(self.page.locator(selector)).to_contain_text(text)

    def fail_as_expected(self, method, path, status):
        check((method, path, status) in self.failed, "未看到预期错误 " + path)
        self.failed.remove((method, path, status))
        if "网络" in self.console:
            self.console.remove("网络")


class Mobile(JournalProbe):
    scan_qr = False

    def inspect(self, name, widths):
        # Exercise real narrow-screen interactions in between the layout audits.
        super().inspect(name, widths)
        self.resize(390)

    def guard(self, route):
        req = route.request
        path = urlsplit(req.url).path
        if req.method == "POST":
            if path not in ("/api/v1/reading", "/api/v1/pair") or req.headers.get(
                "cookie"
            ):
                self.errors.append("手机页面请求了未授权的功能")
                route.abort()
                return
        elif path not in (
            "/",
            "/assets/reader.js",
            "/assets/reader.css",
            "/favicon.ico",
        ):
            self.errors.append("手机页面引入了额外资源")
            route.abort()
            return
        super().guard(route)

    def response(self, res):
        super().response(res)
        if "no-store" not in res.headers.get("cache-control", ""):
            self.errors.append("手机端出现缓存")


def confirm_noon(pr, widths):
    path = FRONTEND.parent / "backend/app/resources/insights_check.json"
    clips = json.loads(path.read_text())
    check(len(clips) == 5, "午报样本数不对")
    for item in clips:
        card = pr.page.locator(".edition-story").filter(has_text=item["text"])
        expect(card).to_have_count(1)
        check(
            card.locator(":scope > p").text_content() == item["text"],
            "有一条午报摘录不符",
        )
        source = card.get_by_role("button")
        pr.activate(source)
        expect(pr.dialog).to_contain_text("Grok Bot 日报")
        expect(pr.dialog).to_contain_text("09:00")
        check(
            pr.dialog.locator(".edition-quote").text_content() == item["text"],
            "引用错位",
        )
        if item["ref"] == "N2":
            platform = "手机" if isinstance(pr, Mobile) else "电脑"
            pr.inspect(platform + "午报评测出处", widths)
        pr.close(source)


def verify_storage(phone, *, paired):
    # Return a boolean only. No fingerprint or stored values leave the test tab.
    ok = phone.evaluate(
        """expectActive=>new Promise((resolve, reject)=>{
      const request=indexedDB.open("shizhi-reading");
      request.onerror=()=>reject(new Error("unavailable"));
      request.onsuccess=()=>{
        const db=request.result;
        const t=db.transaction("device","readonly");
        const r=t.objectStore("device").getAll();
        t.oncomplete=()=>{
          db.close();
          const list=r.result, active=list[0];
          if(!expectActive) return resolve(list.length===0);
          resolve(list.length===1 && Object.keys(active).sort().join() === "id,inbound,outbound" &&
            typeof active.id === "string" && [active.inbound,active.outbound]
              .every(k=>k instanceof CryptoKey && k.extractable===false));
        };
        t.onabort=()=>reject(new Error("unavailable"));
      };
    })""",
        paired,
    )
    check(ok, "手机持久化内容或撤销清理不符")


def read_tour(pr, widths):
    p = pr.page
    pr.activate(p.locator('.sidebar a[href="/briefs"]'))
    pr.contains(".edition-title", "拾知晚报")
    pr.contains(".edition-actions", "12 月 27 日")
    pr.contains(".edition-body", "迟到收录")
    pr.inspect("电脑晚报", widths)
    source = (
        p.locator(".edition-story")
        .filter(has_text="录音环境补充说明")
        .get_by_role("button")
    )
    source.focus()
    source.press("Enter")
    expect(pr.dialog).to_contain_text("11:42")
    expect(pr.dialog).to_contain_text("12:12")
    pr.inspect("电脑迟到摘录", widths)
    pr.close(source)
    pr.activate(p.locator(".edition-tabs a").filter(has_text="午报"))
    pr.contains(".edition-title", "拾知午报")
    pr.contains(".edition-actions", "12 月 25 日")
    pr.contains(".edition-body", "220 毫秒")
    expect(p.locator(".edition-body")).not_to_contain_text("迟到收录")
    pr.inspect("电脑午报", widths)
    confirm_noon(pr, widths)
    p.reload()
    pr.contains(".edition-title", "拾知午报")
    pr.activate(p.locator(".edition-heading a").filter(has_text="往期简报"))
    expect(p.locator(".press-card")).to_have_count(2)
    pr.inspect("电脑往期书架", widths)
    pr.activate(p.locator(".press-card").last)
    pr.contains(".edition-title", "拾知午报")
    p.go_back()
    expect(p.locator(".press-card")).to_have_count(2)
    p.go_forward()
    pr.contains(".edition-title", "拾知午报")
    pr.activate(p.locator(".edition-tabs a").filter(has_text="实时"))
    pr.contains(".edition-title", "实时收录")
    pr.contains(".edition-body", "星图 1.0")
    expect(p.locator(".edition-body")).not_to_contain_text("220 毫秒")
    pr.inspect("电脑实时", widths)
    print("电脑阅读、出处、往期、后退与刷新通过。", flush=True)


def scan_rendered_code(desk, code, expected, widths):
    """Optional macOS check. Decode the rendered pixels with no unmasked file on disk."""
    check(expected.startswith("http://localhost:"), "本机识码只接收隔离预览地址")
    script = Path(__file__).with_name("check_preview_qr.swift")
    for width in widths:
        desk.resize(width)
        if desk.context.browser.browser_type.name == "webkit":
            # Playwright's WebKit screenshot adds an inline style even with
            # caret="initial". Keep the site's CSP intact. Use the loaded
            # same-origin image at its on-screen size after a visibility check.
            code.scroll_into_view_if_needed()
            pixels = code.evaluate("""el => {
              const r = el.getBoundingClientRect();
              if (document.elementFromPoint(r.x+r.width/2, r.y+r.height/2)!==el) return "";
              const canvas = document.createElement("canvas");
              canvas.width = Math.round(r.width);
              canvas.height = Math.round(r.height);
              canvas.getContext("2d").drawImage(el, 0, 0, canvas.width, canvas.height);
              return canvas.toDataURL("image/png").split(",")[1];
            }""")
            check(bool(pixels), f"{width} px 的二维码被遮挡")
            image = base64.b64decode(pixels, validate=True)
        else:
            image = code.screenshot(type="png", caret="initial")
        result = subprocess.run(
            ["/usr/bin/swift", str(script)],
            input=expected.encode("utf-8") + b"\n" + image,
            timeout=70,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,  # Validate the exit status with the result below.
        )
        check(result.returncode == 0, f"{width} px 的本机预览二维码未通过系统解码核对")
    desk.resize(1440)
    print("系统识码通过。每档宽度下的二维码均与独立阅读页一致。", flush=True)


def request_pairing(desk, mobile, widths, *, capture=True):
    p = desk.page
    phone = mobile.page
    offer = button(p, "生成配对二维码")
    offer.evaluate("b=>{b.click();b.click()}")
    link = p.get_by_role("link", name="打开手机预览")
    link.wait_for()
    code_image = p.locator(".qr-area img")
    code_image.evaluate("el=>el.decode()")
    check(code_image.evaluate("el=>el.naturalWidth>100"), "二维码未渲染")
    if capture:
        desk.inspect("电脑等待扫码", widths)
    address = link.get_attribute("href")
    check(address.startswith(mobile.root + "/#pair="), "预览未指向独立入口")
    if capture and mobile.scan_qr:
        scan_rendered_code(desk, code_image, address, widths)
    mobile.resize(390)
    phone.goto(address)
    phone.locator(".phone-digits").wait_for()
    check(phone.url == mobile.root + "/", "手机未移除配对地址")
    check(not phone.locator(".edition-actions").count(), "电脑确认前看到了简报")
    digits = phone.locator(".phone-digits").text_content()
    verify = p.get_by_label("手机上的六位数字")
    verify.wait_for()
    if capture:
        mobile.inspect("手机等待确认", widths)
        desk.inspect("电脑核对申请", widths)
    return verify, digits


def pair(desk, mobile, widths, *, capture=True):
    p = desk.page
    phone = mobile.page
    verify, digits = request_pairing(desk, mobile, widths, capture=capture)
    verify.fill(digits)
    button(p, "确认配对").evaluate("b=>{b.click();b.click()}")
    button(p, "撤销").first.wait_for()
    phone.locator(".phone-cover").wait_for(timeout=12000)
    check(
        digits not in phone.locator("body").inner_text()
        and not phone.locator(".phone-digits").count(),
        "核对数字未清空",
    )
    check(not mobile.context.cookies(), "手机获得电脑会话")
    if capture:
        desk.inspect("电脑已配对", widths)


def phone_tour(pr, mobile, widths, app):
    pr.visit("/devices")
    pr.inspect("电脑手机访问", widths)
    before = snapshot(app), source_state(app)
    pair(pr, mobile, widths)
    check(
        pr.log.count(("POST", "phones/code"))
        == pr.log.count(("POST", "phones/confirm"))
        == 1,
        "配对重复提交",
    )
    print("扫码对应的浏览器入口、双向核对、重复点击通过。", flush=True)
    phone = mobile.page
    mobile.contains(".phone-cover", "拾知晚报")
    mobile.contains(".edition-actions", "12 月 27 日")
    mobile.inspect("手机今日", widths)
    mobile.resize(390)
    mobile.activate(phone.locator(".phone-cover"))
    mobile.contains(".edition-title", "拾知晚报")
    mobile.contains(".edition-body", "迟到收录")
    mobile.inspect("手机晚报", widths)
    src = (
        phone.locator(".edition-story")
        .filter(has_text="录音环境补充说明")
        .get_by_role("button")
    )
    mobile.activate(src)
    expect(mobile.dialog).to_contain_text("12:12")
    mobile.inspect("手机研究摘录", widths)
    mobile.close(src)
    mobile.activate(phone.locator(".edition-tabs a").filter(has_text="午报"))
    mobile.contains(".edition-title", "拾知午报")
    mobile.contains(".edition-body", "220 毫秒")
    mobile.contains(".edition-actions", "12 月 25 日")
    mobile.inspect("手机午报", widths)
    confirm_noon(mobile, widths)
    verify_storage(phone, paired=True)
    phone.reload()
    mobile.contains(".edition-body", "220 毫秒")
    for _ in range(2):
        with phone.expect_response("**/api/v1/reading"):
            mobile.activate(button(phone, "刷新"))
        expect(button(phone, "刷新")).to_be_enabled()
    mobile.contains(".edition-actions", "12 月 25 日")
    mobile.activate(phone.locator(".phone-bar a").last)
    expect(phone.locator(".press-card")).to_have_count(2)
    mobile.inspect("手机往期书架", widths)
    phone.go_back()
    mobile.contains(".edition-body", "220 毫秒")
    mobile.activate(phone.locator(".edition-tabs a").filter(has_text="实时"))
    mobile.contains(".edition-body", "星图 1.0")
    mobile.inspect("手机实时", widths)
    mobile.resize(390)
    mobile.context.set_offline(True)
    phone.locator(".phone-error").wait_for()
    mobile.contains(".edition-body", "星图 1.0")
    mobile.inspect("手机断线", widths)
    mobile.context.set_offline(False)
    phone.locator(".phone-error").wait_for(state="hidden")
    mobile.contains(".edition-body", "星图 1.0")
    mobile.activate(phone.locator('.phone-nav a[href="#connection"]'))
    mobile.contains(".phone-connection", "已连接")
    mobile.inspect("手机连接", widths)
    mobile.activate(button(phone, "退出并撤销此设备"))
    mobile.dialog.wait_for()
    mobile.inspect("手机退出确认", widths)
    mobile.close()
    mobile.activate(phone.locator('.phone-nav a[href="#home"]'))
    phone.locator(".phone-cover").wait_for()
    check((snapshot(app), source_state(app)) == before, "手机刷新改变了业务记录或授权")
    pr.verify()
    mobile.verify()
    print("两期与实时、刷新、断线恢复、无采集与模型任务通过。", flush=True)
    pr.activate(button(pr.page, "撤销"))
    pr.dialog.wait_for()
    pr.inspect("电脑撤销确认", widths)
    pr.activate(button(pr.dialog, "确认撤销"))
    pr.page.get_by_text("已撤销", exact=True).wait_for()
    pr.inspect("电脑已撤销", widths)
    if button(phone, "刷新").count():
        mobile.activate(button(phone, "刷新"))
    phone.get_by_text("配对已失效或被撤销").wait_for()
    check(
        not phone.locator(".edition-actions,.phone-cover,.phone-digits").count(),
        "撤销后未清屏",
    )
    mobile.fail_as_expected("POST", "reading", 401)
    mobile.verify()
    mobile.inspect("手机已失效", widths)
    phone.reload()
    phone.get_by_text("扫码连接你的电脑").wait_for()
    check(not phone.locator(".phone-cover").count(), "设备仍驻留")
    verify_storage(phone, paired=False)
    mobile.verify()
    pair(pr, mobile, widths, capture=False)
    mobile.verify()
    mobile.activate(phone.locator('.phone-nav a[href="#connection"]'))
    mobile.activate(button(phone, "退出并撤销此设备"))
    mobile.activate(button(phone, "确认退出"))
    phone.get_by_text("已退出并撤销此设备").wait_for()
    pr.activate(button(pr.page, "刷新状态"))
    expect(pr.page.get_by_text("已撤销", exact=True)).to_have_count(2)
    mobile.verify()
    print("电脑撤销、手机主动退出和重新加载通过。", flush=True)


def cancel_tour(desk, mobile, widths):
    p, phone = desk.page, mobile.page
    verify, digits = request_pairing(desk, mobile, widths, capture=False)
    # Intentionally submit a different final digit once. Do not log either number.
    verify.fill(digits[:-1] + str((int(digits[-1]) + 1) % 10))
    desk.activate(button(p, "确认配对"))
    desk.contains(".pairing [role=alert]", "数字不一致")
    desk.fail_as_expected("POST", "phones/confirm", 422)
    expect(verify).to_have_value("")
    expect(button(p, "确认配对")).to_be_disabled()
    desk.inspect("电脑核对未通过", widths)
    expect(phone.locator(".phone-digits")).to_be_visible()
    check(
        not phone.locator(".phone-cover,.edition-body").count(),
        "未核对成功就看到了简报",
    )
    desk.activate(button(p, "取消本次配对"))
    desk.contains(".work-note", "已取消")
    phone.get_by_text("配对已失效或被撤销").wait_for()
    mobile.fail_as_expected("POST", "reading", 401)
    check(not phone.locator(".phone-digits,.phone-cover").count(), "取消后未清屏")
    expect(button(p, "生成配对二维码")).to_be_enabled()
    expect(button(p, "撤销")).to_have_count(0)
    desk.inspect("电脑取消配对", widths)
    mobile.verify()
    desk.verify()
    print("核对错误不放行，取消配对清空手机核对信息，不产生授权。", flush=True)


def enter_search(pr, query):
    p = pr.page
    p.get_by_role("searchbox").fill(query)
    pr.activate(button(p, "查找"))


def item_tour(pr, widths):
    p = pr.page
    pr.visit("/news")
    pr.contains(".journal-title", "星图-1.0")
    pr.inspect("观察主题", widths)
    pr.activate(p.locator(".journal-options button").filter(has_text="弦音-2.1"))
    pr.contains(".guidance", "暂无独立评测")
    expect(p.locator(".topic-panel")).not_to_contain_text("220 毫秒")
    pr.inspect("观察新版缺口", widths)
    pr.activate(p.locator(".journal-options button").filter(has_text="弦音-2.0"))
    pr.contains(".journal-title", "弦音-2.0")
    expect(p.locator(".journal-evidence")).to_have_count(4)
    expect(p.locator(".evidence-limit")).to_have_count(2)
    pr.contains(".topic-panel", "未测嘈杂环境")
    pr.inspect("观察同版证据", widths)
    enter_search(pr, "弦音 2.0")
    expect(p.locator(".journal-options button")).to_have_count(1)
    pr.contains(".topic-panel", "220 毫秒")
    p.get_by_label("按来源找主题").select_option("independent")
    pr.contains(".topic-panel", "220 毫秒")
    expect(p.locator(".journal-evidence")).to_have_count(4)
    test = p.locator(".journal-evidence").filter(has_text="220 毫秒")
    pr.activate(test.get_by_role("link", name="回查日报").first)
    p.wait_for_url(re.compile("/library/[a-f0-9]{32}$"))
    p.locator(".work-main h1").wait_for()
    pr.contains(".work-main", "220 毫秒")
    pr.visit("/news")
    enter_search(pr, "220 毫秒")
    trigger = button(test, "核对证据")
    pr.activate(trigger)
    expect(pr.dialog).to_contain_text("未测嘈杂环境")
    pr.inspect("核对评测依据", widths)
    pr.close(trigger)
    pr.activate(button(test, "收藏"))
    select = p.get_by_label("关联项目")
    select.select_option(label="语音笔记")
    pr.inspect("收藏关联项目", widths)
    button(p, "确认收藏").evaluate("b=>{b.click();b.click()}")
    pr.contains(".work-note", "语音笔记")
    expect(button(test, "修改关联")).to_be_visible()
    enter_search(pr, "不存在的型号")
    pr.contains(".empty-box", "没有可用")
    pr.inspect("观察搜索无结果", widths)
    pr.activate(button(p, "清除筛选"))
    pr.activate(p.locator(".journal-options button").filter(has_text="是否值得上线"))
    pr.activate(button(p, "整理为方法"))
    p.get_by_label("方法标题").fill("我的语音上线核对")
    p.get_by_label("适用场景").fill("语音测试已准备好一批相同的短句")
    p.get_by_label("不适用的情况").fill("替换了设备或录音环境")
    p.get_by_label("操作步骤").fill("用相同录音对照")
    p.get_by_label("一个例子").fill("把待定期限写成周五，应先停下。")
    p.get_by_label("可复用模板").fill("任务与场景｜\n原结果｜\n本次结果｜\n停止条件｜")
    pr.activate(button(p, "保存方法"))
    expect(pr.dialog).to_contain_text("2 到 8 行")
    pr.inspect("整理方法缺步骤", widths)
    p.get_by_label("操作步骤").fill("用相同录音对照\n标出错误的截止时间")
    p.get_by_label("关联项目").select_option(label="语音笔记")
    pr.inspect("整理为方法", widths)
    pr.activate(button(p, "保存方法"))
    pr.contains(".work-note", "已保存到方法库和收藏")
    p.locator(".journal-title").wait_for()
    pr.visit("/methods")
    enter_search(pr, "我的语音上线核对")
    pr.contains(".method-body", "标出错误的截止时间")
    pr.inspect("本人整理的方法", widths)
    pr.activate(button(p, "清除筛选"))
    expect(p.locator(".journal-options button")).to_have_count(9)
    pr.inspect("方法库", widths)
    enter_search(pr, "怎么评估一个 AI 功能是否值得上线")
    pr.contains(".method-body", "严重错误")
    pr.inspect("按任务找方法", widths)
    # Replace the clipboard only in this isolated tab. Never change the Mac clipboard.
    p.evaluate("""() => {
       Object.defineProperty(navigator, "clipboard", {configurable:true,
         value: {writeText:async text => { window.hasCopy = text===document.querySelector("textarea").value; }}});
    }""")
    pr.activate(button(p, "复制模板"))
    check(p.evaluate("window.hasCopy"), "模板和复制内容不同")
    expect(button(p, "已复制")).to_be_visible()
    p.evaluate(
        "()=>{navigator.clipboard.writeText=async()=>{throw new Error('no clipboard')}}"
    )
    pr.activate(button(p, "已复制"))
    pr.contains(".method-body", "已选中模板")
    check(
        p.locator(".method-body textarea").evaluate(
            "t=>t.selectionEnd-t.selectionStart===t.value.length"
        ),
        "复制受限时未选中文本",
    )
    pr.inspect("模板手动复制", widths)
    pr.activate(button(p, "收藏"))
    pr.activate(button(p, "确认收藏"))
    pr.contains(".work-note", "已加入收藏")
    p.locator(".method-body").wait_for()
    enter_search(pr, "拼插积木结构设计")
    pr.contains(".empty-box", "暂无")
    pr.inspect("方法库无匹配", widths)
    pr.activate(p.get_by_role("link", name="我的收藏"))
    expect(p.locator(".journal-options button")).to_have_count(3)
    pr.inspect("我的收藏", widths)
    p.get_by_label("按项目筛选").select_option(label="语音笔记")
    expect(p.locator(".journal-options button")).to_have_count(2)
    enter_search(pr, "我的语音上线核对")
    expect(p.locator(".journal-options button")).to_have_count(1)
    pr.contains(".saved-info", "整理依据")
    pr.inspect("按项目回查方法", widths)
    pr.activate(button(p, "编辑方法"))
    p.get_by_label("一个例子").fill("当期限没有确定，保留原样。")
    pr.inspect("编辑方法", widths)
    pr.activate(button(p, "保存方法"))
    pr.contains(".saved-info", "当期限没有确定")
    pr.activate(button(p, "修改关联"))
    p.get_by_label("关联项目").select_option(label="知页")
    pr.inspect("修改收藏关联", widths)
    pr.activate(button(p, "保存关联"))
    pr.contains(".empty-box", "没找到匹配的收藏")
    pr.inspect("没有匹配的收藏", widths)
    pr.activate(button(p, "清除筛选"))
    pr.activate(p.locator(".journal-options button").filter(has_text="转写延迟"))
    pr.contains(".saved-info", "220 毫秒")
    pr.inspect("回查收藏的评测", widths)
    pr.activate(button(p, "移出收藏"))
    pr.dialog.wait_for()
    pr.inspect("确认移出收藏", widths)
    pr.activate(button(p, "确认移出"))
    expect(p.locator(".journal-options button")).to_have_count(2)
    p.reload()
    expect(p.locator(".journal-options button")).to_have_count(2)
    pr.verify()
    print("版本缺口、日报出处、方法与模板、收藏和项目关联通过。", flush=True)


def preference_tour(pr, widths):
    p = pr.page
    pr.visit("/preferences")
    pr.contains(".choices-summary", "默认提前 7 天")
    pr.inspect("默认偏好", widths)
    p.get_by_label("优先阅读").fill("弦音，语音")
    p.get_by_label("减少推荐").fill("语音")
    expect(button(p, "核对并保存")).to_be_disabled()
    pr.contains(".error-line", "同一主题")
    pr.inspect("偏好重复提示", widths)
    p.get_by_label("减少推荐").fill("图像")
    p.get_by_label("提前几天").fill("0")
    pr.activate(button(p, "核对并保存"))
    expect(pr.dialog).to_contain_text("仅到期当天")
    pr.inspect("偏好核对", widths)
    button(p, "确认保存").evaluate("b=>{b.click();b.click()}")
    pr.contains(".work-note", "已保存并启用")
    check(pr.log.count(("PUT", "preferences")) == 1, "偏好重复提交")
    p.reload()
    pr.contains(".work-panel .choices-summary", "弦音")
    pr.inspect("偏好启用", widths)
    pr.visit("/news")
    pr.contains(".journal-index", "按偏好排序")
    pr.contains(".journal-title", "弦音")
    enter_search(pr, "星图")
    pr.contains(".journal-title", "星图")
    expect(p.locator(".journal-index")).not_to_contain_text("按偏好排序")
    pr.visit("/briefs?live=1")
    pr.contains(".edition-actions", "12 月 27 日")
    check(
        p.locator(".edition-actions .press-near").count() == 1, "实时临期范围没有应用"
    )
    pr.activate(p.locator(".edition-tabs a").filter(has_text="晚报"))
    pr.contains(".edition-title", "拾知晚报")
    check(
        p.locator(".edition-actions .press-near").count() == 2,
        "已出刊内容受偏好修改影响",
    )
    pr.visit("/preferences")
    for title, confirm, check_word in [
        ("暂停使用", "确认暂停", "已暂停"),
        ("恢复使用", "确认恢复", "正在使用"),
        ("清空偏好", "确认清空", "使用默认值"),
    ]:
        pr.activate(button(p, title))
        pr.dialog.wait_for()
        pr.inspect(title + "确认", widths)
        pr.activate(button(p, confirm))
        expect(p.locator(".work-panel h2 .work-badge")).to_contain_text(check_word)
        pr.inspect("偏好" + check_word, widths)
        if title == "暂停使用":
            pr.visit("/news")
            pr.contains(".journal-index", "已收录主题")
            pr.contains(".journal-title", "星图-1.0")
            pr.visit("/preferences")
    expect(p.get_by_label("优先阅读")).to_have_value("")
    pr.verify()
    print("保存、暂停、恢复、清空、明确检索与出刊记录隔离通过。", flush=True)


def edit_tour(pr, widths):
    p = pr.page
    pr.visit("/news")
    enter_search(pr, "220 毫秒")
    card = p.locator(".journal-evidence").filter(has_text="220 毫秒")
    pr.activate(button(card, "核对证据"))
    p.get_by_label("结果（必填）").fill("首字延迟中位数 220 毫秒，仅限本次样本")
    pr.activate(button(pr.dialog, "确认核对"))
    pr.contains(".topic-panel", "本人已核对")
    pr.contains(".topic-panel", "仅限本次样本")
    pr.inspect("核对后的评测", widths)
    feedback = p.locator(".journal-evidence").filter(has_text="地铁体验")
    pr.activate(button(feedback, "移除"))
    expect(pr.dialog).to_contain_text("无法恢复")
    pr.inspect("确认移除资讯", widths)
    pr.activate(button(pr.dialog, "确认移除"))
    pr.contains(".work-note", "已移除")
    expect(p.locator(".journal-evidence")).to_have_count(3)
    pr.visit("/briefs")
    pr.activate(p.locator(".edition-tabs a").filter(has_text="午报"))
    pr.contains(".edition-body", "旧摘录已隐藏")
    pr.contains(".edition-body", "来源已撤回")
    expect(p.locator(".edition-body")).not_to_contain_text("220 毫秒")
    expect(p.locator(".edition-body")).not_to_contain_text("地铁体验")
    pr.inspect("简报更正和撤回", widths)
    pr.verify()
    print("显式核对与移除、旧期隐藏改动内容通过。", flush=True)


def check_reader_build():
    folder = FRONTEND / ".next/reader"
    files = {f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file()}
    check(
        files == {"index.html", "assets/reader.js", "assets/reader.css"}, "阅读产物有误"
    )
    content = (folder / "assets/reader.js").read_text()
    forbidden = (
        "本机邀请码",
        "生成配对二维码",
        "确认配对",
        "授权来源",
        "BACKEND_URL",
        "MODEL_API_KEY",
        "/api/v1/desk",
        "/api/v1/journal",
        "/api/v1/session",
    )
    check(not any(s in content for s in forbidden), "阅读产物包含管理功能")
    check("扫码连接你的电脑" in content, "缺少只读入口")


def empty_tour(browser, root, options, widths):
    config = Config(Paths(root / "empty-data", root / ".empty-env"))
    app = create_app(config.paths, legacy_ui=False, clock=lambda: AT)
    with api_server(app) as api, web_server(api, demo=False) as (url, _):
        desk = JournalProbe(
            browser,
            url,
            capture=options.evidence,
            audit=options.audit,
            touch=options.touch,
        )
        p = desk.login(config)
        before = snapshot(app), source_state(app)
        for page, selector, title, key in [
            ("devices", ".pairing", "手机阅读入口未开启", "本机手机入口关闭"),
            ("briefs", ".edition-flag", "还没有出刊", "本机等待出刊"),
            ("briefs/history", ".edition-empty", "还没有简报", "本机空书架"),
            ("news", ".empty-box", "还没有日报", "本机无日报"),
            ("bookmarks", ".empty-box", "还没有收藏", "本机无收藏"),
        ]:
            desk.visit("/" + page)
            desk.contains(selector, title)
            expect(button(p, "生成配对二维码")).to_have_count(0)
            expect(p.locator(".work-main")).not_to_contain_text("语音笔记")
            desk.inspect(key, widths)
        check(before == (snapshot(app), source_state(app)), "只读空库产生了业务写入")
        check(
            all(method == "GET" for method, name in desk.log if name != "session"),
            "空库发生写入",
        )
        desk.logout()
        desk.verify()
        desk.context.close()
        print(
            f"{options.browser} 无中继、未出刊和无内容等初始状态核对 {desk.visits} 处。",
            flush=True,
        )


def run(options):
    if options.browser == "webkit":
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(
            FRONTEND / "node_modules/.cache/playwright"
        )
    ensure_build()
    check_reader_build()
    widths = [1440, 390] if options.quick else list(VIEWPORTS)
    with (
        tempfile.TemporaryDirectory(prefix="shizhi-journal-check-") as folder,
        browser_for(options.browser) as browser,
    ):
        config = prepare(Path(folder).resolve())
        app = application(config)
        with api_server(app) as api, web_server(api, demo=True) as (url, _):
            desk = JournalProbe(
                browser,
                url,
                capture=options.evidence,
                audit=options.audit,
                touch=options.touch,
            )
            mobile = Mobile(
                browser,
                app.state.endpoint.origin,
                capture=options.evidence,
                audit=options.audit,
                touch=options.touch,
            )
            mobile.scan_qr = options.scan_qr
            desk.login(config)
            if not options.desk_only:
                read_tour(desk, widths)
                phone_tour(desk, mobile, widths, app)
                cancel_tour(desk, mobile, widths)
            if not options.reader_only:
                item_tour(desk, widths)
                preference_tour(desk, widths)
                edit_tour(desk, widths)
            desk.verify()
            mobile.verify()
            print(
                f"{options.browser} {widths} 共核对 {desk.visits + mobile.visits} 处页面与弹窗。",
                flush=True,
            )
            mobile.context.close()
            desk.context.close()
        if not options.reader_only:
            empty_tour(browser, Path(folder).resolve(), options, widths)
