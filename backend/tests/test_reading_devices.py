"""Isolated clients. No relay connection or external model is used."""

import importlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from conftest import PREFIX, open_client, sign_in
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi.testclient import TestClient
from library_support import call, project

from app.core.config import BACKEND
from app.main import create_app
from app.models.briefs import PairGrant, Phone
from app.models.library import now_ms
from app.models.phone_scope import PhoneScope
from app.reader import reader_app
from app.repositories.owned import writing
from app.services.phone_keys import Vault, decode, encode
from app.services.phones import Endpoint

SITE = "https://example.test"
HEADERS = {"Origin": SITE, "X-Forwarded-Proto": "https", "X-Shizhi-Action": "1"}


@contextmanager
def mobile_site(state):
    yield Endpoint("relay", SITE, Vault(state.config.read().invite, SITE))


@contextmanager
def clients(paths):
    app = create_app(paths, reader=mobile_site)
    with open_client(app) as admin:
        sign_in(admin)
        mobile = reader_app(app.state.db, app.state.endpoint, now_ms)
        with TestClient(mobile, base_url=SITE, client=("127.0.0.1", 41234), headers=HEADERS) as phone:
            yield SimpleNamespace(client=admin, phone=phone, state=app.state)


@pytest.fixture
def pair(paths):
    with clients(paths) as data:
        yield data


def offer(pair):
    return call(pair, "phones/code", "POST", confirm=True, label="样例手机")


def begin(pair, invitation):
    identifier, public = invitation["url"].split("#pair=")[1].split(".")
    secret = ec.generate_private_key(ec.SECP256R1())
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode(public))
    keys = HKDF(
        algorithm=hashes.SHA256(), length=64, salt=identifier.encode(), info=b"shizhi/reader/v1/session"
    ).derive(secret.exchange(ec.ECDH(), peer))
    exported = secret.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    body = {"id": identifier, "public_key": encode(exported)}
    response = pair.phone.post(PREFIX + "pair", json=body)
    return SimpleNamespace(id=identifier, keys=keys, response=response, body=body)


def decrypt(session, response, iv):
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"id", "iv", "encrypted"} and data["id"] == session.id
    plain = AESGCM(session.keys[32:]).decrypt(
        decode(data["iv"]), decode(data["encrypted"]), f"reply:{session.id}:{iv}".encode()
    )
    return json.loads(plain)


def scanned(pair):
    data = begin(pair, offer(pair))
    challenge = decrypt(data, data.response, "pair")
    assert len(challenge["digits"]) == 6
    data.digits = challenge["digits"]
    return data


def approve(pair, session):
    data = call(
        pair, "phones/confirm", "POST", grant_id=session.id, digits=session.digits, confirm=True
    )
    assert data["state"] == "active"


def approve_migrated(pair, session):
    """Exercise both policies. These old-contract assertions target pre-0023 grants."""
    approve(pair, session)
    initial = send(pair, session)
    assert not initial["actions"] and not initial["items"] and initial["pending"] == 0
    # Seed the test DB with the explicit, migration-only previous authorization.
    # No desktop or phone request can install this flag.
    with writing(pair.state.db) as db:
        policy = db.get(PhoneScope, session.id)
        assert (policy.legacy, policy.public_news, policy.research, policy.projects) == (
            False,
            True,
            False,
            False,
        )
        policy.legacy = True


def packet(session, operation, **params):
    plain = json.dumps({"operation": operation, **params}).encode()
    iv = os.urandom(12)
    result = AESGCM(session.keys[:32]).encrypt(iv, plain, f"request:{session.id}".encode())
    return {"id": session.id, "iv": encode(iv), "encrypted": encode(result)}


def send(pair, session, action="read", status=200, **params):
    body = packet(session, action, **params)
    response = pair.phone.post(PREFIX + "reading", json=body)
    assert response.status_code == status
    if status != 200:
        assert set(response.json()) == {"error"}
        return
    assert "测试项目" not in response.text and "actions" not in response.text
    return decrypt(session, response, body["iv"])


def test_reader_restarts_approval_then_rejects_revoked_session(paths):
    with clients(paths) as pair:
        project(pair, name="测试项目", next_step="确认周报", due="2026-12-25")
        session = scanned(pair)
        assert not send(pair, session, "status")["paired"]
        assert call(pair, "phones")["grant"]["url"] is None
        assert pair.phone.post(PREFIX + "pair", json=session.body).status_code == 401
        send(pair, session, status=401)
    with clients(paths) as pair:
        approve_migrated(pair, session)
        assert send(pair, session, "status") == {"paired": True}
        assert send(pair, session)["actions"][0]["name"] == "测试项目"
        assert call(pair, "phones")["grant"] is None
        call(
            pair,
            "phones/confirm",
            "POST",
            409,
            confirm=True,
            grant_id=session.id,
            digits=session.digits,
        )
    with clients(paths) as pair:
        assert send(pair, session)["actions"] == call(pair, "briefs")["actions"]
        call(pair, "phones/" + session.id, "DELETE", confirm=True)
        send(pair, session, status=401)
        with pair.state.db() as db:
            assert db.get(Phone, session.id).sealed is None
    with clients(paths) as pair:
        send(pair, session, status=401)
        assert call(pair, "phones")["devices"][0]["state"] == "revoked"


