"""Isolated browser checks for the desktop rail.

No HTTP listener. A browser context scoped to a reserved loopback port serves
the Vite bundle from disk and forwards only the listed calls to a temporary
ASGI TestClient. No application gateway file, live service or normal profile.
"""

import argparse
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from check_assets import dimensions
from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
FRONT = HERE.parents[1]
BACK = FRONT.parent / "backend"
sys.path.insert(0, str(BACK))
sys.path.insert(0, str(BACK / "tests"))

PREFIX = "/api/v1/desk/"
SESSION = "reading/space/sessions/"
READ = {SESSION + "current", SESSION + "topics"}
WRITE = {SESSION + "input", SESSION + "open", "library/ask", "library/ask/reference"}
LABEL = "语音示例，语音助手，不录音"
SECURITY = {
    "Cache-Control": "no-store",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'",
}


def materials(user):
    from library_support import call, upload
    from test_library_ask import A, B

    samples = []
    for title, body, selected in [
        (
            "西门观察",
            "📖 虚构导览记录\n东门。六人停下看图。五人去商店。\n西门。六人停下看图。四人去剧场。没有晴天样本，无法确认天气影响。",
            "六人停下看图。",
        ),
        ("橙杉社第一天", A, A),
        ("橙杉社第二天", B, B),
    ]:
        row = upload(user, title + ".txt", body)["entry"]
        edition = call(user, "library/" + row["id"] + "/evidence")["body"]["edition_id"]
        start = body.rindex(selected)
        ref = dict(
            id=row["id"],
            version=row["version"],
            edition_id=edition,
            start=start,
            end=start + len(selected),
        )
        card = call(
            user, "reading/pins", "POST", 201, reference=ref, expected_quote=selected, confirm=True
        )
        samples.append(
            dict(
                title=title,
                body=body,
                entryId=row["id"],
                editionId=edition,
                version=row["version"],
                pin=dict(id=card["id"], version=card["version"], label=title, scope="paragraph"),
            )
        )
    upload(user, "观测甲.txt", "记录甲写道昨晚报时钟响了五声。")
    upload(user, "观测乙.txt", "记录乙写道昨晚报时钟响了七声。")
    return samples


