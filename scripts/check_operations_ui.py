"""Exercise stage 3-2 on disposable loopback services. No personal data or provider is used.

The browser guard and the injected test accounts forbid accidental network calls.
Do not log a secret, a request body, a full URL or an exception from the browser.
"""

import json
import os
import re
import secrets
import sys
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import Config, Paths
from app.main import create_app
from app.models.library import Source
from app.schemas.contracts import Account, Accounts, Usage
from app.tools.providers import ProviderError, Reply
from check_today_ui import VIEWPORTS, Probe, browser_for, check
from demo_today import AT, application, prepare
from desk_host import FRONTEND, api_server, ensure_build, web_server
from playwright.sync_api import expect
from sqlalchemy import select

EVIDENCE = FRONTEND.parent / "docs/evidence/阶段3-2"


class DeskProbe(Probe):
    evidence: Path | None = None

    @staticmethod
    def group(url):
        path = urlsplit(url).path
        if path.startswith("/api/v1/desk/"):
            path = re.sub(r"[a-f0-9]{32}", "{id}", path[13:])
            return path.split("?")[0]
        return Probe.group(url)

    def guard(self, route):
        req = route.request
        if not req.url.startswith(self.root + "/"):
            self.errors.append("离开隔离地址")
            route.abort()
            return
        if req.url.startswith(self.root + "/api/v1/"):
            self.log.append((req.method, self.group(req.url)))
            if req.method != "GET" and req.headers.get("x-shizhi-action") != "1":
                self.errors.append("未标记写入")
                route.abort()
                return
        route.continue_()

    def shot(self, name):
        p = self.page
        self.visits += 1
        width = p.viewport_size["width"]
        p.evaluate(
            "()=>document.fonts.ready.then(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true)))))"
        )
        issues = p.evaluate("""() => {
          const issues = [];
          const dialog=document.querySelector('dialog[open]'), active=dialog||document;
          if(document.documentElement.scrollWidth>innerWidth+1)issues.push("page-width");
          for (const box of document.querySelectorAll('.modal-body,.sidebar,.work-main'))
            if(box.scrollWidth>box.clientWidth+1)issues.push(box.className+"-width");
          if(dialog&&!dialog.contains(document.activeElement))issues.push("dialog-focus");
          for (const el of active.querySelectorAll('button,input,textarea,select,a,summary')){
            if(el.matches('.skip'))continue;
            const t=el.closest('label.work-check')||el;
            const r=t.getBoundingClientRect();
            if(!r.width&&!r.height)continue;
            const name=t.tagName+"."+t.className;
            if(r.left< -1 || r.right>innerWidth+1)issues.push("overflow "+name);
            if(r.height<43.9 || r.width<43.9)issues.push("target "+name+" "+Math.round(r.width)+"x"+Math.round(r.height));
          }
          if([...document.querySelectorAll("input[type=password]")].some(el=>el.value))issues.push("credential");
          if(localStorage.length+sessionStorage.length)issues.push("storage");
          return issues;
        }""")
        check(not issues, f"{name} {width} 布局异常 {issues[:5]}")
        if self.audit:
            if not p.evaluate("Boolean(window.axe)"):
                p.evaluate(self.axe)
            violations = p.evaluate("""async()=>(await window.axe.run()).violations.map(
              v=>[v.id,v.nodes.slice(0,3).map(n=>n.target)])""")
            check(not violations, f"{name} {width} 无障碍异常 {violations}")
        if self.capture:
            folder = self.evidence or EVIDENCE
            folder.mkdir(parents=True, exist_ok=True)
            p.mouse.move(1, 1)
            p.screenshot(
                path=folder / f"{name}-{width}px.png",
                full_page=not self.dialog.count(),
                caret="initial",
            )

    def inspect(self, name, widths):
        p = self.page
        for width in widths:
            self.resize(width)
            if self.dialog.count():
                p.locator(".modal-body").evaluate("el=>el.scrollTop=0")
            else:
                p.evaluate("window.scrollTo(0,0)")
            self.shot(name)
        self.resize(1440)

    def visit(self, path):
        self.page.goto(self.root + path, wait_until="load")
        self.page.locator("main h1").first.wait_for()

    def login(self, config):
        self.start()
        self.enter(config)
        return self.page


def button(p, title):
    return p.get_by_role("button", name=title, exact=True)


def source_state(app):
    with app.state.db() as db:
        return {
            s.id: (s.kind, s.enabled, s.automatic, s.version)
            for s in db.scalars(select(Source))
        }


def navigation_tour(pr, widths):
    p = pr.page
    pr.inspect("今日入口", widths)
    for width in [1440, 390]:
        pr.resize(width)
        for path, heading in [
            ("projects", "项目跟进"),
            ("library", "知识库"),
            ("sources", "资料来源"),
            ("models", "模型与授权"),
            ("today", "下午好"),
        ]:
            menu = p.locator(".sidebar")
            if width == 390:
                button(p, "打开导航").click()
                menu = pr.dialog
                if path == "projects":
                    pr.shot("今日导航")
            link = menu.locator(f'nav a[href="/{path}"]')
            link.focus()
            link.press("Enter")
            expect(p.locator("main h1")).to_contain_text(heading)
            expect(p).to_have_url(pr.root + "/" + path)
            expect(pr.dialog).to_have_count(0)
        expect(p.locator(".actions .project-row")).to_have_count(3)
    pr.resize(1440)
    pr.verify()
    print("桌面侧栏和窄屏抽屉可用键盘逐页进入四项操作，再返回今日。", flush=True)


