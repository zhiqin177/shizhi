"""One confirmed import is not a recurring grant. Only fictional installations and files."""

import pytest
from library_support import call, consent, grant, launch, wait, write_export
from test_app_discovery import allow, choice, connect, install, sandbox, signed, turns, write_history
from test_native_deliveries import NINE, direct, fixture_blob
from test_research import make_orca

from app.core.errors import AppError
from app.tools import conversations, histories, installed

MANUAL = {"mode": "manual"}


def native(key):
    return {"app": key, "mode": "native", "schedule": MANUAL}


def once(t, view, *choices, status=201):
    return call(
        t, "discovery/connect", "POST", status, run_once=True, choices=list(choices), **consent(view)
    )


def test_once_for_all_native_sources_is_manual_even_after_restart(paths, tmp_path, monkeypatch):
    apps = tmp_path / "apps"
    for a in [
        "Claude Code",
        "Codex",
        "DeepSeek Harness",
        "Gemini CLI",
        "Grok Bot",
        "Orca",
        "WorkBuddy",
        "千问工作台",
    ]:
        install(apps, a)
    for key in ["codex", "claude", "deepseek", "workbuddy", "gemini", "qwen"]:
        write_history(tmp_path / (key + "_history"), key)
    grok = tmp_path / "fake_daily"
    grok.mkdir()
    fixture_blob(grok, "daily", {"entries": [direct("普通聊天", id="other"), direct()]})
    orca = make_orca(tmp_path / "fake_db.sqlite")
    seen = []

    def his(k):
        seen.append(k)
        return tmp_path / k

    def local(k):
        seen.append(k)
        return {"orca": orca, "grok": grok}[k]

    monkeypatch.setattr(histories, "location", his)
    monkeypatch.setattr(conversations, "local_location", local)
    monkeypatch.setattr(conversations, "require_orca_index", lambda: False)

    def scanner(_):
        return installed.scan([apps], [])

    with signed(sandbox(paths, scanner)) as t:
        monkeypatch.setattr(t.state.scheduler, "clock", lambda: NINE)
        v = allow(t)
        keys = [a["key"] for a in v["apps"]]
        assert len(keys) == 8 and set(keys) == set(installed.DIRECT) and not seen
        assert connect(t, *keys, automatic=False, status=422)["error"]["code"] == "invalid_choice"
        assert not call(t, "sources") and not seen
        choices = [dict(app=k, mode="native", schedule={"mode": "manual"}) for k in keys]
        initial = once(t, v, *choices)
        rows = initial["sources"]
        assert [r["app_key"] for r in rows] == keys
        assert len({r["id"] for r in rows}) == len({r["recent"]["id"] for r in rows}) == 8
        for row in rows:
            assert row["enabled"] and not row["automatic"]
            assert row["schedule"] == MANUAL and row["next_collection_at"] is None
            assert row["recent"]["source_id"] == row["id"]
            assert wait(t, row["recent"])["state"] == "done"
        once(t, v, *choices, status=409)
        assert call(t, "workspace").get("first_use") is None
        assert len(seen) == 8 and len(set(seen)) == 8
        assert call(t, "library", source="grok_daily")["total"] == 1
        assert not call(t, "projects")["projects"]
        assert "普通聊天" not in str(call(t, "library"))
        assert len(call(t, "sources")) == 8
        count = call(t, "library")["total"]
        assert count > 0
    with signed(sandbox(paths, scanner)) as t:
        t.state.scheduler.check_due()
        current = call(t, "sources")
        assert {s["recent"]["id"] for s in current} == {s["recent"]["id"] for s in rows}
        assert len(seen) == 8 and call(t, "library")["total"] == count
        assert all(
            not row["automatic"] and row["next_collection_at"] is None for row in call(t, "sources")
        )


