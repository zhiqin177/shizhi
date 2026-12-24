"""The phone can load only its published files and the two read-only protocol routes."""

import importlib
from types import SimpleNamespace

import pytest
from conftest import open_client, sign_in
from fastapi.testclient import TestClient
from library_support import call
from test_grok_daily import F
from test_insights import accept
from test_reading_devices import HEADERS, SITE, approve, mobile_site, scanned, send

from app import reader
from app.core.config import BACKEND
from app.main import create_app
from app.models.library import now_ms


@pytest.fixture
def published(tmp_path, monkeypatch):
    root = tmp_path / "reader"
    assets = root / "assets"
    assets.mkdir(parents=True)
    (root / "index.html").write_text("<title>拾知 · 手机阅读</title>")
    (assets / "reader.js").write_text("export const readOnly=true")
    (assets / "reader.css").write_text("body{margin:0}")
    (assets / "extra.js").write_text("not part of reader")
    monkeypatch.setattr(reader, "READER", root)
    return root


@pytest.fixture
def separate(published, paths):
    app = create_app(paths, reader=mobile_site, legacy_ui=False)
    with open_client(app) as admin:
        sign_in(admin)
        mobile = reader.reader_app(app.state.db, app.state.endpoint, now_ms, formal=True)
        with TestClient(mobile, base_url=SITE, client=("127.0.0.1", 41392), headers=HEADERS) as phone:
            yield SimpleNamespace(client=admin, phone=phone, state=app.state)


@pytest.mark.parametrize(
    "file,mime",
    [("/", "text/html"), ("/assets/reader.css", "text/css"), ("/assets/reader.js", "javascript")],
)
def test_formal_assets_are_independent_and_never_cached(separate, file, mime):
    result = separate.phone.get(file)
    assert result.status_code == 200
    assert mime in result.headers["content-type"]
    assert "no-store" in result.headers["cache-control"]
    assert "set-cookie" not in result.headers
    assert result.headers["referrer-policy"] == "no-referrer"
    assert "connect-src 'self'" in result.headers["content-security-policy"]
    assert "unsafe-inline" not in result.headers["content-security-policy"]
    assert "camera=()" in result.headers["permissions-policy"]


@pytest.mark.parametrize(
    "path",
    [
        "/assets/extra.js",
        "/assets/phone.js",
        "/assets/reading.css",
        "/assets/reader.js.map",
        "/assets/reader.html",
        "/assets/index.html",
        "/index.html",
        "/phones",
        "/today",
        "/library",
        "/api/v1/session",
        "/api/v1/phones",
        "/api/v1/projects",
        "/api/v1/preferences",
        "/api/v1/jobs",
        "/api/v1/briefs",
        "/api/v1/journal/phones",
        "/docs",
        "/openapi.json",
    ],
)
def test_formal_phone_has_no_desktop_or_legacy_routes(separate, path):
    response = separate.phone.get(path)
    assert response.status_code == 404
    assert set(response.json()) == {"error"}


def test_no_fallback_to_old_assets_on_partial_build(published):
    (published / "assets/reader.css").unlink()
    with pytest.raises(RuntimeError, match="构建"):
        reader.reader_app(None, None, now_ms, formal=True)


def test_formal_pair_read_and_explicit_revocation(separate):
    session = scanned(separate)
    assert send(separate, session, "status") == {"paired": False}
    send(separate, session, status=401)
    approve(separate, session)
    assert send(separate, session, "status") == {"paired": True}
    data = send(separate, session)
    assert data["issue"] is None and data["actions"] == []
    assert not set(data).intersection({"devices", "settings", "bookmarks", "jobs", "preferences"})
    assert send(separate, session, "logout") == {"paired": False}
    send(separate, session, status=401)
    assert call(separate, "phones")["devices"][0]["state"] == "revoked"