def check_project_decisions(log, count):
    # Timeline reads also use POST. Only admitted, single-scope decisions
    # count as writes. No interaction may fall back to whole-proposal review.
    check(
        log.count(("POST", "reading/projects/{id}/decision")) == count,
        "项目确认次数异常",
    )
    check(("POST", "changes/{id}/review") not in log, "新版页面回退到整条采纳")


def projects_tour(pr, widths):
    p = pr.page
    p.locator(".actions .project-row").nth(1).click()
    pr.dialog.get_by_role("link", name="核对进度与历史").click()
    expect(p.locator(".comparison")).to_contain_text("12 月 25 日")
    expect(p.locator(".proposed")).to_contain_text("12 月 27 日")
    pr.inspect("日期核对", widths)
    editor = button(p, "编辑期限建议")
    editor.focus()
    editor.press("Enter")
    expect(pr.dialog.locator("input[type=date]")).to_have_value("2026-12-27")
    pr.inspect("编辑后采纳", widths)
    pr.close(editor)
    record = p.url
    p.get_by_role("link", name="稍后处理").click()
    expect(p.locator(".project-link")).to_have_count(3)
    expect(p.locator(".project-link").nth(1)).to_contain_text("12 月 25 日")
    pr.inspect("项目跟进", widths)
    button(p, "新建项目").click()
    pr.inspect("新建项目", widths)
    pr.close()
    p.get_by_role("button", name=re.compile("候选")).click()
    expect(p.locator(".project-link")).to_have_count(1)
    pr.inspect("候选项目", widths)
    p.locator(".project-link").click()
    button(p, "选择跟进").click()
    pr.inspect("选择跟进", widths)
    button(pr.dialog, "确认跟进").click()
    expect(p.locator(".work-note")).to_contain_text("已加入今日")
    p.goto(record)
    expect(p.locator(".comparison")).to_contain_text("12 月 25 日")
    # Opening the comparison and keeping the original date must not commit.
    start = len(pr.log)
    button(p, "采纳期限").click()
    button(pr.dialog, "保留原值").click()
    check_project_decisions(pr.log[start:], 0)
    button(p, "采纳期限").click()
    button(pr.dialog, "确认采纳期限").evaluate("b=>{b.click();b.click()}")
    expect(p.locator(".work-note")).to_contain_text("已采纳")
    expect(p.locator(".progress-summary")).to_contain_text("12 月 27 日")
    p.reload()
    expect(p.locator(".progress-summary")).to_contain_text("12 月 27 日")
    expect(p.locator(".comparison")).to_have_count(0)
    p.locator("summary").first.click()
    expect(p.locator("details[open]")).to_contain_text("12 月 25 日")
    expect(p.locator("details[open]")).to_contain_text("12 月 27 日")
    pr.inspect("改期与历史", widths)
    check_project_decisions(pr.log[start:], 1)
    pr.visit("/today")
    expect(p.locator(".actions")).to_contain_text("12 月 27 日")
    pr.visit("/projects")
    button(p, "新建项目").click()
    pr.dialog.get_by_label("项目名称").fill("复核用候选")
    button(pr.dialog, "保存为候选").click()
    expect(p.locator("h1")).to_contain_text("复核用候选")
    button(p, "选择跟进").click()
    button(pr.dialog, "确认跟进").click()
    expect(p.locator(".work-heading")).to_contain_text("跟进中")
    expect(p.locator(".work-panel").first).to_contain_text("待本人确认")
    button(p, "记录进度").click()
    pr.dialog.get_by_label("下一步", exact=False).fill("核对报告的资料来源")
    pr.inspect("编辑项目", widths)
    button(pr.dialog, "确认保存进度").click()
    expect(p.locator(".progress-summary")).to_contain_text("核对报告的资料来源")
    button(p, "编辑简介").click()
    pr.dialog.get_by_label("项目简介", exact=False).fill("对照试读报告中的引用。")
    pr.inspect("编辑简介", widths)
    button(pr.dialog, "保存简介").click()
    expect(p.locator(".work-heading")).to_contain_text("对照试读报告中的引用。")
    button(p, "修改项目名称").click()
    pr.dialog.get_by_role("textbox", name=re.compile("项目名称")).fill("复核报告")
    button(pr.dialog, "保存名称").click()
    expect(p.locator("h1")).to_have_text("复核报告")
    expect(p.locator(".progress-summary")).to_contain_text("核对报告的资料来源")
    # A resumed subscription must keep a recorded completion. Reopening
    # requires its own status decision and never grants a source permission.
    for name, confirm, state in (
        ("停止跟进", "确认停止跟进", "已暂停"),
        ("恢复跟进", "确认跟进", "跟进中"),
        ("暂时完成", "确认记录", "跟进中"),
        ("完成", "确认记录", "已完成"),
        ("停止跟进", "确认停止跟进", "已暂停"),
        ("恢复跟进", "确认跟进", "已完成"),
        ("在做", "确认记录", "跟进中"),
    ):
        button(p, name).click()
        if name != "恢复跟进":
            pr.inspect(name, widths)
        button(pr.dialog, confirm).click()
        expect(pr.dialog).to_have_count(0)
        expect(p.locator(".work-heading")).to_contain_text(state)
        if state == "已完成":
            expect(button(p, "完成")).to_have_attribute("aria-pressed", "true")
        if name == "暂时完成":
            expect(button(p, name)).to_have_attribute("aria-pressed", "true")
        expect(p.locator(".progress-summary")).to_contain_text("核对报告的资料来源")
    pr.verify()
    print(
        "项目通过，含候选、两种宽度以上的弹窗、改期、双击、历史、暂停与完成。",
        flush=True,
    )


