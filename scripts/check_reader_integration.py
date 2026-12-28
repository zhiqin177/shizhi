"""Test the production reader with two restarts, isolated SQLite and loopback HTTP only."""

import argparse
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path[:0] = [str(ROOT / "scripts"), str(BACKEND), str(BACKEND / "tests")]

from app.core.config import OWNER, Config, Paths
from app.main import create_app
from app.repositories.owned import writing
from app.services.library import put_report
from conftest import FakeAccounts
from desk_host import api_server, web_server

SENTENCE = "白桦样方约定每周三复测。"
BODY = (
    "# 溪谷样方复测手册\n山脊样方仍待记录。🌳\n"
    + SENTENCE
    + "\n分界标记。\n"
    + SENTENCE
)
THOUGHT = "核实样方编号与天气。"
QUESTION = "白桦样方每周几复测？"


def no_models(*a, **kw):
    raise AssertionError("This test must be offline")


def seed(app):
    with writing(app.state.db) as db:
        for number in range(35):
            when = 1798272000000 - number * 3_600_000
            title = "山坡记录" + str(number + 1)
            raw = (
                BODY
                if number == 0
                else f"# {title}\n第 {number + 1} 号样方的坡度与光照需要复核。"
            )
            ok, row = put_report(
                db, OWNER, f"{title}.md", raw, len(raw.encode()), stamp=when
            )
            assert ok == "added"
            row.updated_at = row.created_at = when


def button(panel, label):
    return panel.get_by_role("button", name=label, exact=True)


def audit(page, tag, shots, check_axe):
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), tag
    if check_axe:
        script = (ROOT / "frontend/node_modules/axe-core/axe.min.js").read_text()
        if not page.evaluate("typeof axe==='object'"):
            page.evaluate(script)
        problems = page.evaluate("""async ()=> (await axe.run(document.querySelector('.rd'),
          {runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}})).violations
          .map(v=>[v.id,v.nodes.map(n=>n.target)])""")
        assert not problems, (tag, problems)
    if shots:
        page.screenshot(path=shots / (tag + ".png"))