def test_skip_survives_restart_and_manual_import_needs_no_scan(paths, tmp_path):
    def never(_):
        pytest.fail("unexpected installation scan")

    with signed(sandbox(paths, never)) as t:
        assert call(t, "workspace")["first_use"]
        view = call(t, "discovery")
        assert not view["scan_enabled"] and not view["apps"]
        call(t, "discovery", "PATCH", **consent(view))
    with signed(sandbox(paths, never)) as t:
        assert "first_use" not in call(t, "workspace")
        path = write_export(tmp_path / "export.json", turns())
        view = call(t, "discovery")
        row = once(t, view, choice(path, "other", name="浏览器导出", schedule=MANUAL))["sources"][0]
        assert wait(t, row["recent"])["stats"]["added"] == 1
        assert not row["automatic"] and not call(t, "discovery")["scan_enabled"]


def test_unhandled_prompt_does_not_interrupt_existing_library(paths, tmp_path):
    with signed(sandbox(paths, lambda _: ({}, False))) as t:
        assert call(t, "workspace")["first_use"]
        grant(t, "reports", tmp_path, automatic=False)
        assert "first_use" not in call(t, "workspace")
        assert "discovery_prompt" in call(t, "workspace")


@pytest.mark.parametrize("silent", [False, True])
def test_batch_validation_and_capacity_error_cannot_partially_grant(paths, monkeypatch, silent):
    with signed(sandbox(paths, lambda _: ({"claude": "Claude Code", "codex": "Codex"}, False))) as t:
        view = allow(t)
        once(t, view, native("claude"), native("unknown"), status=422)
        prepare = t.state.scheduler.prepare
        attempts = []

        def full(*args, **kwargs):
            attempts.append(True)
            if len(attempts) == 2:
                if silent:
                    return None
                raise AppError("busy", "虚构队列已满", 503)
            return prepare(*args, **kwargs)

        monkeypatch.setattr(t.state.scheduler, "prepare", full)
        monkeypatch.setattr(t.state.scheduler, "dispatch", lambda *_: pytest.fail("ran before commit"))
        once(t, view, native("codex"), native("claude"), status=503)
        assert len(attempts) == 2 and call(t, "sources") == []
        assert call(t, "discovery") == view


@pytest.mark.parametrize(
    "body",
    [
        {"automatic": True, "choices": [{"app": "codex", "mode": "native"}]},
        {"automatic": False, "choices": [native("codex")]},
        {
            "choices": [
                native("grok"),
                {**native("codex"), "schedule": {"mode": "interval", "hours": 1}},
            ]
        },
        {"choices": [native("codex")], "run_once": "true"},
        {"choices": [native("codex")], "confirm": False},
    ],
)
def test_one_time_never_overrides_frequency_or_consent(paths, body):
    with signed(sandbox(paths, lambda _: ({"codex": "Codex", "grok": "Grok Bot"}, False))) as t:
        view = allow(t)
        data = {**consent(view), "run_once": True, **body}
        call(t, "discovery/connect", "POST", 422, **data)
        assert not call(t, "sources")


def test_stale_or_disabled_inventory_cannot_start_one_time_collection(paths):
    with signed(sandbox(paths, lambda _: ({"codex": "Codex"}, False))) as t:
        old = allow(t)
        off = call(
            t, "discovery/scan", "PUT", enabled=False, locations=old["scan_locations"], **consent(old)
        )
        once(t, old, native("codex"), status=409)
        once(t, off, native("codex"), status=409)
        assert call(t, "sources") == []


def test_retry_only_failed_source_and_preserve_paused_grant(paths, tmp_path, monkeypatch):
    monkeypatch.setattr(histories, "location", lambda key: tmp_path / key)
    write_history(tmp_path / "codex_history", "codex")
    with signed(
        sandbox(
            paths, lambda _: ({"codex": "Codex", "claude": "Claude Code", "qwen": "千问工作台"}, False)
        )
    ) as t:
        view = allow(t)
        previous = call(t, "discovery/connect", "POST", 201, choices=[native("qwen")], **consent(view))[
            "sources"
        ][0]
        paused = call(
            t, "sources/" + previous["id"], "PATCH", enabled=False, automatic=False, **consent(previous)
        )
        active = call(t, "discovery")
        once(t, active, native("codex"), native("qwen"), status=409)
        good, bad = once(t, active, native("codex"), native("claude"))["sources"]
        assert wait(t, good["recent"])["state"] == "done"
        failure = wait(t, bad["recent"])
        assert failure["state"] == "failed" and "missing_history" in failure["stats"]["issues"]
        write_history(tmp_path / "claude_history", "claude")
        retried = wait(t, launch(t, bad))
        assert retried["state"] == "done"
        by_id = {s["id"]: s for s in call(t, "sources")}
        assert by_id[bad["id"]]["recent"]["id"] == retried["id"] != failure["id"]
        assert by_id[good["id"]]["recent"]["id"] == good["recent"]["id"]
        assert by_id[paused["id"]] == paused


