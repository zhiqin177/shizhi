"""Check the project panel and its database effects in a disposable desktop build."""

import sqlite3

from check_operations_ui import button, check_project_decisions
from check_today_ui import check
from playwright.sync_api import expect


def markers(path):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        return tuple(
            db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
            for table in (
                "brief_issues",
                "jobs",
                "sync_runs",
                "project_events",
                "phone_devices",
            )
        )


def check_package_project(pc, db, widths):
    p = pc.page
    row = p.locator(".actions .project-row").filter(has_text="复核 12 段录音")
    expect(row).to_contain_text("12 月 25 日")
    pc.activate(row)
    pc.activate(pc.dialog.get_by_role("link", name="核对进度与历史"))
    pc.contains(".comparison", "12 月 25 日")
    pc.contains(".proposed", "12 月 27 日")
    initial = markers(db)
    # Scope-specific review now requires a separate confirmation. Count
    # that write and the database event independently of timeline reads.
    before = len(pc.log)
    button(p, "采纳期限").click()
    button(pc.dialog, "确认采纳期限").evaluate("b=>{b.click();b.click()}")
    pc.contains(".work-note", "已采纳")
    pc.contains(".progress-summary", "12 月 27 日")
    pc.inspect("本机包下午确认改期", widths)
    check_project_decisions(pc.log[before:], 1)
    check(markers(db)[3] == initial[3] + 1, "变更次数错误")
