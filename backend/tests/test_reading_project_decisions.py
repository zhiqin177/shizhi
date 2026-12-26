"""P3. Keep following, owner status, progress and deadlines independent."""

import pytest
from conftest import PREFIX
from library_support import call, consent, project
from test_progress import decide, detail, progress_inputs, propose, update
from test_reading_index import PROJ, timeline
from test_research_replay import offline


def submit(t, page, action, scope=None, index=0, code=200, **kwargs):
    card = page["project"]
    data = dict(**consent(card), action=action)
    if scope:
        data.update(scope=scope, scope_version=page["scope_versions"][scope])
    if action in ("accept", "edit", "ignore"):
        data["change_id"] = page["changes"][index]["id"]
    data.update(kwargs)
    response = t.client.post(f"{PREFIX}{PROJ}/{card['id']}/decision", json=data)
    assert response.status_code == code, response.text[:300]
    body = response.json()
    if code >= 400:
        assert set(body) == {"error"} and set(body["error"]) == {"code", "message"}
    return body


def test_date_then_finish_then_progress_and_explicit_clear(paths, tmp_path):
    with offline(paths) as t:
        p, main, _ = progress_inputs(t, tmp_path)
        propose(t, main, 12, "阶段：试读", "下一步：回访", "期限：2026-08-29")
        page = timeline(t, p)
        first = submit(t, page, "accept", "due")
        assert first["project"]["due"] == "2026-08-29" and not first["project"]["stage"]
        assert first["changes"][0]["fields"] == {"stage": "试读", "next_step": "回访"}
        submit(t, page, "ignore", "progress", code=409)
        done = submit(t, first, "status", status="finished")
        assert done["project"]["following"] and done["project"]["state"] == "completed"
        assert all(not s["enabled"] for s in call(t, "sources"))
        decide(t, detail(t, p), status=409)
        checked = submit(t, done, "accept", "progress")
        c = checked["project"]
        assert c["recorded_status"] == "finished" and c["bucket"] is None
        assert c["stage"] == "试读" and c["next_step"] == "回访" and c["due"] == "2026-08-29"
        assert not checked["changes"]
        saved = submit(t, checked, "record", "due", progress={"due": None})
    with offline(paths) as t:
        assert timeline(t, p) == saved
        card = call(t, PROJ)["projects"][0]
        assert card == saved["project"] and card["due"] is None and card["state"] == "completed"
        assert [e["action"] for e in saved["events"]][:4] == [
            "due_recorded",
            "progress_accepted",
            "status_finished",
            "due_accepted",
        ]
        assert card["provenance"]["due"][0]["kind"] == "manual"
        assert card["provenance"]["stage"][0]["kind"] == "progress_file"


@pytest.mark.parametrize("status", ["working", "settled", "finished"])
def test_follow_is_not_status_and_does_not_regrant(user, tmp_path, status):
    p, _, _ = progress_inputs(user, tmp_path)
    page = timeline(user, p)
    assert page["project"]["recorded_status"] is None
    current = submit(user, page, "status", status=status)
    submit(user, page, "follow", following=False, code=409)
    stopped = submit(user, current, "follow", following=False)
    assert not stopped["project"]["following"] and not stopped["project"]["bucket"]
    assert not any(s["enabled"] for s in call(user, "sources"))
    submit(user, stopped, "status", status="working", code=409)
    submit(user, stopped, "record", "due", progress={"due": None}, code=409)
    resumed = submit(user, stopped, "follow", following=True)
    card = resumed["project"]
    assert card["following"] and card["recorded_status"] == status
    assert card["due"] == p["due"] and card["stage"] == p["stage"]
    assert (card["bucket"] is None) == (status == "finished")
    assert all(not s["enabled"] and not s["automatic"] for s in call(user, "sources"))
    if status == "finished":
        now = submit(user, resumed, "status", status="working")
        assert now["project"]["state"] == "active"
        assert all(not s["enabled"] for s in call(user, "sources"))


def test_candidate_and_legacy_decisions(user):
    p = project(user, follow=False)
    page = timeline(user, p)
    assert not page["project"]["following"]
    submit(user, page, "status", status="finished", code=409)
    after = submit(user, page, "follow", following=True)
    assert after["project"]["recorded_status"] is None and after["project"]["following"]
    marked = update(user, after["project"], state="completed")
    assert timeline(user, p)["project"]["recorded_status"] == "finished"
    resumed = update(user, marked, state="active")
    assert timeline(user, resumed)["project"]["recorded_status"] is None


