"""Exercise the two independent daily grants with an entirely fictional local library."""

import time

import pytest
from library_support import call, consent, wait
from test_collection import fixed
from test_progress import decide as decide_progress
from test_progress import detail
from test_project_choices import choices, pending
from test_project_daily import due, local
from test_project_folder import desktop
from test_project_index import API, act, code, counts, decide, pick, read

from app.tools import project_folder


def plan(t):
    (item,) = call(t, API + "/daily")["roots"]
    return item


def daily(t, root, at, status=200):
    result = call(t, API + "/" + root["id"] + "/daily", "POST", status, **consent(root), at=at)
    return result if status != 200 else result["roots"][0]


def follow(t, root, ids, *, at="09:00", status=200):
    return act(t, root, "follow", status, entry_ids=ids, follow=True, daily_at=at)


def progress(t, item, file):
    return call(
        t,
        "sources",
        "POST",
        201,
        confirm=True,
        kind="progress_file",
        location=str(file),
        project_id=item["id"],
        schedule=fixed("09:00"),
    )


def test_scheduled_folder_and_file_wake_together_after_restart_without_manual_trigger(
    paths, tmp_path, monkeypatch
):
    # The actual background loop wakes every 15s. No direct invocation of its callback.
    now = local("2026-12-31 23:55")
    folder = tmp_path / "我的产品"
    cloud = code(folder, "云舟笔记")
    progress_file = cloud / "项目状态.md"
    progress_file.write_text("项目名称：云舟笔记\n当前阶段：小范围试用")
    other_file = cloud / "未授权进度.md"
    other_file.write_text("项目名称：云舟笔记\n当前阶段：已经结束\n截止日：2027-01-05")
    with desktop(paths, clock=lambda: now) as t:
        root = pick(t, monkeypatch, folder)
        assert not call(t, "sources") and plan(t)["mode"] == "manual"
        root = follow(t, root, [root["entries"][0]["id"]])
        (cloud_card,) = call(t, "reading/projects")["projects"]
        assert not detail(t, cloud_card)["pending"] and not call(t, "sources")
        source = progress(t, cloud_card, progress_file)
        assert source["automatic"] and not source["recent"]
        assert source["next_collection_at"] == plan(t)["next_check"] == local("2027-01-01 09:00")
        assert not pending(t)
    now = local("2027-01-01 09:08")
    code(folder, "青苔录音", "src/audio.js")
    code(folder, "只有文档", "PRD.md")
    code(folder, "云舟笔记", "engine/another.py")
    with desktop(paths, clock=lambda: now) as t:
        end = time.monotonic() + 25
        while time.monotonic() < end:
            (status,) = call(t, "sources")
            if status["recent"] and plan(t)["checked_at"] == now:
                break
            time.sleep(0.25)
        else:
            pytest.fail("no scheduled checks after restarting isolated service")
        task = wait(t, status["recent"])
        assert task["state"] == "done" and task["stats"]["added"] == 1
        assert plan(t)["activities"][0]["activity"] == "changed"
        assert plan(t)["pending_count"] == pending(t) == 1
        assert plan(t)["next_check"] == local("2027-01-02 09:00")
        (view,) = choices(t)
        assert [i["name"] for i in view["entries"] if i["state"] == "pending"] == ["青苔录音"]
        assert call(t, API + "/daily")["new_entry_ids"] == [
            i["id"] for i in view["entries"] if i["name"] == "青苔录音"
        ]
        assert len(call(t, "reading/projects")["projects"]) == 1
        before = detail(t, cloud_card)
        assert before["pending"] == 1 and before["stage"] == "" and before["due"] is None
        (change,) = before["changes"]
        assert change["fields"] == {"stage": "小范围试用"}
        assert change["evidence"][0]["source_id"] == source["id"]
        after = decide_progress(t, before)
        assert after["stage"] == "小范围试用" and not after["pending"]
        assert after["due"] == before["due"] and after["next_step"] == before["next_step"]
        assert not t.state.accounts.calls
        # Keep folder, file and human progress independent.
        paused = daily(t, plan(t), None)
        assert paused["mode"] == "manual" and paused["next_check"] is None
        (file_row,) = call(t, "sources")
        assert file_row["automatic"] and file_row["enabled"]
        call(t, "sources/" + source["id"], "PATCH", **consent(file_row), enabled=False, automatic=False)
        (directory,) = read(t)
        assert (directory["id"], directory["version"]) == (paused["id"], paused["version"])
        one = decide(t, directory, "青苔录音", "ignore")
        assert not pending(t)
    now = local("2027-01-02 10:00")
    progress_file.write_text("项目名称：云舟笔记\n当前阶段：不应读取")
    code(folder, "新增但未检查", "src/new.ts")
    with desktop(paths, clock=lambda: now) as t:
        due(t)
        t.state.scheduler.check_due()
        assert plan(t)["mode"] == "manual" and pending(t) == 0
        assert detail(t, cloud_card)["stage"] == "小范围试用"
        assert not detail(t, cloud_card)["pending"]
        assert call(t, "sources")[0]["recent"]["id"] == task["id"]
        assert act(t, one, "revoke") is None and call(t, API + "/daily") == {
            "roots": [],
            "new_entry_ids": [],
        }
        assert detail(t, cloud_card)["stage"] == "小范围试用"


