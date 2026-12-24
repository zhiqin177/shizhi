import json
import stat

import pytest
from conftest import ORIGIN, PREFIX, confirm, preview, save, sign_in
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core.config import Config, Paths, normalize_url, public_ip
from app.core.errors import AppError
from app.models.tables import Audit, BrowserSession, Job
from app.repositories.sessions import COOKIE


def test_session_lifecycle_and_http_privacy(context):
    client = context.client
    assert client.get(PREFIX + "health").json() == {"status": "ok"}
    response = sign_in(client)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1" in cookie
    assert client.get(PREFIX + "session").json() == {"authenticated": True}
    raw = client.cookies.get(COOKIE)
    with context.state.db() as db:
        record = db.scalar(select(BrowserSession))
        assert record.digest != raw and len(record.digest) == 64
    assert client.request("DELETE", PREFIX + "session", json={}).json() == {"authenticated": False}
    client.cookies.set(COOKIE, raw)
    assert client.get(PREFIX + "settings").status_code == 401


@pytest.mark.parametrize("route", ["session", "settings", "materials", "jobs", "jobs/" + "1" * 32])
def test_auth_required(context, route):
    response = context.client.get(PREFIX + route)
    assert response.status_code == 401
    assert set(response.json()) == {"error"}
    assert set(response.json()["error"]) == {"code", "message"}


def test_credentials_and_failed_logins_never_echo(context, caplog):
    client = context.client
    for _ in range(8):
        invalid = client.post(PREFIX + "session", json={"invite_code": "wrong-one"})
        assert invalid.status_code == 401
        assert "wrong-one" not in invalid.text and "wrong-one" not in caplog.text
    denied = client.post(PREFIX + "session", json={"invite_code": context.state.config.read().invite})
    assert denied.status_code == 429
    with context.state.db() as db:
        assert len(list(db.scalars(select(Audit)))) == 8


def test_session_expiry_and_rotation(user):
    with user.state.db.begin() as db:
        db.execute(update(BrowserSession).values(expires_at=1))
    assert user.client.get(PREFIX + "session").status_code == 401
    sign_in(user.client)
    user.state.config._replace({"SHIZHI_INVITE_CODE": "replacement"})
    assert user.client.get(PREFIX + "session").status_code == 401


def test_no_other_owner_can_read_list_or_confirm(user):
    item = preview(user)
    with user.state.db.begin() as db:
        db.execute(update(Job).values(owner_id="elsewhere"))
    assert user.client.get(PREFIX + "jobs/" + item["id"]).status_code == 404
    assert confirm(user, item).status_code == 404
    assert user.client.get(PREFIX + "jobs").json() == {"jobs": []}
    assert not user.calls


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Origin": "https://untrusted.invalid"}, 403),
        ({"Host": "other.invalid"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Content-Type": "text/plain"}, 415),
        ({"X-Shizhi-Action": ""}, 403),
        ({"Transfer-Encoding": "chunked"}, 413),
    ],
)
def test_request_origin_and_limits(user, headers, status):
    response = user.client.post(PREFIX + "jobs", json={"provider": "local"}, headers=headers)
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert not user.client.get(PREFIX + "jobs").json()["jobs"]


def test_non_local_source_and_invalid_requests(user):
    app = user.client.app
    remote = TestClient(app, base_url=ORIGIN, client=("198.51.100.30", 12345))
    assert remote.get("/").status_code == 403
    bad = user.client.post(PREFIX + "jobs", json={"provider": "local", "label": "a" * 8500})
    assert bad.status_code == 413
    bad = user.client.post(PREFIX + "jobs", json={"provider": "local", "unknown": "sensitive-input"})
    assert bad.status_code == 422 and "sensitive-input" not in bad.text
    assert user.client.get(PREFIX + "jobs/invalid").status_code == 422
    assert (
        user.client.post(PREFIX + "jobs", json={"provider": "local", "owner_id": "other"}).status_code
        == 422
    )


def test_files_and_framework_errors_are_not_published(user):
    for path in [
        "/.env",
        "/assets/.env",
        "/assets/harness.mjs",
        "/openapi.json",
        "/docs",
        "/data/shizhi.sqlite3",
    ]:
        response = user.client.get(path)
        assert response.status_code == 404 and "error" in response.json()
    for path in ["/", "/assets/mark.svg", "/assets/app.js", "/assets/style.css"]:
        response = user.client.get(path)
        assert response.status_code == 200
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["x-content-type-options"] == "nosniff"
        assert user.state.config.read().invite not in response.text


