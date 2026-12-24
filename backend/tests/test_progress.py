"""FR1. Only human actions can move a project to the schedule or change its confirmed values."""

import json
from datetime import date, timedelta

import pytest
from library_support import call, consent, grant, launch, project, sync, user_message, write_export

from app.services.projects import bucket, parse_progress
from app.services.research import timestamp
from app.tools.documents import ReadIssue


def detail(user, card):
    return call(user, "projects/" + card["id"])


def update(user, card, status=200, **edit):
    return call(user, "projects/" + card["id"], "PATCH", status, **consent(card), **edit)


def decide(user, card, action="accept", change=None, status=200, **edit):
    proposal = change or card["changes"][0]
    return call(
        user,
        "changes/" + proposal["id"] + "/review",
        "POST",
        status,
        project_version=card["version"],
        action=action,
        **consent(proposal),
        **edit,
    )


def test_choose_only_a_then_observe_confirm_and_pause(user, tmp_path):
    a = project(user, follow=False)
    b = project(user, "项目乙", False)
    assert all(item["bucket"] is None for item in call(user, "projects")["projects"])
    progress = tmp_path / "约定进度.md"
    progress.write_text("项目名称：项目甲\n当前阶段：验证\n下一步：回访\n截止日：2026-12-27")
    assert (
        grant(user, "progress_file", progress, a["id"], status=409)["error"]["code"] == "not_followed"
    )
    a = update(
        user, a, state="active", progress={"stage": "验证", "next_step": "回访", "due": "2026-12-25"}
    )
    src = grant(user, "progress_file", progress, a["id"])
    assert sync(user, src)["added"] == 1
    assert sync(user, src)["checked"] == 0
    view = call(user, "projects")
    assert len(view["projects"]) == 2 and [v["id"] for v in view["projects"] if v["bucket"]] == [
        a["id"]
    ]
    before = detail(user, a)
    assert before["due"] == "2026-12-25" and before["pending"] == 1
    assert before["changes"][0]["fields"] == {"due": "2026-12-27"}
    assert before["changes"][0]["evidence"][0]["label"] == progress.name
    after = decide(user, before)
    assert after["due"] == "2026-12-27" and not after["pending"] and not after["changes"]
    history = next(row for row in after["events"] if row["action"] == "accepted")
    assert history["previous"]["due"] == "2026-12-25" and history["current"]["due"] == "2026-12-27"
    assert history["evidence"][0]["source_id"] == src["id"]
    assert after["provenance"]["due"] == history["evidence"]
    assert after["provenance"]["stage"][0]["kind"] == "manual"
    assert decide(user, before, status=409)["error"]["code"] == "stale_version"
    assert detail(user, b)["bucket"] is None
    paused = update(user, after, state="paused")
    assert not paused["bucket"] and paused["due"] == after["due"]
    source = call(user, "sources")[0]
    assert not source["enabled"] and not source["automatic"]
    assert launch(user, source, 409)["error"]["code"] == "paused"
    restored = update(user, paused, state="active")
    assert restored["bucket"] and not call(user, "sources")[0]["enabled"]
    complete = update(user, restored, state="completed")
    assert complete["bucket"] is None and len(complete["events"]) == len(after["events"]) + 3
    assert not user.calls and not user.accounts.calls


def test_same_change_from_primary_and_drop_one_proposal_with_both_sources(user, tmp_path):
    p = project(user, due="2026-12-25")
    main = tmp_path / "source.txt"
    main.write_text("截止日期: 2026-12-27")
    inbox = tmp_path / "drop"
    inbox.mkdir()
    (inbox / "task.json").write_text(json.dumps({"name": "项目甲", "deadline": "2026-12-27"}))
    a = grant(user, "progress_file", main, p["id"])
    b = grant(user, "progress_drop", inbox, p["id"])
    sync(user, a)
    snapshot = detail(user, p)
    assert sync(user, b)["duplicates"] == 1
    assert decide(user, snapshot, status=409)["error"]["code"] == "stale_version"
    card = detail(user, p)
    assert card["pending"] == 1
    assert {e["kind"] for e in card["changes"][0]["evidence"]} == {"progress_file", "progress_drop"}
    assert card["due"] == "2026-12-25"
    after = decide(user, card, "edit", progress={"due": "2026-12-28"})
    assert after["due"] == "2026-12-28" and not after["pending"]
    assert len(after["provenance"]["due"]) == 3
    assert sync(user, a)["checked"] == sync(user, b)["checked"] == 0