def source_tour(pr, widths, app):
    p = pr.page
    pr.visit("/sources")
    daily = p.locator(".source-card.daily")
    switch = daily.get_by_role("switch")
    expect(switch).to_have_attribute("aria-checked", "true")
    pr.inspect("资料来源", widths)
    original = source_state(app)
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "false")
    p.reload()
    expect(switch).to_have_attribute("aria-checked", "false")
    expect(daily).to_contain_text("已暂停")
    pr.inspect("关闭日报", widths)
    updated = source_state(app)
    for uid, value in original.items():
        if value[0] == "grok_folder":
            check(
                updated[uid] == ("grok_folder", False, False, value[3] + 1),
                "日报未同步关闭",
            )
        else:
            check(updated[uid] == value, "其他来源授权被意外修改")
    switch.click()
    expect(switch).to_have_attribute("aria-checked", "true")
    p.reload()
    expect(switch).to_have_attribute("aria-checked", "true")
    daily.locator(".source-info").click()
    expect(daily).to_contain_text("同步完成")
    pr.inspect("日报检查与结果", widths)
    reports = p.locator(".source-card").filter(has_text="报告收件箱")
    reports.locator(".source-info").click()
    count = pr.log.count(("POST", "sources/{id}/sync"))
    button(reports, "立即同步").evaluate("b=>{b.click();b.click()}")
    expect(reports).to_contain_text("同步完成", timeout=12000)
    expect(button(reports, "立即同步")).to_be_enabled()
    check(pr.log.count(("POST", "sources/{id}/sync")) == count + 1, "双击重复同步")
    check(("GET", "sync-runs/{id}") in pr.log, "未查询持久化任务")
    pr.inspect("报告同步明细", widths)
    button(reports, "暂停读取").click()
    expect(button(reports, "立即同步")).to_be_disabled()
    button(reports, "恢复读取").click()
    expect(button(reports, "立即同步")).to_be_enabled()
    button(reports, "开启自动同步").click()
    expect(reports).to_contain_text("改为手动同步")
    button(reports, "改为手动同步").click()
    expect(reports).to_contain_text("已切换为手动同步")
    check(("POST", "sources") not in pr.log, "演示新增来源")
    pr.verify()
    print(
        "来源通过，日报开关两次重载及隔离、暂停恢复、手动同步轮询与去重。", flush=True
    )


def library_tour(pr, widths):
    p = pr.page
    pr.visit("/library")
    rows = p.locator(".library-row")
    expect(rows).to_have_count(10)
    pr.inspect("知识库", widths)
    if 390 in widths:
        pr.resize(390)
        p.locator(".toggle-filters").click()
        pr.shot("窄屏筛选")
        pr.resize(1440)
    expect(p.locator(".library-results")).not_to_contain_text(
        "不应出现在资料库中的样例"
    )
    p.keyboard.press("Control+k")
    search = p.get_by_role("textbox", name="搜索知识库")
    expect(search).to_be_focused()
    search.fill("RAG")
    search.press("Enter")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("检索增强生成")
    check("RAG" not in p.url, "检索词进入页面地址")
    pr.inspect("研究回查", widths)
    button(p, "清除筛选").click()
    expect(rows).to_have_count(10)
    p.get_by_label("只看缺少回答的问题").check()
    expect(rows.first).to_contain_text("仅问题")
    rows.first.click()
    expect(p.locator(".missing-copy")).to_contain_text("不能据此得出结论")
    pr.inspect("仅问题", widths)
    pr.visit("/library")
    # The new catalogue has a separate project request. Assert the default
    # results before testing each successive narrowing of this list.
    expect(rows).to_have_count(10)
    expect(p.locator(".result-head")).to_contain_text("10 条")
    p.get_by_label("所属项目").select_option(label="语音笔记")
    expect(rows).to_have_count(2)
    p.get_by_label("资料类型").select_option("competitor")
    expect(rows).to_have_count(1)
    p.get_by_role("combobox", name="来自").select_option("reports")
    expect(rows).to_have_count(1)
    p.get_by_label("主题标签").select_option(label="竞品分析")
    expect(rows).to_have_count(1)
    p.get_by_label("只看收藏").check()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("语音笔记竞品分析")
    pr.inspect("筛选报告", widths)
    rows.first.click()
    expect(p.locator(".entry-copy")).to_contain_text("团队版价格")
    expect(p.locator(".entry-source")).to_contain_text("报告收件箱")
    pr.inspect("报告与出处", widths)
    button(p, "已收藏").click()
    expect(button(p, "收藏")).to_be_visible()
    button(p, "收藏").click()
    expect(button(p, "已收藏")).to_be_visible()
    button(p, "修订资料").click()
    pr.inspect("修订资料", widths)
    pr.dialog.get_by_label("标题").fill("语音笔记竞品分析（已复核）")
    pr.dialog.get_by_label("主题标签").fill("试读，复核，试读")
    button(pr.dialog, "保存修订").click()
    expect(p.locator(".work-heading h1")).to_contain_text("已复核")
    p.reload()
    expect(p.locator(".editions button")).to_have_count(2)
    p.locator(".editions button").filter(has_text="首次收录").click()
    expect(pr.dialog).to_contain_text("团队版价格")
    expect(pr.dialog).not_to_contain_text("已复核")
    pr.inspect("原文版本", widths)
    pr.close()
    button(p, "解除关联").click()
    pr.inspect("解除关联", widths)
    button(pr.dialog, "确认解除").click()
    expect(p.locator(".entry-project")).to_have_count(0)
    button(p, "关联项目").click()
    pr.dialog.get_by_label("选择项目").select_option(label="语音笔记")
    pr.inspect("关联项目", widths)
    button(pr.dialog, "确认关联").click()
    expect(p.locator(".entry-project")).to_contain_text("语音笔记")
    button(p, "归入同组").click()
    expect(pr.dialog.locator(".group-choices button").first).to_be_visible()
    expect(pr.dialog.get_by_label("检索待归组资料")).to_be_focused()
    pr.dialog.get_by_label("检索待归组资料").fill("无障碍字幕项目调研")
    button(pr.dialog, "查找").click()
    pr.dialog.locator(".group-choices button").filter(
        has_text="无障碍字幕项目调研"
    ).first.click()
    pr.inspect("资料归组", widths)
    button(pr.dialog, "确认归组").click()
    expect(p.locator("aside a").filter(has_text="无障碍字幕项目调研")).to_have_count(1)
    button(p, "从组中拆出").click()
    pr.inspect("从组中拆出", widths)
    button(pr.dialog, "确认拆出").click()
    expect(button(p, "从组中拆出")).to_have_count(0)
    button(p, "从知识库移除").click()
    pr.inspect("移除确认", widths)
    button(pr.dialog, "取消").click()
    expect(p.locator(".entry-copy")).to_contain_text("团队版价格")
    pr.verify()
    print(
        "知识库通过，含缺答、组合筛选、正文回查、收藏、修订、关联、归组和拆出。",
        flush=True,
    )


