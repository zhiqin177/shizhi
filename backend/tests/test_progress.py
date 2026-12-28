"""FR1. Only human actions can move a project to the schedule or change its confirmed values."""

import json
from datetime import date, timedelta

import pytest
from library_support import call, consent, grant, launch, project, sync, user_message, write_export
from sqlalchemy import select
from test_research_replay import offline

from app.models.library import Proposal
from app.schemas.library import Change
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
        inventory=[
            {"folder": name, "files": [{"path": f"{name}/src/app.py", "kind": "source", "bytes": 27}]}
            for name in ("项目甲", "项目乙", "Idea to Launch Kit", "Agent 工坊")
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


def progress_inputs(user, folder):
    card = project(user, due="2026-08-20")
    main = folder / "主进度.md"
    main.touch()
    box = folder / "投递"
    box.mkdir()
    primary = grant(user, "progress_file", main, card["id"])
    delivery = grant(user, "progress_drop", box, card["id"])
    return card, (primary, main), (delivery, box / "回访.md")


def propose(user, source, day, *fields):
    grant_row, path = source
    path.write_text("\n".join([f"更新日期：2026-05-{day}", *fields]), encoding="utf-8")
    return sync(user, grant_row)


def supporting(card, **fields):
    rows = [c for c in card["changes"] if c["fields"] == fields]
    assert len(rows) == 1, [c["fields"] for c in card["changes"]]
    return rows[0]


def origins(change):
    assert change["effective_at"] == max(e["observed_at"] for e in change["evidence"])
    return [(e["kind"], e["observed_at"]) for e in change["evidence"]]


@pytest.mark.parametrize("order", ["ABC", "BAC", "ACB", "BCA", "CAB", "CBA"])
def test_risk_converges_after_partial_replacement_and_stays_ignored(paths, tmp_path, order):
    with offline(paths) as user:
        card, main, drop = progress_inputs(user, tmp_path)
        steps = {
            "A": (main, 12, "截止日：2026-08-22", "风险：等回访"),
            "B": (drop, 13, "风险：等回访"),
            "C": (main, 14, "截止日：2026-08-23"),
        }
        for key in order:
            propose(user, *steps[key])
            if order == "ABC" and key == "B":
                before = detail(user, card)
        live = detail(user, card)
        assert live["due"] == "2026-08-20" and not live["risk"]
        assert live["pending"] == len(live["changes"]) == 2
        assert call(user, "projects")["projects"][0]["pending"] == 2
        risk = supporting(live, risk="等回访")
        assert origins(risk) == [
            ("progress_file", timestamp("2026-05-12")),
            ("progress_drop", timestamp("2026-05-13")),
        ]
        assert origins(supporting(live, due="2026-08-23")) == [
            ("progress_file", timestamp("2026-05-14"))
        ]
        if order == "ABC":
            for old in before["changes"]:
                for action in ("accept", "edit", "ignore"):
                    edit = {"progress": {"risk": "过期操作"}} if action == "edit" else {}
                    decide(user, before, action, change=old, status=409, **edit)
            assert detail(user, card) == live
    with offline(paths) as user:
        assert detail(user, card) == live
        kept = decide(user, live, "ignore", change=risk)
        assert kept["pending"] == 1 and kept["due"] == "2026-08-20" and not kept["risk"]
        assert kept["changes"][0]["fields"] == {"due": "2026-08-23"}
        history = next(e for e in kept["events"] if e["action"] == "ignored")
        assert history["evidence"] == risk["evidence"]
        propose(user, drop, 13, "风险：等回访")
        assert detail(user, card) == kept


@pytest.mark.parametrize("mode", ["manual", "accept", "edit"])
def test_confirmed_date_leaves_one_risk_with_both_origins(user, tmp_path, mode):
    card, main, drop = progress_inputs(user, tmp_path)
    propose(user, main, 12, "截止日：2026-08-22", "风险：等回访")
    propose(user, drop, 13, "风险：等回访")
    before = detail(user, card)
    if mode == "manual":
        saved = update(user, before, progress={"due": "2026-08-22"})
    else:
        file = tmp_path / "单独期限.md"
        file.touch()
        source = grant(user, "progress_file", file, card["id"])
        due = "2026-08-22" if mode == "accept" else "2026-08-24"
        propose(user, (source, file), 15, "截止日：" + due)
        current = detail(user, card)
        patch = {"progress": {"due": "2026-08-22"}} if mode == "edit" else {}
        saved = decide(user, current, mode, change=supporting(current, due=due), **patch)
    assert saved["pending"] == 1 and saved["due"] == "2026-08-22" and not saved["risk"]
    risk = supporting(saved, risk="等回访")
    assert [e["source_id"] for e in risk["evidence"]] == [main[0]["id"], drop[0]["id"]]
    decide(user, before, status=409)
    confirmed = decide(user, saved)
    assert confirmed["provenance"]["risk"] == risk["evidence"]
    assert confirmed["provenance"]["due"] == saved["provenance"]["due"]
    assert not confirmed["pending"]


@pytest.mark.parametrize("reverse", [False, True])
def test_shared_fields_keep_their_own_sources_through_split_and_conflict(paths, tmp_path, reverse):
    with offline(paths) as user:
        card, main, drop = progress_inputs(user, tmp_path)
        both = [(main, 12), (drop, 13)]
        updates = [(main, 14), (drop, 15)]
        if reverse:
            both.reverse()
            updates.reverse()
        for source, day in both:
            propose(user, source, day, "截止日：2026-08-22", "风险：等回访")
        joined = detail(user, card)
        assert joined["pending"] == 1
        old = supporting(joined, due="2026-08-22", risk="等回访")
        assert [e["kind"] for e in old["evidence"]] == ["progress_file", "progress_drop"]
        propose(user, *updates[0], "截止日：2026-08-23")
        split = detail(user, card)
        assert split["pending"] == 3
        assert supporting(split, risk="等回访")["evidence"] == old["evidence"]
        for day, source in [(22, updates[1][0]), (23, updates[0][0])]:
            proof = supporting(split, due=f"2026-08-{day}")["evidence"]
            assert [e["source_id"] for e in proof] == [source[0]["id"]]
        decide(user, joined, status=409)
        propose(user, *updates[1], "截止日：2026-08-23")
        dates = detail(user, card)
        assert dates["pending"] == 2 and dates["due"] == card["due"]
        assert supporting(dates, risk="等回访")["evidence"] == old["evidence"]
        date_proof = supporting(dates, due="2026-08-23")["evidence"]
        assert [e["observed_at"] for e in date_proof] == [
            timestamp("2026-05-14"),
            timestamp("2026-05-15"),
        ]
        propose(user, drop, 16, "风险：场地未定")
        live = detail(user, card)
        assert live["pending"] == 3 and live["due"] == card["due"] and not live["risk"]
        assert origins(supporting(live, risk="等回访")) == [("progress_file", timestamp("2026-05-12"))]
        assert origins(supporting(live, risk="场地未定")) == [
            ("progress_drop", timestamp("2026-05-16"))
        ]
        assert live["changes"][-1]["fields"] == {"risk": "场地未定"}
        assert supporting(live, due="2026-08-23")["evidence"] == date_proof
        decide(user, dates, change=supporting(dates, risk="等回访"), status=409)
    with offline(paths) as user:
        assert detail(user, card) == live
        kept = decide(user, live, "ignore", change=supporting(live, risk="场地未定"))
        picked = decide(user, kept, change=supporting(kept, risk="等回访"))
        assert picked["risk"] == "等回访" and picked["due"] == card["due"] and picked["pending"] == 1
        assert picked["provenance"]["risk"] == old["evidence"][:1]


def test_restatement_changes_only_the_named_field_time(user, tmp_path):
    card, main, drop = progress_inputs(user, tmp_path)
    for source, day in ((main, 12), (drop, 13)):
        propose(user, source, day, "截止日：2026-08-22", "风险：等回访")
    propose(user, main, 14, "截止日：2026-08-22")
    live = detail(user, card)
    assert live["pending"] == 2 and live["due"] == card["due"]
    assert origins(supporting(live, due="2026-08-22")) == [
        ("progress_file", timestamp("2026-05-14")),
        ("progress_drop", timestamp("2026-05-13")),
    ]
    assert origins(supporting(live, risk="等回访")) == [
        ("progress_file", timestamp("2026-05-12")),
        ("progress_drop", timestamp("2026-05-13")),
    ]


def test_late_primary_risk_not_blocked_by_superseded_drop(user, tmp_path):
    card, main, drop = progress_inputs(user, tmp_path)
    propose(user, drop, 13, "截止日：2026-08-22", "风险：等回访")
    propose(user, main, 14, "截止日：2026-08-23")
    propose(user, drop, 15, "截止日：2026-08-23")
    propose(user, drop, 16, "风险：场地未定")
    propose(user, main, 12, "截止日：2026-08-22", "风险：等回访")
    live = detail(user, card)
    assert live["pending"] == 3 and live["due"] == card["due"]
    assert origins(supporting(live, risk="等回访")) == [("progress_file", timestamp("2026-05-12"))]
    assert origins(supporting(live, risk="场地未定")) == [("progress_drop", timestamp("2026-05-16"))]
    assert len(supporting(live, due="2026-08-23")["evidence"]) == 2


@pytest.mark.parametrize("copies", [31, 32, 33, 42])
@pytest.mark.parametrize("reverse", [False, True])
def test_evidence_cap_preserves_an_independent_location(user, tmp_path, copies, reverse):
    card = project(user, due="2026-08-20")
    a, b = tmp_path / "甲", tmp_path / "乙"
    a.mkdir()
    b.mkdir()
    first, second = [grant(user, "progress_drop", path, card["id"]) for path in (a, b)]
    (a / "同名.md").write_text("更新日期：2026-05-12\n风险：等回访")
    for i in range(copies):
        (b / (f"乙{i}.md" if i else "同名.md")).write_text("更新日期：2026-05-13\n风险：等回访")
    for source in (second, first) if reverse else (first, second):
        sync(user, source)
    before = detail(user, card)
    combined = supporting(before, risk="等回访")
    assert len(combined["evidence"]) == 32
    assert {e["source_id"] for e in combined["evidence"]} == {first["id"], second["id"]}
    propose(user, (second, b / "新风险.md"), 14, "风险：场地未定")
    current = detail(user, card)
    assert current["pending"] == 2 and current["due"] == card["due"] and not current["risk"]
    assert origins(supporting(current, risk="等回访")) == [("progress_drop", timestamp("2026-05-12"))]
    assert supporting(current, risk="等回访")["evidence"][0]["source_id"] == first["id"]
    assert supporting(current, risk="场地未定")["evidence"][0]["source_id"] == second["id"]
    decide(user, before, status=409)


def stored_changes(user, card):
    with user.client.app.state.db() as db:
        return [
            Change.model_validate(row, from_attributes=True).model_dump()
            for row in db.scalars(
                select(Proposal).where(Proposal.project_id == card["id"]).order_by(Proposal.id)
            )
        ]


def legacy_pending(user, folder, monkeypatch):
    from app.services import projects

    card, main, drop = progress_inputs(user, folder)
    propose(user, main, 12, "截止日：2026-08-22", "风险：等回访")
    propose(user, drop, 13, "风险：等回访")
    # Reproduce the old write path: narrowing did not coalesce equal groups.
    with monkeypatch.context() as patch:
        patch.setattr(projects, "consolidate", lambda rows: {p.digest: p for p in rows})
        propose(user, main, 14, "截止日：2026-08-23")
    return card, main, drop


@pytest.mark.parametrize("action", ["accept", "edit", "ignore"])
def test_legacy_pending_read_only_until_review_of_combined_evidence(
    paths, tmp_path, monkeypatch, action
):
    with offline(paths) as user:
        card, _, _ = legacy_pending(user, tmp_path, monkeypatch)
        original = stored_changes(user, card)
        assert len(original) == 3 and all(c["state"] == "pending" for c in original)
    with offline(paths) as user:
        fresh = detail(user, card)
        assert fresh["pending"] == len(fresh["changes"]) == 2
        assert call(user, "projects")["projects"][0]["pending"] == 2
        risk = supporting(fresh, risk="等回访")
        assert len(risk["evidence"]) == 2
        patch = {"progress": {"risk": "本人调整"}} if action == "edit" else {}
        for old in original:
            if old["fields"] == risk["fields"]:
                assert (
                    decide(user, fresh, action, change=old, status=409, **patch)["error"]["code"]
                    == "stale_version"
                )
        assert stored_changes(user, card) == original
        assert detail(user, card) == fresh
    with offline(paths) as user:
        assert detail(user, card) == fresh and stored_changes(user, card) == original
        after = decide(user, fresh, action, change=risk, **patch)
        assert after["pending"] == 1 and after["due"] == card["due"]
        assert after["risk"] == {"accept": "等回访", "edit": "本人调整", "ignore": ""}[action]
        assert after["changes"] == [supporting(fresh, due="2026-08-23")]
        assert (
            next(e for e in after["events"] if e["action"] in ("accepted", "edited", "ignored"))[
                "evidence"
            ][:2]
            == risk["evidence"]
        )
        decide(user, fresh, action, change=risk, status=409, **patch)
    with offline(paths) as user:
        assert detail(user, card) == after


def test_legacy_group_becomes_stale_if_an_origin_changes(user, tmp_path, monkeypatch):
    card, _, drop = legacy_pending(user, tmp_path, monkeypatch)
    old = detail(user, card)
    risk = supporting(old, risk="等回访")
    propose(user, drop, 16, "风险：场地未定")
    decide(user, old, change=risk, status=409)
    actual = detail(user, card)
    assert actual["risk"] == "" and actual["pending"] == 3
    assert origins(supporting(actual, risk="等回访")) == [("progress_file", timestamp("2026-05-12"))]
    assert origins(supporting(actual, risk="场地未定")) == [("progress_drop", timestamp("2026-05-16"))]


def test_legacy_live_count_agrees_with_projects_without_rewriting_frozen_issues(
    paths, tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from test_phone_continuity import endpoints
    from test_reading_devices import approve_migrated, scanned, send

    from app.models.briefs import Issue
    from app.models.library import now_ms
    from app.services.briefs import boundary

    cutoff = boundary(now_ms() + 60_000, following=True)
    with endpoints(paths, SimpleNamespace(now=cutoff + 1), monkeypatch) as user:
        phone = scanned(user)
        approve_migrated(user, phone)
        card, _, _ = legacy_pending(user, tmp_path, monkeypatch)
        with user.state.db() as db:
            owner = db.scalar(select(Proposal.owner_id).where(Proposal.project_id == card["id"]))
            db.add(Issue(owner_id=owner, cutoff=cutoff, created_at=cutoff, pending=3, incomplete=0))
            db.commit()
        current = detail(user, card)
        assert (
            call(user, "briefs")["pending"] == send(user, phone)["pending"] == current["pending"] == 2
        )
        decide(user, current, "ignore", change=supporting(current, risk="等回访"))
        assert call(user, "briefs")["pending"] == send(user, phone)["pending"] == 1
        assert call(user, "briefs", cutoff=cutoff)["pending"] == 3
        assert send(user, phone, cutoff=cutoff)["pending"] == 3


def test_editing_a_date_does_not_attribute_a_new_human_risk_to_the_file(user, tmp_path):
    card, main, _ = progress_inputs(user, tmp_path)
    propose(user, main, 12, "截止日：2026-08-22")
    edited = decide(
        user, detail(user, card), "edit", progress={"due": "2026-08-23", "risk": "本人补充"}
    )
    assert [e["kind"] for e in edited["provenance"]["due"]] == ["progress_file", "manual"]
    assert [e["kind"] for e in edited["provenance"]["risk"]] == ["manual"]
