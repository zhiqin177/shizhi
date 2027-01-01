"""Settings grouping uses disposable grants, a frozen clock and the real local API."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from library_support import call, grant, wait, write_export
from test_app_discovery import turns
from test_app_profiles import ROOT, add
from test_collection import MANUAL, THREE, at, change, fixed, isolated, run_count
from test_project_folder import desktop
from test_project_index import code, pick
from test_tool_access import apply, prepare

from app.api import project_folder
from app.core.config import OWNER
from app.core.errors import AppError
from app.repositories.owned import writing
from app.schemas.source_schedules import ScheduleGroup
from app.services import source_schedules

PATH = "settings/source-schedules"
WORK = "reading/project-index/daily"
STAMP = at("2026-12-31T22:39")


@pytest.fixture
def t(paths):
    with isolated(paths, SimpleNamespace(now=STAMP)) as client:
        yield client


def question(t, folder, i=0):
    file = write_export(folder / f"fiction-{i}.json", turns(f"虚构项目第{i}个数据点如何抽样？"))
    return grant(t, "orca_export", file)


def desired(row, plan=THREE, **more):
    return {"id": row["id"], "version": row["version"], "schedule": plan, **more}


def request(*items, category="questions"):
    return dict(
        schema_version="source.schedules.v1", confirm=True, category=category, items=list(items)
    )


def save(t, *items, status=200, category="questions"):
    return call(t, PATH, "POST", status, **request(*items, category=category))


def profile(t, tmp_path, index):
    path = write_export(tmp_path / f"tool-{index}.json", turns())
    tool = add(t, name=f"虚构应用{index}")
    tool = apply(t, tool, "grant", location=str(path))
    return apply(t, tool, "start")


def preview(t, tool, plan=THREE):
    saved = prepare(t, tool, "schedule", schedule=plan)
    proof = {k: saved[k] for k in ("profile_id", "version", "preview_id")}
    return dict(id=tool["source_id"], version=tool["source_version"], schedule=plan, proof=proof)


def test_six_sources_share_clock_and_keep_separate_jobs_after_restart(paths, tmp_path):
    clock = SimpleNamespace(now=STAMP)
    with isolated(paths, clock) as t:
        original = [question(t, tmp_path, i) for i in range(6)]
        daily = tmp_path / "news"
        daily.mkdir()
        other = grant(t, "grok_folder", daily)
        plan = fixed("08:00")
        reply = save(t, *(desired(r, plan) for r in original))
        due = at("2027-01-01T08:00")
        assert reply == {
            "schema_version": "source.schedules.v1",
            "category": "questions",
            "items": [
                {
                    "id": r["id"],
                    "version": r["version"] + 1,
                    "schedule": plan,
                    "profile_version": None,
                    "next_collection_at": due,
                }
                for r in original
            ],
        }
        assert run_count(t) == 0
    with isolated(paths, clock) as t:
        rows = {s["id"]: s for s in call(t, "sources")}
        assert rows[other["id"]] == other
        assert all(rows[r["id"]]["schedule"] == plan for r in original)
        t.now = due
        t.state.scheduler.check_due()
        jobs = [r["recent"] for r in call(t, "sources") if r["recent"]]
        assert {job["source_id"] for job in jobs} == {r["id"] for r in original}
        assert all(wait(t, job)["state"] == "done" for job in jobs)
        t.state.scheduler.check_due()
        assert run_count(t) == 6
        after = call(t, "sources")
        assert next(r for r in after if r["id"] == other["id"]) == other
        save(t, *(desired(r, MANUAL) for r in after if r["id"] != other["id"]))
        t.now = at("2027-01-02T08:00")
        t.state.scheduler.check_due()
        assert run_count(t) == 6
        assert all(r["enabled"] and not r["automatic"] for r in call(t, "sources"))


def test_mixed_timing_unmodified_anchor_and_individual_restore(t, tmp_path):
    original = question(t, tmp_path, 1)
    second = change(t, question(t, tmp_path, 2), enabled=True, schedule=THREE)
    third = change(t, question(t, tmp_path, 3), enabled=True, schedule=fixed("11:15"))
    t.now += 60_000
    rows = [original, second, third]
    saved = save(t, *(desired(r) for r in rows))["items"]
    assert [r["version"] for r in saved] == [2, 2, 3]
    assert saved[1]["next_collection_at"] == second["next_collection_at"]
    assert saved[0]["next_collection_at"] == saved[2]["next_collection_at"] == t.now + 10_800_000
    restore = [desired(r, old["schedule"] or MANUAL) for old, r in zip(rows, saved, strict=True)]
    stored = save(t, *restore)["items"]
    assert [r["schedule"] for r in stored] == [MANUAL, THREE, fixed("11:15")]
    assert [r["version"] for r in stored] == [3, 2, 4]


@pytest.mark.parametrize("failure", ["version", "paused", "category", "busy", "not_found", "session"])
def test_unusable_grant_rolls_back_every_source(t, tmp_path, monkeypatch, failure):
    first = question(t, tmp_path)
    second = question(t, tmp_path, 1)
    item = desired(second)
    status = 409
    if failure == "version":
        item["version"] += 1
    elif failure == "not_found":
        item["id"] = "c" * 32
        status = 404
    elif failure == "paused":
        item = desired(change(t, second, enabled=False))
    elif failure == "category":
        folder = tmp_path / "reports"
        folder.mkdir()
        item = desired(grant(t, "reports", folder))
    elif failure == "session":
        check = project_folder.recheck_owner
        seen = []

        def expire(*args):
            if seen:
                raise AppError("login_required", "请登录", 401)
            seen.append(True)
            return check(*args)

        monkeypatch.setattr(project_folder, "recheck_owner", expire)
        status = 401
    else:
        with writing(t.state.db) as db:
            t.state.scheduler.prepare(db, OWNER, second["id"], second["version"])
    before = call(t, "sources")
    save(t, desired(first), item, status=status)
    assert call(t, "sources") == before


def test_two_profile_grants_require_distinct_confirmed_previews_and_both_versions(t, tmp_path):
    plain = question(t, tmp_path)
    first, second = profile(t, tmp_path, 1), profile(t, tmp_path, 2)
    a, b = preview(t, first), preview(t, second)
    previous = call(t, "sources")
    tools = call(t, ROOT)
    for change_to_b in [
        {"proof": None},
        {"proof": a["proof"]},
        {"proof": {**b["proof"], "preview_id": None}},
        {"proof": {**b["proof"], "preview_id": "0" * 64}},
        {"schedule": fixed("18:15")},
    ]:
        save(t, desired(plain), a, b | change_to_b, status=409)
        assert call(t, "sources") == previous and call(t, ROOT) == tools
    reply = save(t, desired(plain), a, b)
    assert [r["profile_version"] for r in reply["items"]] == [
        None,
        first["version"] + 1,
        second["version"] + 1,
    ]
    assert all(
        row["enabled"] and row["automatic"] and row["schedule"] == THREE for row in call(t, "sources")
    )
    assert all(
        item["readable"] and item["collecting"] and item["schedule"] == THREE for item in call(t, ROOT)
    )
    assert not run_count(t)
    same = reply["items"][1]
    proof = dict(profile_id=first["id"], version=first["version"], preview_id=None)
    manual = desired(reply["items"][0], MANUAL)
    save(t, manual, desired(same, proof=proof), status=409)
    proof["version"] += 1
    assert save(t, manual, desired(same, proof=proof))["items"][1] == same


@pytest.mark.parametrize("operation", ["pause", "revoke"])
def test_preview_never_reactivates_a_tool(t, tmp_path, operation):
    a = question(t, tmp_path)
    tool = profile(t, tmp_path, 1)
    item = preview(t, tool)
    apply(t, tool, operation)
    original = call(t, "sources")
    save(t, desired(a), item, status=409)
    item["version"] = next(r["version"] for r in original if r["id"] == item["id"])
    save(t, desired(a), item, status=409)
    assert call(t, "sources") == original
    assert not run_count(t)


def test_reject_bad_scope_headers_foreign_and_inexact_intent(t, tmp_path):
    row = question(t, tmp_path)
    first = desired(row)
    valid = request(first)
    for extra in [
        {"schema_version": "source.schedules.v2"},
        {"confirm": 1},
        {"confirm": False},
        {"category": "projects"},
        {"items": []},
        {"items": [first, first]},
        {"items": [first | {"enabled": True}]},
        {"items": [first | {"version": True}]},
        {"items": [first | {"schedule": None}]},
        {"owner_id": "another"},
    ]:
        call(t, PATH, "POST", 422, **(valid | extra))
    call(t, PATH + "?owner_id=another", "POST", 422, **valid)
    with pytest.raises(AppError, match="not_found"), writing(t.state.db) as db:
        source_schedules.save(db, "someone-else", ScheduleGroup.model_validate(valid), t.now)
    assert call(t, "sources") == [row]


def test_exactly_one_of_two_stale_edits_commits(t, tmp_path):
    rows = [question(t, tmp_path, i) for i in range(2)]

    def attempt(plan):
        data = request(*(desired(r, plan) for r in rows))
        return t.client.post("/api/v1/" + PATH, json=data).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, [THREE, fixed("08:00")])) == [200, 409]
    first, second = call(t, "sources")
    assert first["schedule"] == second["schedule"]
    assert first["version"] == second["version"] == 2


def test_workspaces_are_one_atomic_desktop_only_plan_with_cancel_after_commit(
    paths, tmp_path, monkeypatch
):
    with desktop(paths, clock=lambda: STAMP) as t:
        roots = []
        for i in range(2):
            folder = tmp_path / f"fiction-{i}"
            code(folder)
            roots.append(pick(t, monkeypatch, folder, automatic=bool(i)))
        before = call(t, WORK)
        payload = dict(schema_version="project.schedules.v1", confirm=True)
        a, b = (dict(id=r["id"], version=r["version"], at="11:20") for r in roots)
        with patch.object(t.state.project_checks, "cancel") as cancel:
            for invalid in [
                [a, a],
                [a, b | {"at": " 09:30"}],
                [a, b | {"at": "24:00"}],
                [a, b | {"path": "new"}],
            ]:
                call(t, WORK + "/group", "POST", 422, **payload, items=invalid)
            call(t, WORK + "/group", "POST", 409, **payload, items=[a, b | {"version": 4}])
            assert call(t, WORK) == before
            cancel.assert_not_called()
            after = call(t, WORK + "/group", "POST", **payload, items=[a, b])
            assert cancel.call_count == 2
            assert {r["next_check"] for r in after["roots"]} == {at("2027-01-01T11:20")}
            assert all(
                r["mode"] == "daily" and r["version"] == 2 and r["pending_count"] == 1
                for r in after["roots"]
            )
            assert call(t, WORK) == after
            undo = [a | dict(version=2, at=None), b | dict(version=2, at="interval")]
            restored = call(t, WORK + "/group", "POST", **payload, items=undo)
            assert {r["mode"] for r in restored["roots"]} == {"manual", "interval"}
            assert not call(t, "projects")["projects"]


@pytest.mark.parametrize("path", [PATH, WORK + "/group"])
def test_signed_out_clients_cannot_apply_group_plans(context, path):
    call(context, path, "POST", 401)


@pytest.mark.parametrize("path", [PATH, WORK + "/group"])
def test_demo_clients_cannot_apply_group_plans(paths, path):
    with isolated(paths, SimpleNamespace(now=STAMP), demo=True) as t:
        call(t, path, "POST", 403)
