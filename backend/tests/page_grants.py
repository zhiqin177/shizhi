"""Synthetic API snapshots for the source, model and preference page checks."""

from unittest.mock import Mock

from conftest import preview, save
from library_support import call, consent, wait, write_export
from page_support import save_case
from test_app_discovery import choice, connect, sandbox, signed, turns
from test_grant_continuity import run as run
from test_preferences import save as choose
from test_preferences import toggle
from test_scan_permission import permit

from app.services.agent import PREVIEW_TTL_MS


def test_discovery_pages(paths, tmp_path):
    scan = Mock(return_value=({"codex": "Codex", "kimi": "Kimi"}, False))
    with signed(sandbox(paths, scan)) as t:
        discovered = permit(t, 1, ["system", "personal"])
        samples = {
            "workspace": call(t, "workspace"),
            "discovered": discovered,
            "projects": call(t, "projects"),
            "unconnected": call(t, "sources"),
        }
        scan.side_effect = PermissionError
        samples["narrowed"] = permit(t, 2, ["personal"])
        samples["home"] = call(t, "workspace")
        scan.side_effect = None
        permit(t, 3, ["system", "personal"])
        for version, app in enumerate(("kimi", "kimi", "codex"), 4):
            path = write_export(tmp_path / f"资料{version}.json", turns())
            row = connect(t, choice(path, app), version=version, automatic=False)["sources"][0]
            assert wait(t, row["recent"])["state"] == "done"
            if version == 5:
                call(t, "sources/" + row["id"], "PATCH", enabled=False, **consent(row))
                samples["restored"] = call(t, "discovery")
                samples["files2"] = call(t, "sources")
        samples["off"] = permit(t, 7, ["system", "personal"], False)
        samples["files3"] = call(t, "sources")
        save_case("discovery", samples)


def test_grant_and_preference_pages(user, run, monkeypatch):
    active = choose(user, prefer=["音频字幕"], reduce=["图像处理"], days=0)
    paused = toggle(user, True)
    cleared = call(user, "preferences", "DELETE", **consent(paused))
    cases = {
        "workspace": call(user, "workspace"),
        "active": active,
        "paused": paused,
        "cleared": cleared,
        "materials": call(user, "materials"),
        "settings": call(user, "settings"),
    }

    def fetch(job):
        return call(user, "jobs/" + job["id"])

    initial = run.create("jobs")
    cases["waiting"] = fetch(initial)
    cases["history"] = call(user, "jobs")
    run.clock.now += PREVIEW_TTL_MS
    cases["expired"] = fetch(initial)
    cases["expired_history"] = call(user, "jobs")
    assert cases["expired"]["error"]["code"] == "stale_preview"

    def reject(*_):
        raise RuntimeError("queue unavailable")

    offline = run.create("jobs")
    with monkeypatch.context() as patch:
        patch.setattr(user.state.agent.pool, "submit", reject)
        run.approve("jobs", offline, 503)
    cases["fallback"] = fetch(offline)
    assert cases["fallback"]["state"] == "fallback"

    # Enable a fake configuration only inside this temporary app. Never send a job.
    user.state.config._replace({"SHIZHI_ALLOW_METERED": "true"})
    assert save(user).status_code == 200
    api = preview(user, "api", ["project"], label="虚构项目摘要")
    cases["api"] = fetch(api)
    cases["configured"] = call(user, "settings")
    cases["configured_history"] = call(user, "jobs")
    cases["reset"] = call(
        user, "settings/api", "DELETE", confirm=True, revision=cases["configured"]["revision"]
    )
    cases["switched"] = fetch(api)
    cases["reset_history"] = call(user, "jobs")
    assert cases["api"]["can_confirm"] and not cases["switched"]["can_confirm"]
    assert cases["switched"]["error"]["code"] == "stale_preview"
    assert not user.calls and not run.sent and not run.queue
    save_case("grants", cases)