def local_previews(pr, widths):
    p = pr.page
    pr.visit("/models")
    expect(button(p, "查看本机摘录")).to_be_disabled()
    check(not p.locator("input:checked").count(), "默认勾选了材料")
    pr.inspect("材料选择", widths)
    p.get_by_label("脱敏项目摘要").check()
    pr.inspect("只选项目", widths)
    button(p, "查看本机摘录").click()
    expect(p.locator(".task-material")).to_have_count(2)
    expect(p.locator(".task-material").first).to_contain_text("P1")
    expect(p.locator(".task-material").last).to_contain_text("P2")
    expect(p.locator(".skips")).to_contain_text("P3")
    expect(p.locator(".work-main")).not_to_contain_text("脱敏研究摘录")
    pr.inspect("项目本机预览", widths)
    p.reload()
    expect(p.locator(".task-material")).to_have_count(2)
    p.get_by_role("link", name="查看近期任务").click()
    expect(p.locator(".model-row")).to_have_count(8)
    pr.inspect("近期任务", widths)
    button(p, "账号与接口").click()
    expect(p.locator(".account-check")).to_contain_text("尚未核对")
    expect(button(p, "检查本机账号")).to_have_count(0)
    expect(button(p, "配置接口")).to_have_count(0)
    check(
        ("POST", "jobs") not in pr.log and ("POST", "providers/check") not in pr.log,
        "演示尝试写入模型任务",
    )
    pr.verify()
    print(
        "演示材料选择通过，项目 P1、P2 单独显示，未核对 P3 跳过，无模型请求。",
        flush=True,
    )


class SyntheticAccounts:
    """Injected only into a disposable UI test. Never used by the subscription validation."""

    current = None

    def refresh(self):
        at = datetime.now(UTC)
        self.current = Accounts(
            chatgpt=Account(
                provider="chatgpt",
                installed=True,
                authenticated=True,
                model="ui-fixture",
                plan="test",
                state="available",
                checked_at=at,
                detail="模拟测试账号，无实际订阅查询。",
                windows=[
                    {
                        "minutes": 300,
                        "used_percent": 23,
                        "resets_at": int(at.timestamp()) + 7200,
                    }
                ],
            ),
            deepseek=Account(
                provider="deepseek",
                installed=False,
                state="missing",
                checked_at=at,
                detail="测试未安装状态。",
            ),
        )
        return self.current


class LocalReplies:
    def __init__(self):
        self.release = threading.Event()
        self.calls = []
        self.failure = None

    def __call__(self, job, _, stats):
        self.calls.append(job.id)
        check(
            job.provider == "chatgpt" and job.model == "ui-fixture", "测试发送目标不符"
        )
        if not self.release.wait(90):
            raise ProviderError("timeout")
        if self.failure:
            raise ProviderError(self.failure)
        notes = [{"text": m.text, "refs": [m.ref]} for m in job.materials]
        return Reply(
            text=json.dumps({"items": notes}, ensure_ascii=False),
            usage=Usage(attempted=True),
        )


