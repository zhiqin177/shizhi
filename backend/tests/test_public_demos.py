"""Exercise the public launchers with synthetic data and without access to local tools."""

from conftest import open_client

from app.api.workspace import COOKIE
from app.core.config import BACKEND
from app.repositories import sessions


def test_workspace_demo_uses_only_fiction(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    from demo_workspace import demo_app

    def forbid(*args, **kwargs):
        raise AssertionError("No CLI requests permitted in a demo")

    monkeypatch.setattr("app.tools.orca_catalog.read_fields", forbid)
    with open_client(demo_app(tmp_path / "fiction")) as client:
        state = client.app.state
        invite = state.config.read().invite
        client.cookies.set(COOKIE, sessions.login(state.db, invite, invite))
        url = "/api/v1/workspace/"
        result = client.post(url + "portfolio/update", json={"revision": 0, "confirm": True})
        data = result.json()
        assert not data["issue"] and not data["selected"]
        assert len(data["snapshot"]["groups"]) == len(data["snapshot"]["areas"]) == 3
        for mode in ["current", "example"]:
            board = client.post(url + "refresh", json={"confirm": True, "mode": mode}).json()
            assert board["cards"][0]["name"] == "棠页阅读"


def test_organizer_demo_has_no_dispatch_or_source_writes(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    from demo_organizer import application, prepare

    with open_client(application(prepare(tmp_path / "fixture"))) as client:
        assert client.get("/").status_code == 200
        home = client.get("/api/v1/home").json()
        assert home["demonstration"] and not home["prepared"]
        assert len(home["daily"]) == 6 and len(home["findings"]) == 3
        for name in ["providers/check", "jobs", "sources", "organizer/preview"]:
            assert client.post("/api/v1/" + name, json={}).status_code == 403
        forecast = client.post(
            "/api/v1/collection/preview",
            json={"schedule": {"mode": "fixed", "days": [1, 3, 5], "times": ["08:30", "18:00"]}},
        ).json()
        assert len(forecast["next_runs"]) == 3
