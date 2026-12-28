"""The desktop demo is limited to fictional data and explicit local actions."""

from types import SimpleNamespace

from conftest import FakeAccounts, open_client, sign_in
from library_support import call, project
from test_reading_index import describe, timeline
from test_reading_project_decisions import submit

from app.main import create_app


def test_demo_can_read_the_feed_and_update_only_the_demo_project(paths):
    accounts = FakeAccounts()
    app = create_app(paths, accounts=accounts, demonstration=True)
    with open_client(app) as client:
        sign_in(client)
        t = SimpleNamespace(client=client)
        p = project(t, "纸帆试读")
        summary = timeline(t, p)["project"]
        assert summary["name"] == p["name"]
        changed = describe(t, p, "试读摘记。")
        assert changed["intro"] == "试读摘记。"
        route = "reading/projects/" + p["id"] + "/decision"
        row = submit(t, {"project": changed}, "status", status="finished")
        assert row["project"]["recorded_status"] == "finished"
        assert not call(t, "reading/feed", "POST")["items"]
        assert not call(t, "reading/feed/days", "POST")["days"]
        assert not call(t, "reading/history", "POST")["items"]
        for method, path in (
            ("PUT", route),
            ("POST", "reading/projects/" + p["id"] + "/intro"),
            ("POST", "reading/projects/" + p["id"] + "/unknown"),
            ("POST", "reading/pins/" + p["id"] + "/translation"),
            ("POST", "reading/dialogues/" + p["id"] + "/evidence"),
            ("PUT", "settings/api"),
            ("POST", "discovery/profiles/confirm"),
            ("POST", "jobs"),
            ("POST", "sources"),
        ):
            assert call(t, path, method, 403, confirm=True)["error"]["code"] == "demo_only"
        assert not accounts.calls
