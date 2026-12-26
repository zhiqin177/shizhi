"""No installed OCR, cloud accounts or private material needed for these contract tests."""

import json
import subprocess
import zlib
from hashlib import sha256

import pytest
from library_support import call
from sqlalchemy import delete, update
from test_reading import VERSION, attach, prepare, save
from test_reading_png import IEND, SIG, chunk, encode, header

from app.api.routes import logged_in
from app.models.reading import ReadingFigure
from app.models.tables import BrowserSession
from app.repositories.owned import writing
from app.services import figure_text as service
from app.tools import figure_text as engine

CONFIRM = dict(confirm=True, **VERSION)
IMAGE = SIG + header(120, 100) + chunk(b"IDAT", zlib.compress(bytes(36100))) + IEND
BOX = dict(text="月报 248", confidence=0.87, rect=[0.2, 0.2, 0.4, 0.5])
RESULT = dict(engine="Apple Vision", revision=3, width=120, height=100, boxes=[BOX])


def output(**overrides):
    return json.dumps(RESULT | overrides).encode()


@pytest.fixture
def attached(user, monkeypatch):
    captures = []
    monkeypatch.setattr(engine, "recognize", lambda raw: captures.append(raw) or output())
    pin = save(user, prepare(user))
    return attach(user, pin, content=encode(IMAGE)), captures


def test_confirmed_text_keeps_current_position_no_side_effects(user, attached):
    path, captures = attached
    before = call(user, path, **VERSION)
    assert not captures
    response = call(user, path + "/text", "POST", **CONFIRM)
    assert response["status"] == "recognized" and response["result"] == RESULT
    assert response["pin_id"] == before["pin"]["id"]
    assert response["reference"] == before["pin"]["reference"]
    assert response["figure_id"] == before["id"] and response["version"] == before["version"]
    assert response["sha256"] == sha256(IMAGE).hexdigest() == before["sha256"]
    assert "content" not in response and before == call(user, path, **VERSION)
    assert captures == [IMAGE] and not user.calls and not user.accounts.calls


@pytest.mark.parametrize(
    "change,status",
    [
        (dict(confirm=False), 422),
        (dict(confirm=1), 422),
        (dict(provider="cloud"), 422),
        (dict(content="no uploads"), 422),
        (dict(version=2), 409),
        (dict(pin_version=2), 409),
    ],
)
def test_declined_or_stale_cannot_run(user, attached, change, status):
    path, captures = attached
    call(user, path + "/text", "POST", status, **(CONFIRM | change))
    assert not captures


def test_wrong_attachment_wrong_owner_and_missing(user, attached):
    path, captures = attached
    route = path + "/text"
    call(user, route.replace(path.split("/")[2], "0" * 32), "POST", 404, **CONFIRM)
    user.client.app.dependency_overrides[logged_in] = lambda: "other"
    try:
        call(user, route, "POST", 404, **CONFIRM)
    finally:
        user.client.app.dependency_overrides.pop(logged_in)
    call(user, path, "DELETE", **CONFIRM)
    call(user, route, "POST", 404, **CONFIRM)
    assert not captures


@pytest.mark.parametrize("damage,status", [("logout", 401), ("remove", 404), ("replace", 409)])
def test_concurrent_revocation_or_damage_drops_recognized_text(
    user, attached, monkeypatch, damage, status
):
    path, _ = attached

    def revoked(raw):
        with writing(user.state.db) as db:
            db.execute(
                {
                    "logout": delete(BrowserSession),
                    "remove": delete(ReadingFigure),
                    "replace": update(ReadingFigure).values(original=b"bad"),
                }[damage]
            )
        return output()

    monkeypatch.setattr(engine, "recognize", revoked)
    assert BOX["text"] not in str(call(user, path + "/text", "POST", status, **CONFIRM))


@pytest.mark.parametrize(
    "raw",
    [
        output(width=111),
        output(revision=4),
        output(boxes=[BOX] * 257),
        output(boxes=[BOX | dict(confidence=1.01)]),
        output(boxes=[BOX | dict(rect=[0.8, 0.6, 0.3, 0.5])]),
        output(boxes=[BOX | dict(text="\x00secret")]),
        output(boxes=[BOX | dict(text="x" * 1025)]),
        b"}",
        b"x" * 262145,
        OSError(),
        subprocess.TimeoutExpired("worker", 1),
    ],
)
def test_failure_keeps_only_original(user, attached, monkeypatch, raw):
    path, _ = attached

    def worker(data):
        if isinstance(raw, Exception):
            raise raw
        return raw

    monkeypatch.setattr(engine, "recognize", worker)
    result = call(user, path + "/text", "POST", **CONFIRM)
    assert result["status"] == "unavailable" and result["result"] is None
    assert call(user, path, **VERSION)["content"] == encode(IMAGE)


def test_concurrency_small_image_and_no_text(user, attached, monkeypatch):
    path, captures = attached
    minimal = attach(user, path.split("/figures/")[0])
    assert call(user, minimal + "/text", "POST", **CONFIRM)["status"] == "unavailable"
    with service._slot:
        call(user, path + "/text", "POST", 429, **CONFIRM)
    assert not captures
    monkeypatch.setattr(engine, "recognize", lambda raw: output(boxes=[]))
    assert call(user, path + "/text", "POST", **CONFIRM)["status"] == "empty"


def test_probe_never_sends_an_image_and_fails_closed(monkeypatch):
    hits = []

    def execute(args, directory, timeout, payload=b""):
        hits.append((args, payload))
        if len(hits) == 2:
            raise OSError()

    monkeypatch.setattr(engine.sys, "platform", "darwin")
    monkeypatch.setattr(engine, "_probe", (0.0, False))
    monkeypatch.setattr(engine, "_run", execute)
    assert not engine.available() and not engine.available()
    assert len(hits) == 2 and hits[1][0][-1] == "--available" and all(not p for _, p in hits)