def test_stale_proposals_unchanged_content_and_ignore(user, tmp_path):
    p = project(user, next_step="保留当前安排")
    inbox = tmp_path / "投递"
    inbox.mkdir()
    src = grant(user, "progress_drop", inbox, p["id"])
    body = "更新日期：2026-05-08\n下一步：原建议"
    (inbox / "1.md").write_text(body)
    assert sync(user, src)["added"] == 1
    (inbox / "2.md").write_text(body)
    assert sync(user, src)["duplicates"] == 1
    (inbox / "3.md").write_text("更新日期：2026-05-10\n下一步：较新的建议")
    assert sync(user, src)["added"] == 1
    (inbox / "4.md").write_text("更新日期：2026-05-09\n下一步：迟到且过时")
    assert sync(user, src)["ignored"] == 1
    current = detail(user, p)
    assert current["pending"] == 1 and current["changes"][0]["fields"] == {"next_step": "较新的建议"}
    assert current["next_step"] == p["next_step"]
    after = decide(user, current, "ignore")
    assert after["next_step"] == current["next_step"] and not after["pending"]
    (inbox / "5.md").write_text((inbox / "3.md").read_text())
    assert sync(user, src)["ignored"] == 1
    assert not detail(user, p)["changes"]


def test_two_conflicting_sources_neither_writes_automatically(user, tmp_path):
    p = project(user, due="2026-12-25")
    a = tmp_path / "project.json"
    a.write_text('{"due":"2026-12-26"}')
    b = tmp_path / "inbox"
    b.mkdir()
    (b / "push.md").write_text("期限：2026-12-27")
    for kind, path in (("progress_file", a), ("progress_drop", b)):
        assert sync(user, grant(user, kind, path, p["id"]))["added"] == 1
    card = detail(user, p)
    assert card["pending"] == 2 and card["due"] == p["due"]
    picked = next(x for x in card["changes"] if x["fields"]["due"] == "2026-12-27")
    updated = decide(user, card, change=picked)
    assert updated["due"] == "2026-12-27"
    assert (
        decide(user, card, change=updated["changes"][0], status=409)["error"]["code"] == "stale_version"
    )
    assert decide(user, updated, "ignore")["due"] == "2026-12-27"


def test_edit_does_not_use_outdated_confirmation(user, tmp_path):
    row = project(user)
    note = tmp_path / "a.txt"
    note.write_text("下一步：确认需求\n风险：排期未定")
    src = grant(user, "progress_file", note, row["id"])
    sync(user, src)
    first = detail(user, row)
    assert first["bucket"] == "undated"
    assert decide(user, first, "edit", progress={}, status=422)["error"]["code"] == "invalid_input"
    assert (
        decide(user, first, "ignore", progress={"stage": "oops"}, status=422)["error"]["code"]
        == "invalid_input"
    )
    updated = update(user, first, progress={"risk": "再核对"})
    assert decide(user, first, status=409)["error"]["code"] == "stale_version"
    assert update(user, first, 409, name="不应生效")["error"]["code"] == "stale_version"
    assert updated["risk"] == "再核对" and updated["name"] == row["name"]


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("项目：其他项目\n截止日：2026-12-25", "wrong_project"),
        ("截止日：明天", "invalid_text"),
        ("截止日：2026-02-29", "invalid_text"),
        ("随便一段话，想在25日之前完成", "no_fields"),
        ("下一步：待补充", "no_fields"),
        ("阶段：甲\n阶段：乙", "invalid_text"),
        ("期限：2026-12-25\n截止日：2026-12-27", "invalid_text"),
        ("最近更新：2026-12-25", "no_fields"),
        ("风险：不可发送\n密码：" + "X" * 8, "sensitive"),
        ("阶段：已完成\n更新时间：2999-01-01", "invalid_text"),
    ],
)
def test_invalid_progress_has_explicit_failure(raw, reason):
    with pytest.raises(ReadIssue) as exc:
        parse_progress("demo.md", raw.encode(), "项目甲", timestamp("2025-01-01"))
    assert exc.value.code == reason


