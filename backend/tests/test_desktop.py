"""The official desktop exposes the API on loopback and never serves the old static UI."""

from datetime import datetime

import pytest
from conftest import PREFIX, open_client, preview, sign_in
from sqlalchemy import func, select, update

from app.core.config import BACKEND, Paths
from app.main import app, create_app
from app.models.tables import BrowserSession, Job
from app.repositories.sessions import COOKIE
from app.services.research import SHANGHAI


def test_status_is_anonymous_but_does_not_start_a_session(context):
    client = context.client
    for _ in range(2):
        res = client.get(PREFIX + "session/status")
        assert res.json() == {"authenticated": False}
        assert res.headers["cache-control"] == "no-store"
        assert "set-cookie" not in res.headers
    with context.state.db() as db:
        assert db.scalar(select(func.count()).select_from(BrowserSession)) == 0
    assert client.get(PREFIX + "workspace").status_code == 401
    assert client.get(PREFIX + "jobs?limit=1").status_code == 401
    assert context.accounts.calls == 0


def test_status_expires_rotates_and_logs_out(user):
    check = PREFIX + "session/status"
    assert user.client.get(check).json() == {"authenticated": True}
    with user.state.db.begin() as db:
        db.execute(update(BrowserSession).values(expires_at=1))
    assert user.client.get(check).json() == {"authenticated": False}
    sign_in(user.client)
    user.state.config._replace({"SHIZHI_INVITE_CODE": "replacement"})
    assert user.client.get(check).json() == {"authenticated": False}
    sign_in(user.client)
    assert user.client.request("DELETE", PREFIX + "session", json={}).status_code == 200
    assert user.client.get(check).json() == {"authenticated": False}


@pytest.mark.parametrize("demo", [True, False])
def test_status_rejects_the_other_instance_cookie(paths, demo):
    with open_client(create_app(paths, demonstration=demo, legacy_ui=False)) as client:
        sign_in(client)
        right, wrong = ("shizhi_demo", COOKIE) if demo else (COOKIE, "shizhi_demo")
        value = client.cookies.get(right)
        assert client.get(PREFIX + "session/status").json()["authenticated"]
        client.cookies.clear()
        client.cookies.set(wrong, value)
        assert not client.get(PREFIX + "session/status").json()["authenticated"]
        assert client.get(PREFIX + "projects").status_code == 401


@pytest.mark.parametrize("path", ["/", "/assets/app.js", "/assets/phone.js", "/today", "/login"])
def test_default_production_application_is_api_only(paths, path):
    with open_client(app) as client:
        assert app.state.config.paths == paths
        res = client.get(path)
        assert res.status_code == 404 and set(res.json()) == {"error"}
        assert client.get(PREFIX + "health").json() == {"status": "ok"}


def test_legacy_ui_remains_available_for_isolated_regression(paths):
    with open_client(create_app(paths, legacy_ui=True, demonstration=True)) as client:
        assert client.get("/").status_code == 200
        assert client.get("/assets/app.js").status_code == 200


def test_personal_factory_excludes_old_routes_even_if_requested():
    # Route inspection only. Never enter the lifespan of a personal instance.
    paths = Paths(BACKEND.parent / "data", BACKEND / ".env")
    registered = {
        route.path for route in create_app(paths, legacy_ui=True).routes if hasattr(route, "path")
    }
    assert "/" not in registered and "/assets/{name}" not in registered


@pytest.mark.parametrize("limit", ["0", "-1", "16", "1.5", "no"])
def test_malformed_history_limits_return_structured_errors(user, limit):
    res = user.client.get(PREFIX + "jobs?limit=" + limit)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "invalid_input"


def test_latest_list_keeps_ownership_and_does_not_generate(user):
    first, second, outside = [preview(user) for _ in range(3)]
    with user.state.db.begin() as db:
        for i, view in enumerate((first, second, outside)):
            row = db.get(Job, view["id"])
            row.created_at = i + 1
        row.owner_id = "another"
    before = user.accounts.calls
    assert [j["id"] for j in user.client.get(PREFIX + "jobs?limit=1").json()["jobs"]] == [second["id"]]
    assert [j["id"] for j in user.client.get(PREFIX + "jobs").json()["jobs"]] == [
        second["id"],
        first["id"],
    ]
    assert not user.calls and user.accounts.calls == before


def test_shanghai_calendar_is_consistent_with_issue_clock_at_midnight(paths, tmp_path, monkeypatch):
    folder = tmp_path / "模拟项目"
    folder.mkdir()
    (folder / "app.py").write_text("print(1)")
    # Direct follow requires a project, not a lone script. The weak case has its own test.
    (folder / "calendar_view.py").write_text("def today(): return 1")
    monkeypatch.setattr("app.tools.project_folder.select_folder", lambda: str(folder))
    when = int(datetime(2026, 12, 23, 23, 59, tzinfo=SHANGHAI).timestamp()) * 1000
    with open_client(create_app(paths, clock=lambda: when, legacy_ui=False)) as client:
        sign_in(client)
        data = {"name": "模拟项目", "confirm": True, "follow": True, "due": "2026-12-24"}
        data["verify_folder"] = True
        assert client.post(PREFIX + "projects", json=data).status_code == 201
        result = client.get(PREFIX + "projects").json()
        assert result["today"] == "2026-12-23"
        assert result["projects"][0]["bucket"] == "upcoming"
        when += 60000
        result = client.get(PREFIX + "projects").json()
        assert result["today"] == "2026-12-24"
        assert result["projects"][0]["bucket"] == "today"
        assert client.get(PREFIX + "briefs").json()["as_of"] == when