def test_follow_requires_direct_confirmation_and_all_folder_observations(paths, tmp_path, monkeypatch):
    folder = tmp_path / "在研"
    one = code(folder, "一号")
    two = code(folder, "二号", "src/play.js")
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        ids = [i["id"] for i in root["entries"]]
        url = API + "/" + root["id"] + "/follow"
        data = {**consent(root), "entry_ids": ids, "daily_at": "09:00", "follow": True}
        for override in (
            {"confirm": 1},
            {"confirm": False},
            {"follow": False},
            {"follow": 1},
            {"daily_at": "7:00"},
            {"daily_at": " 09:00"},
            {"daily_at": True},
            {"path": str(one)},
            {"entry_ids": ids + ids},
            {"entry_ids": []},
            {"owner": "else"},
        ):
            call(t, url, "POST", 422, **(data | override))
        for key in ("daily_at", "follow", "confirm", "version"):
            call(t, url, "POST", 422, **{k: v for k, v in data.items() if k != key})
        call(t, url.replace("/follow", "/add-candidates"), "POST", 422, **data)
        assert not call(t, "projects")["projects"] and not call(t, "sources")
        assert not read(t)[0]["automatic"]
        (two / "src/new.js").write_text("another fictional source")
        assert follow(t, root, ids, status=409) == "stale_preview"
        assert counts(t) == [1, 2, 0] and not call(t, "projects")["projects"]
        assert plan(t)["mode"] == "manual"
        refreshed = act(t, root, "refresh")
        assert follow(t, root, ids, status=409) == "stale_version"
        checked = follow(t, refreshed, ids, at=None)
        assert counts(t) == [1, 2, 2] and not checked["automatic"]
        assert all(p["following"] for p in call(t, "reading/projects")["projects"])
        planned = daily(t, checked, "09:05")
        assert planned["mode"] == "daily" and planned["at"] == "09:05"
        assert daily(t, checked, "12:00", 409)["error"]["code"] == "stale_version"
        assert daily(t, planned, "12:60", 422)["error"]["code"] == "invalid_input"
        assert call(t, "sources") == [] and plan(t) == planned
        assert act(t, planned, "revoke") is None
        assert daily(t, planned, "09:30", 404)["error"]["code"] == "not_found"


def test_picker_changed_during_follow_rolls_back_and_no_duplicate_timing(paths, tmp_path, monkeypatch):
    folder = tmp_path / "工作区"
    code(folder, "木舟")
    code(folder, "小溪", "src/editor.js")
    with desktop(paths) as t:
        root = pick(t, monkeypatch, folder)
        ids = [i["id"] for i in root["entries"]]
        orig = project_folder.inspect_members

        def pause(*a, **kw):
            got = orig(*a, **kw)
            daily(t, root, "08:25")
            return got

        with monkeypatch.context() as patch:
            patch.setattr(project_folder, "inspect_members", pause)
            assert follow(t, root, ids, status=409) == "project_scan_revoked"
        assert counts(t) == [1, 2, 0] and plan(t)["at"] == "08:25"
        follow(t, plan(t), ids, at=None)
        assert plan(t)["at"] == "08:25"
        assert counts(t) == [1, 2, 2] and not pending(t)


def test_daily_new_candidates_are_not_the_old_unselected_ones(paths, tmp_path, monkeypatch):
    folder = tmp_path / "日常工作区"
    now = local("2026-12-31 13:54")
    code(folder, "暂未勾选")
    with desktop(paths, clock=lambda: now) as t:
        root = pick(t, monkeypatch, folder)
        assert not call(t, API + "/daily")["new_entry_ids"]
        daily(t, root, "09:00")
        code(folder, "今日新增", "src/here.py")
        now = local("2027-01-01 09:00")
        due(t)
        (view,) = choices(t)
        (added,) = call(t, API + "/daily")["new_entry_ids"]
        assert next(i["name"] for i in view["entries"] if i["id"] == added) == "今日新增"
        assert plan(t)["pending_count"] == pending(t) == 2
    with desktop(paths, clock=lambda: now) as t:
        assert call(t, API + "/daily")["new_entry_ids"] == [added]
        now = local("2027-01-02 09:01")
        due(t)
        assert not call(t, API + "/daily")["new_entry_ids"]
        assert plan(t)["pending_count"] == 2 and not call(t, "projects")["projects"]


def test_workspace_choice_groups_together_newest_first_without_merging(paths, tmp_path, monkeypatch):
    import os

    folder = tmp_path / "已授权位置"
    for i, (name, age) in enumerate([("同名", 5), ("中间", 12), ("同名", 80), ("最后", 91)]):
        product = code(folder / f"区间{i}" / "projects", name)
        stamp = 1_700_000_000 - age
        os.utime(product / "engine/forecast.py", (stamp, stamp))
    with desktop(paths) as t:
        pick(t, monkeypatch, folder)
        (root,) = choices(t)
        assert [item["name"] for item in root["entries"]] == ["同名", "同名", "中间", "最后"]
        a, b, *_ = root["entries"]
        assert a["parent_name"] == "区间0" and b["parent_name"] == "区间2"
        assert a["batch_block"] == b["batch_block"] == "similar"
        assert a["latest_at"] > b["latest_at"] and a["id"] != b["id"]
        assert counts(t) == [1, 4, 0]