def test_internal_errors_have_no_trace(user, monkeypatch):
    def fail():
        raise RuntimeError("sensitive-marker")

    monkeypatch.setattr(user.accounts, "refresh", fail)
    r = user.client.post(PREFIX + "providers/check", json={})
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal"
    assert "Traceback" not in r.text and "sensitive-marker" not in r.text


def test_config_permissions_and_isolation(user, tmp_path, caplog):
    client = user.client
    before = client.get(PREFIX + "settings").json()
    assert not before["has_key"] and not before["enabled"] and not before["metered_allowed"]
    assert save(user, api_key=None).status_code == 422
    response = save(user, base_url="https://API.Example.com:443/v1/chat/completions/")
    assert response.status_code == 200
    after = response.json()
    assert after["base_url"] == "https://api.example.com/v1"
    assert after["has_key"] and after["enabled"] and not after["metered_allowed"]
    assert "sample-value" not in response.text and "sample-value" not in caplog.text
    assert "api_key" not in after
    assert not user.calls and user.accounts.calls == 0
    assert stat.S_IMODE(user.paths.env.stat().st_mode) == 0o600
    assert stat.S_IMODE((user.paths.data / "shizhi.sqlite3").stat().st_mode) == 0o600
    assert Config(user.paths).read().public.model_dump(mode="json") == after
    assert save(user, revision=before["revision"]).status_code == 409
    assert save(user, api_key=None, base_url="https://elsewhere.example.com/v1").status_code == 422
    assert save(user, api_key=None, enabled=False).json()["enabled"] is False
    assert user.state.config.read().api_key == "sample-value"
    updated = save(user, api_key="replacement", base_url="https://elsewhere.example.com/v1")
    assert updated.status_code == 200 and user.state.config.read().api_key == "replacement"
    assert "sample-value" not in user.paths.env.read_text()
    other = tmp_path / "client-two"
    assert not Config(Paths(other / "data", other / ".env")).read().public.has_key
    for file in user.paths.data.iterdir():
        assert b"sample-value" not in file.read_bytes() and b"replacement" not in file.read_bytes()
    assert (
        client.request(
            "DELETE",
            PREFIX + "settings/api",
            json={"revision": updated.json()["revision"], "confirm": True},
        ).status_code
        == 200
    )
    assert not user.state.config.read().api_key
    assert not client.get(PREFIX + "settings").json()["enabled"]
    assert not user.calls


@pytest.mark.parametrize("value", [1, "true", False, None])
def test_clear_needs_exact_confirmation(user, value):
    saved = save(user).json()
    r = user.client.request(
        "DELETE", PREFIX + "settings/api", json={"revision": saved["revision"], "confirm": value}
    )
    assert r.status_code == 422 and user.state.config.read().api_key == "sample-value"


def test_secrets_do_not_become_metadata(user):
    invite = user.state.config.read().invite
    assert save(user, model="sample-value").status_code == 422
    assert save(user, api_key=invite).status_code == 422
    assert save(user, api_key="bad\nvalue").status_code == 422
    assert save(user, base_url="https://example.com/" + invite).status_code == 422
    assert save(user).status_code == 200
    assert save(user, api_key="replacement", model="sample-value").status_code == 422
    assert (
        user.client.post(PREFIX + "jobs", json={"provider": "local", "label": invite}).status_code
        == 422
    )
    assert (
        user.client.post(
            PREFIX + "jobs", json={"provider": "local", "label": "sample-value"}
        ).status_code
        == 422
    )
    assert "sample-value" not in json.dumps(user.client.get(PREFIX + "jobs").json())


@pytest.mark.parametrize(
    "address",
    [
        "http://example.com/v1",
        "https://admin@example.com",
        "https://127.0.0.1",
        "https://[::1]",
        "https://x.local/v1",
        "https://app.internal",
        "https://localhost",
        "https://a.lan",
        "https://example.com/?q=secret",
        "https://a.com/#hash",
        "https://a.com:0",
        "https://a.com:99999",
        "https://a.com/%2e",
        "https://a.com/../meta",
        "https://a.com/./v1",
        "https://a.com\\@b.com/",
        "https://中文.example",
    ],
)
def test_unsafe_endpoint_rejected(address):
    with pytest.raises(AppError):
        normalize_url(address)


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "::1",
        "::ffff:127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "192.168.1.1",
        "224.0.0.1",
        "fc00::1",
        "fe80::1",
        "100.64.0.1",
    ],
)
def test_public_ip_only(ip):
    assert not public_ip(ip)


def test_symlink_does_not_redirect_writes(paths, tmp_path):
    source = tmp_path / "untouched"
    source.write_text("protected")
    paths.env.symlink_to(source)
    with pytest.raises(RuntimeError):
        Config(paths)
    assert source.read_text() == "protected"