def run_page(browser, cfg, base, restart, width, shots, check_axe):
    ctx = browser.new_context(
        locale="zh-CN",
        viewport={"width": width, "height": 850},
        reduced_motion="reduce",
    )
    net = []
    errors = []
    failures = []

    def guard(route):
        u = urlsplit(route.request.url)
        if u.scheme == "http" and u.netloc == urlsplit(base).netloc:
            route.continue_()
        else:
            net.append("outside")
            route.abort()

    ctx.route("**/*", guard)
    p = ctx.new_page()
    p.set_default_timeout(6000)
    p.on("pageerror", lambda _: errors.append("page"))
    p.on(
        "response",
        lambda r: (
            failures.append((r.status, urlsplit(r.url).path.split("/")[-1][:18]))
            if r.status >= 400 and r.status != 401
            else None
        ),
    )

    def click(text):
        button(p, text).first.click()

    def inspect(label):
        audit(p, f"{label}-{width}", shots, check_axe)

    try:
        p.goto(base + "/login")
        p.get_by_text("本机服务已连接").wait_for()
        p.locator("#invitation").fill(cfg.read().invite)
        click("进入拾知")
        p.locator("#today").wait_for()
        if width >= 1200:
            p.locator('a[href="/read"]:visible').first.click()
        else:
            p.goto(base + "/read")
        p.locator(".rd-entry").first.wait_for()
        assert cfg.read().invite not in p.content()
        assert "溪谷样方" in p.locator(".rd-card h3").first.inner_text()
        expect(p.locator(".rd-entry .rd-meta").first).to_contain_text("手动导入")
        inspect("list")
        if restart:
            click("我的摘记")
            p.get_by_text(THOUGHT, exact=True).first.wait_for()
            click("伴读会话")
            p.get_by_text(QUESTION, exact=True).first.wait_for()
            click("阅读历史")
            p.locator(".rd-card h3").first.wait_for()
            p.locator(".rd-card h3").first.click()
            click("回到上次原句")
            expect(p.locator(".rd-text mark")).to_have_text(SENTENCE)
            assert p.locator(".rd-text mark").evaluate(
                "m=>m.previousSibling.data.includes('分界标记')"
            )
            expect(p.locator(".rd-text")).to_have_css("font-size", "21px")
            inspect("resumed")
            click("← 返回列表")
            click("设置")
            click("技能库")
            p.get_by_role("heading", name="复核观测限制").wait_for()
            print(
                "restart: note, two turns, visit, exact duplicate, typography, skill",
                flush=True,
            )
        else:
            click("按日查阅")
            p.locator(".rd-calendar button").nth(1).click()
            p.locator(".rd-entry").first.wait_for()
            click("清除筛选")
            p.get_by_label("检索阅读资料").fill("光照")
            click("搜索")
            p.locator(".rd-entry").first.wait_for()
            assert "溪谷样方" not in p.locator(".rd-entry h3").first.inner_text()
            click("清除筛选")
            p.locator(".rd-entry h3").filter(has_text="溪谷样方").first.wait_for()
            p.locator(".rd-entry").last.scroll_into_view_if_needed()
            p.locator(".rd-entry").nth(16).wait_for()
            first = p.locator(".rd-entry h3").nth(13)
            first.scroll_into_view_if_needed()
            at = p.evaluate("window.scrollY")
            first.click()
            p.locator(".rd-text").wait_for()
            click("下一篇")
            p.locator(".rd-text").wait_for()
            click("← 返回列表")
            p.locator(".rd-entry").nth(16).wait_for()
            p.wait_for_function("n=>Math.abs(window.scrollY-n)<3", arg=at)
            p.locator(".rd-entry h3").first.click()
            body = p.locator(".rd-text")
            body.wait_for()
            assert body.text_content() == BODY
            button(p, "记住进度").wait_for()
            body.evaluate(
                """(node,text)=>{
              const t=node.firstChild, at=t.data.lastIndexOf(text);
              const r=document.createRange();r.setStart(t,at);r.setEnd(t,at+text.length);
              const s=getSelection();s.removeAllRanges();s.addRange(r);
              node.dispatchEvent(new MouseEvent("mouseup",{bubbles:true}));
            }""",
                SENTENCE,
            )
            expect(body.locator("mark")).to_have_text(SENTENCE)
            click("记住这句")
            p.get_by_text("已记住这句原文。").wait_for()
            p.get_by_label("摘记内容").fill(THOUGHT)
            click("保存摘记")
            p.get_by_text("已保存到「我的摘记」。").wait_for()
            p.get_by_label("围绕选文提问").fill(QUESTION)
            p.get_by_label("使用语音转写文字").check()
            expect(button(p, "确认选文并提问")).to_be_disabled()
            p.get_by_label("已核对转写", exact=False).check()
            click("确认选文并提问")
            p.get_by_label("接着问").fill("这句话的原文是什么？")
            p.get_by_label("已核对转写", exact=False).check()
            click("确认追问")
            expect(p.locator(".rd-turn")).to_have_count(2)
            follow = p.locator(".rd-turn").last.locator(".rd-quote")
            expect(follow).to_contain_text(SENTENCE)
            follow.click()
            assert body.locator("mark").evaluate(
                "m=>m.previousSibling.data.includes('分界标记')"
            )
            inspect("reading")
            click("记住进度")
            p.get_by_text("已记住进度", exact=False).first.wait_for()
            click("← 返回列表")
            p.get_by_label("查证问题").fill(QUESTION)
            click("查找原句")
            p.locator(".rd-result .rd-quote").first.click()
            p.locator(".rd-text mark").wait_for()
            click("← 返回列表")
            click("设置")
            size = p.get_by_role("slider").first
            size.fill("21")
            click("预览排版")
            click("保存排版")
            expect(p.get_by_role("slider").first).to_have_value("21")
            click("权限总览")
            button(p, "刷新权限").wait_for()
            click("模型偏好")
            expect(p.locator(".rd-config select")).to_have_count(4)
            click("技能库")
            click("新建技能")
            names = ["名称", "用途", "要查的问题", "限制条件", "结果格式"]
            for name, val in zip(
                names,
                [
                    "复核观测限制",
                    "核对样方",
                    "收集条件是什么？",
                    "只查已核准的摘录",
                    "写明条件和出处",
                ],
                strict=True,
            ):
                p.get_by_label(name, exact=True).fill(val)
            click("确认保存")
            p.get_by_role("heading", name="复核观测限制").wait_for()
            inspect("skills")
            print(
                "reader: filter, day, append, next, back, pin, note, transcription, follow-up, cross-reference, settings",
                flush=True,
            )
        assert not errors and not failures and not net, (errors, failures, net)
    except Exception:
        print(
            "browser failures",
            failures,
            errors,
            net,
            "notice",
            p.locator(".rd [role=alert]").count(),
            flush=True,
        )
        if (
            shots
            and p.locator(".rd").count()
            and not p.locator("input[type=password]").count()
        ):
            p.screenshot(path=shots / "failure.png")
        raise
    finally:
        ctx.close()


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--engine", choices=["chromium", "webkit"], default="chromium")
    options.add_argument("--shots", type=Path)
    options.add_argument("--axe", action="store_true")
    args = options.parse_args()
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="shizhi-reader-") as tmp, sync_playwright() as pw:
        root = Path(tmp).resolve()
        os.environ["SHIZHI_INSTANCE_DIR"] = str(root)
        cfg = Config(Paths(root / "library", root / ".env"))
        browser = getattr(pw, args.engine).launch(headless=True)
        try:
            for n, width in enumerate([1360, 390, 320]):
                app = create_app(
                    cfg.paths,
                    legacy_ui=False,
                    accounts=FakeAccounts(),
                    generate=no_models,
                    discoverer=lambda: ({}, False),
                )
                with api_server(app) as api, web_server(api, demo=False) as (url, _):
                    if n == 0:
                        seed(app)
                    run_page(browser, cfg, url, n > 0, width, args.shots, args.axe)
        finally:
            browser.close()
    print(args.engine, "3 runs, no offsite requests", flush=True)


if __name__ == "__main__":
    main()