def test_progress_markdown_keys_and_no_date_guessing():
    fields, when = parse_progress(
        "方案.md",
        "- **项目名称**：甲\n- **下一步**：确认排期\n截止日：未定\n更新时间：2026-04-01".encode(),
        "甲",
        1,
    )
    assert fields == {"next_step": "确认排期", "due": None}
    assert when == timestamp("2026-03-31T16:00:00Z")


def test_schedule_shanghai_horizon(user):
    today = date.fromisoformat(call(user, "projects")["today"])
    assert call(user, "projects")["horizon_days"] == 7
    for delta, group in ((-1, "overdue"), (0, "today"), (1, "upcoming"), (7, "upcoming"), (8, "later")):
        due = (today + timedelta(days=delta)).isoformat()
        assert bucket("active", due, today) == group
        assert project(user, name="测试" + str(delta), due=due)["bucket"] == group
        for state in ("candidate", "paused", "completed"):
            assert not bucket(state, due, today)
    assert project(user)["bucket"] == "undated"


def test_export_hint_never_follows_workshop_or_links_without_action(user, tmp_path):
    file = write_export(
        tmp_path / "hints.json",
        [
            user_message("建筑声学有什么要求？", "1", project_hint="项目甲"),
            user_message("怎样设计音响？", "2", project_hint="项目甲"),
            user_message("清漆如何使用？", "3", project_hint="项目乙"),
            user_message("陶土的种类有哪些？", "4", project_hint="Idea to Launch Kit"),
            user_message("陶土的作用有哪些？", "5", project_hint="Agent 工坊"),
        ],
    )
    src = grant(user, "orca_export", file)
    sync(user, src)
    rows = call(user, "projects")["projects"]
    assert {x["name"] for x in rows} == {"项目甲", "项目乙"} and len(rows) == 2
    assert all(not r["bucket"] and not r["linked"] for r in rows)
    file.touch()
    sync(user, src)
    assert len(call(user, "projects")["projects"]) == 2


def test_new_deadline_only_supersedes_its_field_late_risk_still_arrives(user, tmp_path):
    p = project(user, due="2026-12-25", stage="旧阶段")
    box = tmp_path / "deliveries"
    box.mkdir()
    src = grant(user, "progress_drop", box, p["id"])
    (box / "first.json").write_text(
        json.dumps(dict(due="2026-12-26", stage="待试用", updated_at="2026-06-01"))
    )
    sync(user, src)
    (box / "second.json").write_text(json.dumps(dict(due="2026-12-27", updated_at="2026-06-03")))
    sync(user, src)
    (box / "third.json").write_text(
        json.dumps(dict(due="2026-12-24", risk="资料不足", updated_at="2026-06-02"))
    )
    sync(user, src)
    live = detail(user, p)
    assert live["due"] == "2026-12-25" and live["stage"] == "旧阶段"
    assert [c["fields"] for c in live["changes"]] == [
        {"due": "2026-12-27"},
        {"risk": "资料不足"},
        {"stage": "待试用"},
    ]
    for _ in range(3):
        live = decide(user, live)
    assert live["due"] == "2026-12-27" and live["stage"] == "待试用" and live["risk"] == "资料不足"


def test_selected_file_sorts_before_newer_conflicting_drop(user, tmp_path):
    p = project(user, due="2026-12-25")
    main = tmp_path / "main.md"
    main.write_text("更新时间：2026-06-01\n期限：2026-12-26")
    box = tmp_path / "follow"
    box.mkdir()
    (box / "drop.md").write_text("更新时间：2026-06-05\n期限：2026-12-27")
    for kind, path in (("progress_drop", box), ("progress_file", main)):
        sync(user, grant(user, kind, path, p["id"]))
    live = detail(user, p)
    assert live["due"] == "2026-12-25"
    assert [c["fields"] for c in live["changes"]] == [{"due": "2026-12-26"}, {"due": "2026-12-27"}]
    assert live["changes"][0]["evidence"][0]["kind"] == "progress_file"