def isolated_tour(pr, widths, root, app):
    p = pr.page
    pr.visit("/projects")
    expect(p.locator(".empty-box")).to_contain_text("暂无")
    pr.inspect("空项目", widths)
    button(p, "新建项目").click()
    pr.dialog.get_by_label("项目名称").fill("验收记录")
    pr.dialog.get_by_label("加入跟进").check()
    button(pr.dialog, "创建并跟进").click()
    expect(p.locator("h1")).to_have_text("验收记录")
    pr.visit("/sources")
    expect(p.locator(".source-card")).to_have_count(0)
    pr.inspect("空来源", widths)
    button(p, "添加来源").click()
    expect(pr.dialog).to_contain_text("会话历史")
    pr.inspect("来源授权", widths)
    sel = pr.dialog.locator("select").first
    sel.select_option("progress_file")
    expect(button(pr.dialog, "授权手动同步")).to_be_disabled()
    pr.dialog.get_by_label("对应项目").select_option(label="验收记录")
    pr.inspect("进度文件授权", widths)
    progress = root / "独立进度.md"
    progress.write_text(
        "项目名称：验收记录\n当前阶段：正式体验\n下一步：核对进度\n截止日：2026-12-27",
        encoding="utf-8",
    )
    pr.dialog.get_by_placeholder("选择或粘贴本机完整路径").fill(str(progress))
    check(not source_state(app), "选择文件时已授权")
    button(pr.dialog, "授权手动同步").click()
    expect(p.locator(".source-info")).to_contain_text("验收记录")
    p.locator(".source-info").click()
    expect(p.locator(".source-expanded")).to_contain_text("还没有同步记录")
    button(p, "立即同步").click()
    expect(p.locator(".run-details")).to_contain_text("同步完成", timeout=12000)
    expect(p.locator(".run-details")).to_contain_text("新增 1")
    button(p, "选择日报位置").click()
    sel.select_option("grok_folder")
    pr.inspect("新增日报位置", widths)
    folder = root / "单独投递文件夹"
    folder.mkdir()
    pr.dialog.get_by_placeholder("选择或粘贴本机完整路径").fill(str(folder))
    scheduled = pr.dialog.get_by_role("checkbox", name=re.compile("持续自动同步"))
    expect(scheduled).not_to_be_checked()
    expect(button(pr.dialog, "授权手动同步")).to_be_enabled()
    scheduled.check()
    expect(button(pr.dialog, "开启日报检查")).to_be_enabled()
    button(pr.dialog, "开启日报检查").click()
    expect(p.get_by_role("switch")).to_have_attribute("aria-checked", "true")
    grants = source_state(app)
    check(
        len(grants) == 2
        and sorted(v[:3] for v in grants.values())
        == [("grok_folder", True, True), ("progress_file", True, False)],
        "授权范围不符",
    )
    p.get_by_role("switch").click()
    expect(p.get_by_role("switch")).to_have_attribute("aria-checked", "false")
    pr.visit("/projects")
    p.locator("a.project-link").first.click()
    # The file carries both progress and a deadline. Editing the next step
    # must leave the stage and the date pending until separately confirmed.
    expect(p.get_by_role("region", name="核对进度")).to_contain_text("正式体验")
    start = len(pr.log)
    button(p, "编辑进度建议").click()
    expect(button(pr.dialog, "确认修改并采纳")).to_be_disabled()
    pr.dialog.get_by_role("checkbox", name="采纳下一步").check()
    pr.dialog.get_by_role("textbox", name=re.compile("下一步")).fill("复查用户反馈")
    button(pr.dialog, "确认修改并采纳").click()
    expect(p.locator(".progress-summary")).to_contain_text("复查用户反馈")
    expect(p.locator(".progress-summary")).not_to_contain_text("正式体验")
    expect(p.locator(".progress-summary")).to_contain_text("期限待定")
    expect(p.get_by_role("region", name="核对期限")).to_contain_text("12 月 27 日")
    button(p, "采纳进度").click()
    button(pr.dialog, "确认采纳进度").click()
    expect(p.locator(".progress-summary")).to_contain_text("正式体验")
    expect(p.locator(".progress-summary")).to_contain_text("期限待定")
    button(p, "采纳期限").click()
    button(pr.dialog, "确认采纳期限").click()
    expect(p.locator(".progress-summary")).to_contain_text("12 月 27 日")
    check_project_decisions(pr.log[start:], 3)
    button(p, "停止跟进").click()
    button(pr.dialog, "确认停止跟进").click()
    expect(p.locator(".work-heading")).to_contain_text("已暂停")
    check(all(not v[1] for v in source_state(app).values()), "暂停项目未停止读取")
    pr.verify()
    print(
        "空库新增进度与日报来源通过，只检查隔离目录、编辑采纳、项目暂停联动。",
        flush=True,
    )