def test_schedule_requires_a_separate_source_decision(paths, tmp_path, monkeypatch):
    def no_daily(*_):
        pytest.fail("unexpected scheduled read")

    monkeypatch.setattr(conversations, "local_location", no_daily)
    with signed(sandbox(paths, lambda _: ({}, False))) as t:
        scheduler = t.state.scheduler
        monkeypatch.setattr(scheduler, "clock", lambda: NINE)
        row = call(t, "sources", "POST", 201, kind="grok_daily", schedule=MANUAL, confirm=True)
        assert not row["automatic"] and row["next_collection_at"] is None
        scheduler.check_due()
        assert not call(t, "sources")[0]["recent"]
        recurring = call(
            t,
            "sources/" + row["id"],
            "PATCH",
            enabled=True,
            confirm=True,
            version=row["version"],
            schedule={"mode": "interval", "hours": 2},
        )
        assert recurring["automatic"] and recurring["next_collection_at"] > NINE
        folder = tmp_path / "访谈导出"
        (folder / "子文件夹").mkdir(parents=True)
        (folder / "原始报告.md").write_text("# 虚构访谈记录\n有效的资料正文")
        (folder / "子文件夹" / "未授权.md").write_text("# 更深一层\n不在范围")
        view = call(t, "discovery")
        selected = choice(folder, "other", name="专用文件夹", schedule=MANUAL)
        added = once(t, view, selected)["sources"][0]
        job = wait(t, added["recent"])
        assert job["state"] == "done" and job["stats"]["added"] == 1
        assert "更深一层" not in str(call(t, "library"))
        current = {x["id"]: x for x in call(t, "sources")}
        assert current[row["id"]] == recurring
        assert (
            not current[added["id"]]["automatic"] and current[added["id"]]["next_collection_at"] is None
        )
        # An explicit switch to manual before the slot must prevent future runs.
        call(t, "sources/" + row["id"], "PATCH", enabled=True, schedule=MANUAL, **consent(recurring))
        monkeypatch.setattr(scheduler, "clock", lambda: NINE + 86_400_000)
        scheduler.check_due()
        current = {x["id"]: x for x in call(t, "sources")}
        assert current[row["id"]]["recent"] is None
        assert current[added["id"]]["recent"]["id"] == job["id"]


def test_only_scheduled_inventory_is_refreshed_after_skip(paths):
    visits = []

    def scan(positions):
        visits.append(positions)
        return ({"web": "虚构网页工具"}, True)

    with signed(sandbox(paths, scan)) as t:
        view = call(
            t, "discovery/scan", "PUT", enabled=True, locations=["personal"], confirm=True, version=1
        )
        assert view["partial"] and all(not a["native"] for a in view["apps"])
        assert len(visits) == 1 and call(t, "workspace")["first_use"]
        call(t, "discovery", "PATCH", **consent(view))
        assert call(t, "sources") == []
    with signed(sandbox(paths, scan)) as t:
        assert visits == [("personal",), ("personal",)]
        assert "first_use" not in call(t, "workspace") and not call(t, "sources")
        view = call(t, "discovery")
        call(t, "discovery/scan", "PUT", enabled=False, locations=["personal"], **consent(view))
    with signed(sandbox(paths, scan)) as t:
        assert len(visits) == 2 and not call(t, "discovery")["scan_enabled"]