@pytest.mark.parametrize("target", ["progress", "due"])
@pytest.mark.parametrize("action", ["accept", "ignore", "edit"])
def test_mixed_suggestion_preserves_other_fields(user, tmp_path, target, action):
    p, main, _ = progress_inputs(user, tmp_path)
    propose(user, main, 12, "阶段：试读", "下一步：回访", "截止日：2026-08-29")
    before = timeline(user, p)
    args = {}
    if action == "edit":
        args["progress"] = {"stage": "改稿"} if target == "progress" else {"due": None}
    out = submit(user, before, action, target, **args)
    [change] = out["changes"]
    assert change["evidence"] == before["changes"][0]["evidence"]
    card = out["project"]
    if target == "progress":
        assert card["due"] == p["due"]
        left = {"due": "2026-08-29"}
        if action == "edit":
            left["next_step"] = "回访"
        assert change["fields"] == left
        assert card["stage"] == {"accept": "试读", "ignore": "", "edit": "改稿"}[action]
    else:
        assert change["fields"] == {"stage": "试读", "next_step": "回访"}
        assert not card["stage"] and not card["next_step"]
        assert card["due"] == {"accept": "2026-08-29", "ignore": p["due"], "edit": None}[action]
    assert card["pending"] == 1 and out == timeline(user, p)


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("action", ["accept", "ignore", "edit", "record"])
def test_late_conflict_blocks_stale_page(user, tmp_path, action, reverse):
    p, a, b = progress_inputs(user, tmp_path)
    x, y = (a, b) if reverse else (b, a)
    propose(user, x, 12, "截止日：2026-08-29", "阶段：复核")
    before = timeline(user, p)
    propose(user, y, 13, "期限：待定")
    now = timeline(user, p)
    assert now["project"]["version"] == before["project"]["version"]
    args = {"progress": {"due": "2026-08-30"}} if action in ("edit", "record") else {}
    submit(user, before, action, "due", code=409, **args)
    assert timeline(user, p) == now
    after = submit(user, now, action, "due", **args)
    expected = {
        "ignore": p["due"],
        "edit": "2026-08-30",
        "record": "2026-08-30",
        "accept": now["changes"][0]["fields"]["due"],
    }
    assert after["project"]["stage"] == "" and after["project"]["due"] == expected[action]


def test_reject_wrong_scope_replay_and_extra_fields(user, tmp_path):
    p, main, _ = progress_inputs(user, tmp_path)
    propose(user, main, 12, "阶段：试读")
    page = timeline(user, p)
    submit(user, page, "accept", "due", code=409)
    submit(user, page, "record", "due", progress={"stage": "试读"}, code=422)
    submit(user, page, "edit", "progress", progress={"risk": "缺原文"}, code=409)
    submit(user, page, "status", status="finished", confirm=1, code=422)
    submit(user, page, "follow", following=1, code=422)
    submit(user, page, "status", status="working", progress={"due": None}, code=422)
    submit(user, page, "record", "due", progress={}, code=422)
    submit(user, page, "record", "due", progress={"due": "2026-02-29"}, code=422)
    submit(user, page, "accept", "progress", scope_version="0" * 64, code=409)
    other = project(user, name="另一个项目")
    submit(user, page, "accept", "progress", change_id=other["id"], code=409)
    assert timeline(user, p) == page and not user.calls and not user.accounts.calls


def test_scope_versions_isolate_unrelated_proposals_and_projects(user, tmp_path):
    p, main, drop = progress_inputs(user, tmp_path)
    propose(user, main, 12, "阶段：复核")
    initial = timeline(user, p)
    propose(user, drop, 13, "期限：待定")
    second = timeline(user, p)
    assert second["scope_versions"]["progress"] == initial["scope_versions"]["progress"]
    assert second["scope_versions"]["due"] != initial["scope_versions"]["due"]
    submit(user, initial, "record", "due", progress={"due": None}, code=409)
    other = tmp_path / "另一个项目"
    other.mkdir()
    q, other_main, _ = progress_inputs(user, other)
    propose(user, other_main, 12, "阶段：复核")
    peer = timeline(user, q)
    submit(user, initial, "accept", "progress", change_id=peer["changes"][0]["id"], code=409)
    submit(
        user, initial, "accept", "progress", scope_version=peer["scope_versions"]["progress"], code=409
    )
    assert timeline(user, q) == peer
    result = submit(user, initial, "accept", "progress")
    assert result["project"]["stage"] == "复核" and result["project"]["due"] == p["due"]
    assert result["changes"][0]["fields"] == {"due": None}


def test_narrowed_suggestion_merges_with_pending_evidence(user, tmp_path):
    p, main, drop = progress_inputs(user, tmp_path)
    propose(user, main, 12, "阶段：复核", "期限：2026-08-29")
    propose(user, drop, 13, "期限：2026-08-29")
    page = submit(user, timeline(user, p), "ignore", "progress")
    [change] = page["changes"]
    assert change["fields"] == {"due": "2026-08-29"} and len(change["evidence"]) == 2
    assert page["project"]["pending"] == 1
    updated = submit(user, page, "accept", "due")
    assert updated["project"]["provenance"]["due"] == change["evidence"]
    assert not updated["changes"] and not updated["project"]["stage"]


def test_owner_record_survives_later_pages_and_intro_edits(user):
    from test_reading_index import describe

    p = project(user)
    first = submit(user, timeline(user, p), "status", status="settled")
    assert describe(user, first["project"])["recorded_status"] == "settled"
    c = first["project"]
    for i in range(103):
        c = update(user, c, progress={"stage": f"核对 {i}"})
    page = timeline(user, p, limit=2)
    assert len(page["events"]) == 2
    assert page["project"]["recorded_status"] == "settled"
    assert call(user, PROJ)["projects"][0] == page["project"]


def test_manual_progress_alone_rejects_mixed_values_and_bad_text(user):
    p = project(user, due="2026-12-29", stage="旧值")
    page = timeline(user, p)
    submit(user, page, "record", "progress", progress={"stage": "新阶段", "due": None}, code=422)
    submit(user, page, "record", "progress", progress={"stage": "分\n段"}, code=422)
    assert timeline(user, p) == page
    out = submit(user, page, "record", "progress", progress={"stage": "新阶段"})
    assert out["project"]["due"] == p["due"] and out["project"]["stage"] == "新阶段"