def test_no_reader_on_unconfigured_instances(user):
    assert call(user, "phones") == {"mode": "disabled", "url": None, "grant": None, "devices": []}
    call(user, "phones/code", "POST", 409, confirm=True, label="手机")
    assert user.client.post(PREFIX + "reading", json={}).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/briefs",
        "/api/v1/phones",
        "/api/v1/settings",
        "/api/v1/library",
        "/api/v1/workspace",
        "/api/v1/jobs",
        "/api/v1/session",
        "/api/v1/sources",
        "/api/v1/projects",
        "/api/v1/phones/code",
        "/assets/app.js",
        "/assets/library.js",
        "/assets/briefs.js",
        "/docs",
        "/openapi.json",
        "/api/v1/providers/check",
        "/.env",
    ],
)
def test_mobile_cannot_access_admin_even_with_desktop_cookie(pair, path):
    for method in ("GET", "POST", "DELETE"):
        response = pair.phone.request(
            method,
            path,
            json={},
            headers={"Cookie": "; ".join(f"{k}={v}" for k, v in pair.client.cookies.items())},
        )
        assert response.status_code in (404, 405)
        assert set(response.json()["error"]) == {"code", "message"}


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"Host": "localhost"}, 403),
        ({"X-Forwarded-Proto": "http"}, 403),
        ({"X-Forwarded-Proto": "https,http"}, 403),
        ({"Origin": "https://other.example"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"X-Shizhi-Action": "0"}, 403),
        ({"Content-Type": "text/plain"}, 415),
        ({"Transfer-Encoding": "chunked"}, 413),
    ],
)
def test_only_strict_same_origin_json(pair, headers, expected):
    assert pair.phone.post(PREFIX + "pair", json={}, headers=headers).status_code == expected


def test_unknown_or_long_messages_and_excessive_attempts(pair):
    assert pair.phone.post(PREFIX + "pair", json={"x": "y" * 2000}).status_code == 413
    assert pair.phone.get("/?secret=private").status_code == 403
    for _ in range(15):
        res = pair.phone.post(PREFIX + "pair", json={"x": "sensitive"})
        assert res.status_code == 422 and "sensitive" not in res.text
    assert pair.phone.post(PREFIX + "pair", json={}).status_code == 429
    assert pair.phone.get("/").headers["cache-control"] == "no-store"
    assert pair.phone.get("/assets/phone.js").status_code == 200


def test_invalid_digits_are_counted_across_restart(paths):
    with clients(paths) as pair:
        session = scanned(pair)
        invalid = str((int(session.digits) + 1) % 1000000).zfill(6)
        for _ in range(4):
            call(pair, "phones/confirm", "POST", 422, confirm=True, grant_id=session.id, digits=invalid)
    with clients(paths) as pair:
        call(pair, "phones/confirm", "POST", 429, confirm=True, grant_id=session.id, digits=invalid)
        assert not call(pair, "phones")["grant"]
        send(pair, session, "status", 401)
        call(
            pair,
            "phones/confirm",
            "POST",
            409,
            confirm=True,
            grant_id=session.id,
            digits=session.digits,
        )


def test_qr_cancel_then_expiration(pair):
    grant = offer(pair)
    image = pair.client.get(PREFIX + "phones/qr/" + grant["id"] + ".png")
    assert image.status_code == 200 and image.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert image.headers["cache-control"] == "no-store"
    call(pair, "phones/code", "POST", 409, confirm=True, label="第二台")
    call(pair, "phones/code", "DELETE", confirm=True, grant_id=grant["id"])
    assert begin(pair, grant).response.status_code == 401
    another = offer(pair)
    with writing(pair.state.db) as db:
        db.get(PairGrant, another["id"]).expires_at = now_ms() - 1
    assert begin(pair, another).response.status_code == 401
    assert call(pair, "phones")["grant"] is None
    session = scanned(pair)
    approve(pair, session)
    with writing(pair.state.db) as db:
        db.get(Phone, session.id).expires_at = now_ms()
    assert call(pair, "phones")["devices"][0]["state"] == "expired"
    send(pair, session, status=401)


def test_one_qr_accepts_only_one_challenge(pair):
    grant = offer(pair)
    with ThreadPoolExecutor(2) as workers:
        responses = list(workers.map(lambda _: begin(pair, grant).response.status_code, range(2)))
    assert sorted(responses) == [200, 401]
    assert pair.client.get(PREFIX + "phones/qr/" + grant["id"] + ".png").status_code == 409


def test_two_phones_independent_and_bad_packets_denied(pair):
    a = scanned(pair)
    approve(pair, a)
    b = scanned(pair)
    approve(pair, b)
    for data in [
        dict(packet(a, "read"), id=b.id),
        packet(a, "write"),
        packet(a, "read", owner="other"),
        packet(a, "read", offset=-1),
        dict(packet(a, "read"), iv=encode(os.urandom(12))),
    ]:
        assert pair.phone.post(PREFIX + "reading", json=data).status_code == 401
    assert not send(pair, a, "logout")["paired"]
    send(pair, a, status=401)
    assert send(pair, b, "status")["paired"]
    with writing(pair.state.db) as db:
        db.get(Phone, b.id).owner_id = "someone-else"
    send(pair, b, status=401)
    call(pair, "phones/" + b.id, "DELETE", 404, confirm=True)


def test_unauthenticated_and_unconfirmed_actions(pair):
    for bad in (1, False, "true"):
        call(pair, "phones/code", "POST", 422, label="本人", confirm=bad)
    call(
        pair, "phones/code", "POST", 422, label=pair.state.config.read().invite[:30] + "/", confirm=True
    )
    grant = offer(pair)
    pair.client.cookies.clear()
    call(pair, "phones", status=401)
    assert pair.client.get(PREFIX + "phones/qr/" + grant["id"] + ".png").status_code == 401
    call(pair, "phones/code", "DELETE", 401, grant_id=grant["id"], confirm=True)
    call(pair, "briefs", status=401)


def test_trial_rejects_personal_instance(user, monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    module = importlib.import_module("phone_trial")
    monkeypatch.setattr(module, "listener", lambda: pytest.fail("phone server opened"))
    with pytest.raises(RuntimeError):
        with module.Trial().connect(user.state):
            pass