def uploads_tour(pr, widths):
    p = pr.page
    pr.visit("/library")
    expect(p.locator(".library-results")).to_contain_text("知识库还是空的")
    pr.inspect("空知识库", widths)
    button(p, "导入报告").click()
    pr.inspect("导入报告", widths)
    picker = pr.dialog.locator("input[type=file]")
    before = pr.log.count(("POST", "library/import"))
    picker.set_input_files(
        {
            "name": "无效文件.txt",
            "mimeType": "text/plain",
            "buffer": b"x" * (5 * 1024 * 1024 + 1),
        }
    )
    expect(pr.dialog).to_contain_text("不能超过 5 MiB")
    expect(button(pr.dialog, "确认导入")).to_be_disabled()
    pr.inspect("文件超限", widths)
    picker.set_input_files(
        {"name": "虚构脚本.js", "mimeType": "text/plain", "buffer": b"invalid"}
    )
    expect(button(pr.dialog, "确认导入")).to_be_disabled()
    check(pr.log.count(("POST", "library/import")) == before, "不支持的文件已发给后端")
    button(pr.dialog, "移除待导入文件").click()
    expect(pr.dialog.locator(".file-choice")).to_contain_text("选择文件")
    expect(pr.dialog.locator(".file-choice")).to_be_focused()
    expect(button(pr.dialog, "确认导入")).to_be_disabled()
    body = "样例条目 " * 1200
    filename = "核对报告.md"
    for idx, expected in enumerate(("已收录", "没有重复收录", "报告已更新")):
        if idx:
            button(p, "导入报告").click()
        content = "# 文件边界核对\n" + body + ("补充第二版" if idx == 2 else "第一版")
        # Exercise the full proxy and parser at exactly the file limit.
        # Whitespace padding leaves the extracted text unchanged for deduplication.
        data = content.encode()
        if not idx:
            data = data.ljust(5 * 1024 * 1024, b" ")
        picker.set_input_files(
            {"name": filename, "mimeType": "text/markdown", "buffer": data}
        )
        pr.dialog.locator("select").select_option("investigation")
        if not idx:
            pr.inspect("已选报告", widths)
        button(pr.dialog, "确认导入").evaluate("b=>{b.click();b.click()}")
        expect(pr.dialog).to_have_count(0, timeout=12000)
        expect(p.locator(".work-note")).to_contain_text(expected)
        expect(p.locator("a.library-row")).to_have_count(1)
    check(pr.log.count(("POST", "library/import")) == before + 3, "导入按钮重复提交")
    p.locator("a.library-row").click()
    expect(p.locator(".entry-copy")).to_contain_text("补充第二版")
    expect(p.locator(".editions button")).to_have_count(2)
    button(p, "修订资料").click()
    pr.dialog.locator("textarea").fill(body + "第三版由本人补充")
    button(pr.dialog, "保存修订").click()
    expect(p.locator(".entry-copy")).to_contain_text("第三版由本人补充")
    p.reload()
    expect(p.locator(".editions button")).to_have_count(3)
    button(p, "从知识库移除").click()
    button(pr.dialog, "确认移除").click()
    expect(p.locator("h1")).to_contain_text("已从知识库移除")
    p.get_by_role("link", name="返回知识库").click()
    expect(p.locator(".library-results")).to_contain_text("知识库还是空的")
    button(p, "导入报告").click()
    picker.set_input_files(
        {"name": filename, "mimeType": "text/markdown", "buffer": content.encode()}
    )
    button(pr.dialog, "确认导入").click()
    expect(p.locator(".work-note")).to_contain_text("未重新导入")
    # The notice appears before the list reload finishes. Zero links during loading is not
    # evidence of an empty result. Wait for the server-confirmed state before navigating.
    expect(p.locator(".library-results")).to_contain_text("知识库还是空的")
    expect(p.locator("a.library-row")).to_have_count(0)
    pr.verify()
    print(
        "导入通过，5 MiB 可导入，超 1 字节拦截、格式预检、移除待选、换文件、双击、同名版本、移除后不导回。",
        flush=True,
    )


def settings_tour(pr, widths, config, replies):
    p = pr.page
    pr.visit("/models")
    button(p, "账号与接口").click()
    expect(p.locator(".api-settings")).to_contain_text("未设置")
    pr.inspect("账号与接口", widths)
    button(p, "配置接口").click()
    pr.inspect("自填接口", widths)
    dialog = pr.dialog
    address = dialog.get_by_label("接口基础地址")
    model = dialog.get_by_label("模型名称")
    secret = dialog.locator("input[type=password]")
    address.fill("https://one.example.com/v1")
    model.fill("standalone-sample")
    secret.fill(secrets.token_hex(16))
    address.fill("https://two.example.com/v1")
    check(not secret.input_value(), "更改地址后输入框仍留密钥")
    expect(button(dialog, "保存配置")).to_be_disabled()
    submitted = secrets.token_hex(16)
    secret.fill(submitted)
    dialog.get_by_label("启用此接口").check()
    button(dialog, "保存并启用").click()
    expect(p.locator(".work-note")).to_contain_text("已保存并启用接口")
    check(
        config.read().public.enabled and config.read().api_key == submitted,
        "配置没有写入临时服务器",
    )
    check(
        submitted not in p.content() and submitted not in p.url, "凭据泄露到界面或地址"
    )
    check(not replies.calls and ("POST", "jobs") not in pr.log, "保存即触发了调用")
    p.reload()
    button(p, "编辑接口").click()
    check(not secret.input_value(), "密钥被回填")
    address.fill("https://different.example.com/v1")
    expect(button(dialog, "保存并启用")).to_be_disabled()
    p.once("dialog", lambda confirm: confirm.accept())
    button(dialog, "取消").click()
    expect(dialog).to_have_count(0)
    p.get_by_label("测试目标").select_option("api")
    button(p, "预览连接测试").click()
    expect(p.locator(".task-material")).to_have_count(1)
    expect(p.locator(".task-material")).to_contain_text("T1")
    expect(p.locator(".job-cols")).to_contain_text("当前未授权按量调用")
    expect(button(p, "确认本次连接测试")).to_have_count(0)
    check(not replies.calls, "按量禁用时发生调用")
    pr.inspect("按量未授权", widths)
    previous = p.url
    pr.visit("/models?tab=accounts")
    button(p, "清空配置").click()
    pr.inspect("清空接口确认", widths)
    button(dialog, "确认清空").click()
    expect(p.locator(".work-note")).to_contain_text("已清空")
    check(not config.read().public.has_key and not config.read().api_key, "清空未生效")
    p.goto(previous)
    expect(p.locator(".work-heading")).to_contain_text("预览已失效")
    expect(button(p, "确认本次连接测试")).to_have_count(0)
    pr.inspect("配置变化后预览失效", widths)
    pr.verify()
    print(
        "自填接口通过，随机测试值仅保存到临时后端，换址重填、按量阻断、T1 单句、清空和失效。",
        flush=True,
    )