def exercise(engine, bundle, store, evidence, *, capture):
    from app.core.config import Paths
    from library_support import call
    from test_library_ask import QUESTION, A, B
    from test_reading_space import question as question_payload
    from test_research_replay import offline

    root = store / engine.name
    root.mkdir()
    os.environ["SHIZHI_INSTANCE_DIR"] = str(root)
    with offline(Paths.local()) as user, socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        origin = "http://127.0.0.1:" + str(reservation.getsockname()[1])
        samples = materials(user)
        expected = dimensions()
        browser = engine.launch(
            executable_path=os.environ.get("COMPANION_WEBKIT") if engine.name == "webkit" else None
        )
        context = browser.new_context(
            viewport={"width": 1360, "height": 880},
            locale="zh-CN",
            service_workers="block",
            has_touch=engine.name == "webkit",
        )
        page = context.new_page()
        page.set_default_timeout(4500)
        calls = []
        rejected = []
        errors = []
        symbols = {}
        statuses = []
        checks = []
        axe = []
        policy_events = []

        def observe(message):
            if message.text.startswith("rail-policy/"):
                policy_events.append(message.text.removeprefix("rail-policy/"))
            if message.text == "rail-forbidden":
                rejected.append("forbidden browser capability")

        page.on("console", observe)
        page.on("pageerror", lambda e: errors.append(e.name))
        # Test-only tripwires. A call fails the run even if a browser would deny permission.
        page.add_init_script("""
          window.attempts=0;
          addEventListener("securitypolicyviolation", e=>console.debug("rail-policy/"+e.effectiveDirective));
          const stop=()=>{window.attempts++; console.debug("rail-forbidden"); throw new Error('forbidden')};
          if(navigator.mediaDevices)Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:stop});
          if(navigator.permissions)Object.defineProperty(navigator.permissions,'query',{value:stop});
          if(window.speechSynthesis)Object.defineProperty(window.speechSynthesis,'speak',{value:stop});
          for(const name of ['SpeechRecognition','webkitSpeechRecognition','MediaRecorder','WebSocket'])
            Object.defineProperty(window,name,{value:stop});
        """)
        page.add_init_script(path=FRONT / "node_modules/axe-core/axe.min.js")

        def serve(route):
            req = route.request
            url = urlsplit(req.url)
            if "http://" + url.netloc != origin or url.scheme != "http":
                rejected.append("other origin")
                route.abort()
                return
            if url.path == "/fixture.json":
                route.fulfill(json=samples, headers=SECURITY)
                return
            if url.path.startswith(PREFIX):
                path = url.path[len(PREFIX) :]
                request_headers = req.headers
                if req.method == "GET" and path in READ:
                    result = user.client.get("/api/v1/" + path + ("?" + url.query if url.query else ""))
                elif (
                    req.method == "POST"
                    and path in WRITE
                    and not url.query
                    and request_headers.get("x-shizhi-action") == "1"
                    and request_headers.get("content-type") == "application/json"
                ):
                    payload = req.post_data_json
                    assert not set(payload).intersection({"audio", "file", "provider", "owner_id"})
                    result = user.client.post("/api/v1/" + path, json=payload)
                else:
                    rejected.append("invalid route")
                    route.abort()
                    return
                calls.append((path, req.post_data_json if req.method == "POST" else None))
                statuses.append([req.method, path, result.status_code])
                route.fulfill(
                    status=result.status_code,
                    content_type="application/json",
                    body=result.content,
                    headers=SECURITY,
                )
                return
            path = (bundle / (url.path[1:] or "index.html")).resolve()
            if not path.is_relative_to(bundle) or not path.is_file() or req.method != "GET":
                rejected.append("unknown asset")
                route.abort()
                return
            route.fulfill(
                path=path,
                content_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
                headers=SECURITY,
            )

        context.route("**/*", serve)

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        def activate(locator):
            if engine.name == "webkit":
                locator.tap()
            else:
                locator.click()

        def click(name):
            activate(button(name))

        def shot(name, full=False):
            target = page if full else page.get_by_role("complementary")
            # WebKit's screenshot driver inserts an inline style to force an
            # animation flush. Re-run without image capture to test strict CSP.
            if capture:
                target.screenshot(
                    path=evidence / (engine.name + "-" + name + ".png"), animations="disabled"
                )
            geometry = page.locator("[data-symbol]:visible").evaluate_all("""async nodes=>Promise.all(nodes.map(async n=>{
              const r=n.getBoundingClientRect();
              const img=new Image();
              const url=getComputedStyle(n).backgroundImage;
              if(!url.startsWith('url("')) throw new Error('Missing icon');
              img.src=url.slice(5,-2);
              await img.decode();
              return [n.dataset.symbol,r.width,r.height,img.naturalWidth,img.naturalHeight]
            }))""")
            for icon, w, h, iw, ih in geometry:
                assert [w, h] == [iw, ih] == expected[icon], (icon, w, h, iw, ih)
                symbols[icon] = [w, h]

        def check_a11y(scene):
            problems = page.evaluate("""async()=> (await window.axe.run(document, {
              runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}
            })).violations.map(v=>[v.id,v.nodes.map(n=>n.target)])""")
            if problems:
                axe.append([scene, problems])

        def no_spill(width, height):
            page.set_viewport_size(dict(width=width, height=height))
            region = page.get_by_role("complementary")
            assert region.evaluate(
                "n=>n.scrollWidth<=n.clientWidth+1 && n.scrollHeight<=n.clientHeight+1"
            )
            position = button(LABEL).bounding_box()
            assert (
                position and 0 <= position["y"] and position["y"] + position["height"] <= height + 1
            ), (width, height, position)

        try:
            page.goto(origin)
            expect(button("切换会话")).to_be_enabled()
            expect(button("向伴读提问")).to_be_disabled()
            assert len(calls) == 1 and calls[-1][0] == SESSION + "current"
            no_spill(1360, 880)
            shot("今日", True)
            check_a11y("今日")
            checks.append("今日可见，未选原文不会提交")
            start = len(calls)
            button(LABEL).press("Enter")
            expect(page.get_by_text("本次为示例演练")).to_be_visible()
            shot("语音示例", True)
            check_a11y("语音示例")
            click("试用语音示例")
            shot("确认问题", True)
            click("换一句示例")
            expect(page.get_by_text("两张图都写着 68%", exact=False)).to_be_visible()
            click("重新说")
            click("点话筒，试一句提问，不录音")
            activate(page.get_by_role("dialog").get_by_role("button", name="向伴读提问", exact=True))
            expect(page.get_by_text("示例原文 · 未调用模型")).to_be_visible()
            click("视界笔记 · 第 1 段")
            shot("示例出处", True)
            click("继续追问")
            page.keyboard.press("Escape")
            expect(page.get_by_role("dialog")).to_have_count(0)
            expect(button(LABEL)).to_be_focused()
            assert len(calls) == start and not call(user, SESSION + "topics")["items"]
            checks.append("语音演练不调用任何接口，不改变会话，Escape 恢复焦点")
            click("查本机资料库")
            page.get_by_label("输入问题").fill("昨晚报时钟响了五声还是七声？")
            click("查证问题")
            expect(page.get_by_text("原文有冲突", exact=True)).to_be_visible()
            expect(page.get_by_role("blockquote")).to_have_count(2)
            shot("冲突原句", True)
            checks.append("冲突原文并列展示，不合成结论")
            page.get_by_label("输入问题").fill(QUESTION)
            click("查证问题")
            expect(page.get_by_text("相关原文", exact=True)).to_be_visible()
            expect(page.get_by_role("blockquote")).to_have_count(2)
            assert calls[-1] == ("library/ask", {"q": QUESTION})
            shot("今日查证", True)
            activate(page.get_by_role("button", name=re.compile("核对原文")).first)
            expect(page.locator("mark")).to_be_visible()
            assert page.locator("mark").inner_text() in (A, B)
            assert calls[-1][0] == "library/ask/reference"
            assert not call(user, SESSION + "topics")["items"]
            checks.append("本机跨资料两条引文，复查版本，未写入会话")
            expect(button("查证问题")).to_be_disabled()
            expect(page.get_by_label("输入问题")).to_have_attribute("readonly", "")
            click("退出查证")
            click("西门观察")
            click("粘贴转写")
            field = page.get_by_label("核对转写文字")
            field.fill("有几人去剧场")
            expect(button("确认转写并提问")).to_be_disabled()
            activate(page.get_by_role("checkbox"))
            field.fill("有几人去剧场？")
            expect(page.get_by_role("checkbox")).not_to_be_checked()
            field.press("Enter")
            assert not any(p == SESSION + "input" for p, _ in calls)
            click("橙杉社第一天")
            expect(page.get_by_text("草稿仍关联开始输入时的选段。")).to_be_visible()
            activate(page.get_by_role("checkbox"))
            shot("确认转写", True)
            check_a11y("确认转写")
            click("确认转写并提问")
            expect(page.locator("blockquote")).to_have_text("四人去剧场。")
            path, post = calls[-1]
            assert (
                path == SESSION + "input"
                and post["mode"] == "transcript"
                and post["transcript_confirmed"] is True
            )
            assert post["pin_id"] == samples[0]["pin"]["id"] and post["scope"] == "paragraph"
            assert post["confirm"] is True and post["version"] == 1
            checks.append("改字撤销核准，转写确认才提交，跨篇保留原定位")
            activate(page.get_by_role("button", name=re.compile("查证原句")).first)
            expect(page.locator("mark")).to_have_text("四人去剧场。")
            assert "西门" in page.locator("mark").evaluate("n=>n.previousSibling.textContent")
            shot("回查原句", True)
            check_a11y("带引文")
            checks.append("原文复查同句第二处，含非 BMP 字符")
            page.get_by_label("输入问题").fill("有什么局限？")
            click("向伴读提问")
            expect(page.locator("blockquote")).to_have_count(2)
            assert "没有晴天样本" in page.locator("blockquote").last.inner_text()
            _, post = calls[-1]
            assert "dialogue_id" in post and "pin_id" not in post and post["scope"] == "follow_up"
            assert post["mode"] == "text" and post["transcript_confirmed"] is False
            checks.append("沿用已确认对话追问，完整保留限制条件")
            click("橙杉社第二天")
            click("改问当前选段")
            page.get_by_label("输入问题").fill("解释这句")
            click("向伴读提问")
            expect(page.locator("blockquote")).to_have_text(B)
            click("切换会话")
            expect(page.get_by_role("dialog")).to_be_visible()
            shot("历史会话", True)
            check_a11y("历史")
            activate(page.get_by_role("dialog").get_by_role("button", name=re.compile("有几人去剧场")))
            expect(page.locator("blockquote")).to_have_count(2)
            assert calls[-1][0] == SESSION + "open"
            page.reload()
            expect(page.locator("blockquote")).to_have_count(2)
            checks.append("新会话、历史切换、回到今日并重新加载后恢复")
            expect(page.get_by_role("heading", name="语音助手", exact=True)).to_be_visible()
            shot("今日恢复", True)
            for w, h in [(1024, 640), (690, 570), (390, 844), (320, 520), (280, 500)]:
                no_spill(w, h)
            no_spill(320, 520)
            shot("窄栏")
            click(LABEL)
            expect(button("试用语音示例")).to_be_in_viewport()
            page.keyboard.press("Escape")
            no_spill(1360, 880)
            checks.append("不同栏宽与窗口高度下语音入口可见")
            # A second test client path writes a newer revision of the same synthetic session.
            current = call(user, SESSION + "current")
            for n in range(3, 22):
                payload = question_payload(
                    current["dialogue"],
                    current["version"],
                    scope="follow_up",
                    question=f"第{n}轮有什么局限？",
                )
                current = call(user, SESSION + "input", "POST", **payload)
            assert current["dialogue"]["turn_count"] == 21
            page.get_by_label("输入问题").fill("过期问题不应落入新会话")
            click("向伴读提问")
            expect(page.get_by_role("alert")).to_contain_text("重新读取")
            assert statuses[-1] == ["POST", SESSION + "input", 409]
            click("重新读取")
            expect(page.get_by_role("alert")).to_contain_text("版本已变化")
            expect(button("向伴读提问")).to_be_disabled()
            click("清空草稿")
            assert call(user, SESSION + "current")["dialogue"]["turn_count"] == 21
            checks.append("另一窗口已写入时返回 409，重读冻结旧问题且没有重发")
            click("查看更早的对话")
            expect(page.locator("blockquote")).to_have_text("四人去剧场。")
            shot("更早记录", True)
            activate(page.get_by_role("button", name=re.compile("查证原句")).first)
            expect(page.locator("mark")).to_have_text("四人去剧场。")
            click("查看较新的对话")
            expect(page.get_by_text("第21轮有什么局限？", exact=True)).to_be_visible()
            expect(page.get_by_text("有几人去剧场？", exact=True)).to_have_count(0)
            checks.append("真实临时库 21 轮翻页，回查第一条，再回到最新一轮")
            # Exercise pagination past the topic limit, including an explicit history switch.
            for n in range(3, 14):
                pin = samples[1]["pin"]
                payload = question_payload(
                    {"pin_id": pin["id"], "pin_version": pin["version"]},
                    current["version"],
                    scope="selection",
                    question=f"第{n}个选段",
                )
                current = call(user, SESSION + "input", "POST", **payload)
            page.reload()
            click("切换会话")
            click("更多会话")
            expect(
                page.get_by_role("dialog").get_by_role("button", name=re.compile("解释这句"))
            ).to_be_visible()
            expect(button("更多会话")).to_have_count(0)
            activate(page.get_by_role("dialog").get_by_role("button", name=re.compile("有几人去剧场")))
            expect(page.get_by_text("第21轮有什么局限？", exact=True)).to_be_visible()
            checks.append("13 个会话分页并重开 21 轮长会话")
            user.client.cookies.clear()
            click("切换会话")
            expect(page.get_by_role("alert")).to_contain_text("失效")
            expect(page.locator("blockquote")).to_have_count(0)
            expect(page.get_by_text("有什么局限？")).to_have_count(0)
            shot("会话失效")
            checks.append("临时登录失效，旧问题、回答和引用清除")
            assert symbols == expected
            checks.append("24 个图标准确解码，显示宽高与原始 SVG 一致")
            assert page.evaluate("window.attempts") == 0
            assert page.evaluate("localStorage.length + sessionStorage.length") == 0
            assert not errors and not rejected, (errors, rejected)
            checks.append("无外网、权限申请、录音识别、WebSocket 和浏览器存储")
        except Exception:
            if capture:
                page.screenshot(path=evidence / (engine.name + "-failure.png"))
            print("Last paths", statuses[-5:], "errors", errors, "blocked", rejected, "passed", checks)
            raise
        finally:
            context.close()
            browser.close()
        result = dict(
            engine=engine.name,
            input="touch+keyboard" if engine.name == "webkit" else "mouse+keyboard",
            version=browser.version,
            checks=checks,
            api=statuses,
            screenshots=capture,
            policy_events=policy_events,
            unexpected=rejected,
            errors=errors,
            icons=symbols,
            axe=axe,
            model_calls=0,
        )
        (evidence / (engine.name + (".json" if capture else "-no-capture.json"))).write_text(
            json.dumps(result, ensure_ascii=False, indent=2)
        )
        print(
            engine.name,
            browser.version,
            len(checks),
            "flows",
            len(statuses),
            "API calls",
            len(symbols),
            "icons",
            "axe",
            axe,
        )
        assert not axe
        if not capture:
            assert not policy_events, policy_events
        elif policy_events:
            print("CSP events during capture:", len(policy_events), sorted(set(policy_events)))
            assert engine.name == "webkit" and set(policy_events) == {"style-src-elem"}
            print("Run --no-screenshots to check the same flows without screenshot-driver styles.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--engine", choices=["chromium", "webkit", "both"], default="both")
    parser.add_argument(
        "--no-screenshots",
        action="store_true",
        help="Run the same checks without browser screenshot instrumentation.",
    )
    args = parser.parse_args()
    dest = args.output_dir.resolve()
    dest.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as path, sync_playwright() as pw:
        store = Path(path).resolve()
        bundle = store / "site"
        subprocess.run(["node", str(HERE / "build.mjs"), str(bundle)], check=True, cwd=FRONT)
        assert len(list((bundle / "assets").glob("*.svg"))) == 24
        for engine in [pw.chromium, pw.webkit]:
            if args.engine in (engine.name, "both"):
                exercise(engine, bundle, store, dest, capture=not args.no_screenshots)


if __name__ == "__main__":
    main()