def test_formal_trial_exits_before_build_or_network_without_flag(monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    trial = importlib.import_module("journal_trial")
    monkeypatch.setattr("sys.argv", ["journal_trial.py"])
    monkeypatch.setattr(trial, "run", lambda: pytest.fail("trial unexpectedly opened"))
    assert trial.main() == 2


def test_desktop_ports_cannot_become_phone_listeners(monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    host = importlib.import_module("reader_host")
    for port in (8421, 8423):
        with pytest.raises(ValueError):
            host.trusted("https://reader.example.org", port=port, formal=True)


def test_full_chinese_practice_form_fits_only_the_intended_endpoint(t):
    accept(t, F)
    item = call(t, "news", channel="practice")["groups"][0]["evidence"][0]
    text = "短句语音转写" * 50
    assert len(text) == 300
    draft = dict(
        title="复核", applies=text, example=text, limit=text, steps=[text] * 8, template=text * 4
    )
    body = dict(confirm=True, version=0, article_version=item["version"], project_id=None, recipe=draft)
    request = t.client.build_request("PUT", "/api/v1/bookmarks/" + item["id"], json=body)
    assert 8192 < len(request.content) < 24576
    response = t.client.send(request)
    assert response.status_code == 200
    assert response.json()["method"]["steps"] == draft["steps"]
    assert t.client.put("/api/v1/preferences", json=body).status_code == 413
    assert t.client.put("/api/v1/bookmarks/launch", json=body).status_code == 413
    draft["template"] = text * 30
    assert t.client.put("/api/v1/bookmarks/" + item["id"], json=body).status_code == 413


@pytest.mark.parametrize(
    "value,expected",
    [
        ("", False),
        ("identity", False),
        ("gzip", True),
        ("GZip", True),
        ("deflate, gzip, br", True),
        ("gzip;q=0", False),
        ("gzip ; q = 0.000", False),
        ("br,gzip; q=0.5", True),
        ("gzip;q=1.000", True),
        ("gzip;q=-1", False),
        ("gzip;q=2", False),
        ("x-gzip-other", False),
        ("abcgzip", False),
        ("gzip;bad", False),
    ],
)
def test_only_supported_compression_is_selected(value, expected):
    assert reader.accepts_gzip(value) is expected


def test_public_files_share_a_single_build_and_api_is_not_compressed(published, paths):
    script = published / "assets/reader.js"
    expected = b"window.reader=1;\n" * 2048
    script.write_bytes(expected)
    app = create_app(paths, reader=mobile_site, legacy_ui=False)
    with open_client(app) as admin:
        sign_in(admin)
        mobile = reader.reader_app(app.state.db, app.state.endpoint, now_ms, formal=True)
        script.write_bytes(b"new build")
        with TestClient(mobile, base_url=SITE, client=("127.0.0.1", 41392), headers=HEADERS) as phone:
            for encoding in ["identity", "gzip;q=0", "br, gzip"]:
                r = phone.get("/assets/reader.js", headers={"Accept-Encoding": encoding})
                assert r.content == expected and "no-store" in r.headers["cache-control"]
                assert "accept-encoding" in r.headers["vary"].lower()
                if encoding == "br, gzip":
                    assert r.headers["content-encoding"] == "gzip"
                    assert int(r.headers["content-length"]) < len(expected) // 2
                else:
                    assert "content-encoding" not in r.headers
            invalid = phone.post("/api/v1/reading", json={}, headers={"Accept-Encoding": "gzip"})
            assert invalid.status_code == 422 and "content-encoding" not in invalid.headers
            assert phone.get("/assets/reader.js.gz").status_code == 404


@pytest.mark.parametrize("damage", ["empty", "symlink", "oversize"])
def test_reader_rejects_unusable_or_linked_assets(published, damage):
    script = published / "assets/reader.js"
    script.unlink()
    if damage == "symlink":
        script.symlink_to(published / "assets/extra.js")
    elif damage == "empty":
        script.touch()
    else:
        with script.open("wb") as output:
            output.truncate(4 * 1024 * 1024 + 1)
    with pytest.raises(RuntimeError, match="构建"):
        reader.reader_app(None, None, now_ms, formal=True)