def model_tour(pr, widths, replies):
    p = pr.page
    pr.visit("/models?tab=accounts")
    button(p, "检查本机账号").evaluate("b=>{b.click();b.click()}")
    expect(p.locator(".account-result")).to_have_count(2)
    expect(p.locator(".quota")).to_contain_text("23%")
    check(pr.log.count(("POST", "providers/check")) == 1, "账号检查重复")
    button(p, "选择材料").click()
    p.get_by_label("本次处理方式").select_option("chatgpt")
    expect(button(p, "核对发送内容")).to_be_disabled()
    p.get_by_label("脱敏项目摘要").check()
    before = pr.log.count(("POST", "jobs"))
    button(p, "核对发送内容").evaluate("b=>{b.click();b.click()}")
    expect(p.locator(".task-material")).to_have_count(2)
    check(pr.log.count(("POST", "jobs")) == before + 1, "重复创建预览")
    expect(p.locator(".work-main")).not_to_contain_text("脱敏研究摘录")
    expect(p.locator(".skips")).to_contain_text("P3")
    check(not replies.calls, "预览已发生调用")
    approved = button(p, "确认本次发送")
    expect(approved).to_be_enabled()
    try:
        approved.evaluate("b=>{b.click();b.click()}")
        expect(p.locator(".work-note")).to_contain_text("任务仍由本机处理")
        p.reload()
        expect(p.locator(".work-note")).to_contain_text("任务仍由本机处理")
        p.get_by_role("link", name="离开并查看近期任务").click()
        p.locator(".model-row a").first.click()
        expect(p.locator(".work-note")).to_contain_text("任务仍由本机处理")
        check(len(replies.calls) == 1, "刷新或返回后重复派发")
    finally:
        replies.release.set()
    expect(p.locator(".task-points .point")).to_have_count(2, timeout=12000)
    p.locator(".task-points summary").first.click()
    expect(p.locator(".task-points details[open]")).to_contain_text("项目 P1")
    p.reload()
    expect(p.locator(".task-points .point")).to_have_count(2)
    check(
        len(replies.calls) == 1 and pr.log.count(("POST", "jobs/{id}/confirm")) == 1,
        "确认未去重",
    )
    replies.failure = "timeout"
    pr.visit("/models?tab=accounts")
    button(p, "预览连接测试").click()
    expect(p.locator(".task-material")).to_have_count(1)
    expect(p.locator(".task-material")).to_contain_text("T1")
    button(p, "确认本次连接测试").click()
    expect(p.locator(".work-note")).to_contain_text("响应超时", timeout=12500)
    p.reload()
    expect(p.locator(".work-note")).to_contain_text("没有自动重发")
    check(
        len(replies.calls) == 2 and len(set(replies.calls)) == 2,
        "连接测试重复或复用摘要",
    )
    pr.verify()
    print(
        "模拟服务通过，授权范围、账号、测试单句、双击、排队刷新、退出等待、引用与超时回退。此项不是订阅验证。",
        flush=True,
    )


def fault_tour(browser, url, config, widths, capture):
    """Faults have their own log, separate from all successful operations."""
    pr = DeskProbe(browser, url, capture=capture)
    p = pr.login(config)
    pr.visit("/projects")
    p.locator(".project-link").filter(has_text="待核对").first.click()
    expect(p.locator(".comparison")).to_contain_text("12 月 25 日")
    second = pr.context.new_page()
    second.goto(p.url)
    # Explicit ignore closes this scope. Dismissing a preview would leave it open.
    button(second, "忽略期限建议").click()
    button(second.get_by_role("dialog"), "确认忽略").click()
    expect(second.locator(".work-note")).to_contain_text("已忽略")
    expect(second.locator(".progress-summary")).to_contain_text("12 月 25 日")
    second.close()
    start = len(pr.log)
    button(p, "采纳期限").click()
    button(pr.dialog, "确认采纳期限").click()
    expect(pr.dialog.get_by_role("alert")).to_contain_text("重新读取")
    expect(button(pr.dialog, "确认采纳期限")).to_be_disabled()
    pr.inspect("版本冲突", widths)
    button(pr.dialog, "重新读取").click()
    expect(p.locator(".progress-summary")).to_contain_text("12 月 25 日")
    expect(p.locator(".comparison")).to_have_count(0)
    expect(p.locator("summary").first).to_contain_text("忽略期限建议")
    check_project_decisions(pr.log[start:], 1)
    p.goto(url + "/library/" + "f" * 32)
    expect(p.locator("main").get_by_role("alert")).to_contain_text("已不可用")
    pr.inspect("记录不存在", widths)
    p.get_by_role("link", name="返回知识库").click()
    expect(p.locator("a.library-row")).to_have_count(10)
    p.route(
        "**/api/v1/desk/library?**", lambda r: r.abort("internetdisconnected"), times=1
    )
    p.get_by_label("搜索知识库").fill("报告")
    button(p, "搜索").click()
    expect(p.locator("main").get_by_role("alert")).to_contain_text("暂时连不上")
    pr.inspect("断线重查", widths)
    button(p, "重新读取").click()
    expect(p.locator(".result-head")).to_contain_text("匹配")
    expect(p.get_by_label("搜索知识库")).to_have_value("报告")
    check("报告" not in p.url, "断线重试暴露检索词")
    p.route(
        "**/api/v1/desk/sources",
        lambda r: r.fulfill(
            status=403,
            headers={"Cache-Control": "no-store"},
            json={"error": {"code": "permission_denied", "message": "sensitive-error"}},
        ),
        times=1,
    )
    p.goto(url + "/sources")
    expect(p.locator("main").get_by_role("alert")).to_contain_text("无法读取")
    check(
        "sensitive-error" not in p.content() and not p.locator(".source-info").count(),
        "拒绝后未清屏",
    )
    pr.inspect("无权读取", widths)
    button(p, "重新读取").click()
    expect(p.locator(".source-card.daily")).to_be_visible()
    pr.context.clear_cookies()
    p.reload()
    p.get_by_text("本机服务已连接").wait_for()
    check(not p.locator(".source-card").count(), "过期仍显示来源")
    check(not pr.errors, pr.errors)
    check(
        [r[2] for r in pr.failed if len(r) == 3] == [409, 404, 403, 401],
        "预期错误码不一致",
    )
    interrupted = [r for r in pr.failed if len(r) > 3]
    cancelled = ("GET", "projects", "fetch", "net::ERR_ABORTED")
    check(
        interrupted.count(cancelled) <= 1
        and [r for r in interrupted if r != cancelled]
        == [("GET", "library", "fetch", "net::ERR_INTERNET_DISCONNECTED")],
        "只允许一次模拟检索断线及拒绝权限时取消并行的项目读取",
    )
    print(f"权限拒绝时取消并行读取 {interrupted.count(cancelled)} 次。", flush=True)
    check(
        all(s == "网络" for s in pr.console) and len(pr.console) <= 5,
        "故障流程有脚本错误",
    )
    pr.context.close()
    print(
        "独立故障测试通过，真实双页变更冲突 409、删除后同类缺失地址 404、模拟断网和拒绝 403、会话失效 401。脚本异常 0。",
        flush=True,
    )


def recover_tour(browser, url, config, replies):
    pr = DeskProbe(browser, url)
    p = pr.login(config)
    replies.failure = None
    replies.release.clear()
    count = len(replies.calls)
    try:
        pr.visit("/models?tab=accounts")
        button(p, "检查本机账号").click()
        expect(p.locator(".account-result")).to_have_count(2)
        button(p, "选择材料").click()
        p.get_by_label("本次处理方式").select_option("chatgpt")
        p.get_by_label("公开资讯", exact=True).check()
        button(p, "核对发送内容").click()
        expect(button(p, "确认本次发送")).to_be_enabled()

        def lose_receipt(route):
            response = route.fetch()
            check(response.status == 202, "提交未被接收")
            route.abort("connectionclosed")

        p.route("**/api/v1/desk/jobs/*/confirm", lose_receipt, times=1)
        button(p, "确认本次发送").click()
        expect(p.locator(".work-note")).to_contain_text("任务仍由本机处理")
        check(len(replies.calls) == count + 1, "提交回执丢失后重复派发")
        p.route(
            "**/api/v1/desk/jobs/*", lambda r: r.abort("internetdisconnected"), times=3
        )
        expect(p.get_by_text("重新连接", exact=True)).to_be_visible(timeout=28000)
        expect(p.locator(".work-main")).to_contain_text("自动检查已停止")
    finally:
        replies.release.set()
    button(p, "重新连接").click()
    expect(p.locator(".point")).to_have_count(2, timeout=10000)
    check(len(replies.calls) == count + 1, "手动恢复后发生重发")
    check(
        not pr.errors and len(pr.failed) == 4 and all(len(r) > 3 for r in pr.failed),
        "模拟故障数量异常",
    )
    check(
        all(s == "网络" for s in pr.console) and len(pr.console) <= 4,
        "任务恢复有脚本错误",
    )
    pr.context.close()
    print(
        "模拟确认回执断线及轮询连续失败 3 次，手动重查成功，服务只收到 1 个任务。",
        flush=True,
    )


def run(name, capture=False, audit=False, quick=False):
    if name == "webkit" and (FRONTEND / "node_modules/.cache/playwright").is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(
            FRONTEND / "node_modules/.cache/playwright"
        )
    ensure_build()
    widths = [1440, 390] if quick else list(VIEWPORTS)
    with (
        tempfile.TemporaryDirectory(prefix="shizhi-operations-ui-") as folder,
        browser_for(name) as browser,
    ):
        root = Path(folder).resolve()
        config = prepare(Paths(root / "data", root / ".env"), root)
        app = application(config)
        with api_server(app) as api, web_server(api, demo=True) as (url, _):
            pr = DeskProbe(browser, url, capture=capture, audit=audit)
            pr.login(config)
            navigation_tour(pr, widths)
            projects_tour(pr, widths)
            source_tour(pr, widths, app)
            library_tour(pr, widths)
            local_previews(pr, widths)
            pr.logout()
            pr.verify()
            count = pr.visits
            pr.context.close()
        if name != "webkit":
            fresh = root / "conflict"
            fresh.mkdir()
            clean = prepare(Paths(fresh / "data", fresh / ".env"), fresh)
            with (
                api_server(application(clean)) as api,
                web_server(api, demo=True) as (url, _),
            ):
                fault_tour(browser, url, clean, widths, capture)
        isolated = Config(Paths(root / "isolated", root / ".local-config"))
        replies = LocalReplies()
        app = create_app(
            isolated.paths,
            legacy_ui=False,
            accounts=SyntheticAccounts(),
            generate=replies,
            clock=lambda: AT,
        )
        with api_server(app) as api, web_server(api, demo=False) as (url, _):
            try:
                pr = DeskProbe(browser, url, capture=capture, audit=audit)
                pr.login(isolated)
                isolated_tour(pr, widths, root, app)
                uploads_tour(pr, widths)
                settings_tour(pr, widths, isolated, replies)
                model_tour(pr, widths, replies)
                pr.logout()
                pr.verify()
                count += pr.visits
                pr.context.close()
                if name != "webkit":
                    recover_tour(browser, url, isolated, replies)
            finally:
                replies.release.set()
        print(
            f"{name} {widths} 共核对 {count} 处正常页面和弹窗，用户路径控制台错误 0，失败请求 0。",
            flush=True,
        )
