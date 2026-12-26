"""All model and network access replaced by deterministic local fixtures."""

import threading
import time
from uuid import uuid4

import pytest
from conftest import sign_in
from library_support import call, consent, upload
from sqlalchemy import delete, select
from test_companion_flash import fake as fake
from test_research_replay import offline

from app.api.routes import logged_in
from app.models.reading import Translation
from app.models.tables import BrowserSession
from app.repositories.owned import writing
from app.services import translation_text as text
from app.tools.accounts import check_dispatch
from app.tools.companion_flash import TranslationFlash

LINE = "The new room is not open yet. It has 6 chairs."
LINES = text.split(LINE)
DIGEST = text.binding(LINES)
REPLY = '{"translations":["新房间还没有开放。","里面有 6 把椅子。"]}'


def pin_case(t, name="选文.txt", marker=""):
    body = "🌱 " + LINE + "\nThere is a note. " + LINE + " Nothing else." + marker
    entry = upload(t, name, body)["entry"]
    eid = call(t, "library/" + entry["id"] + "/evidence")["body"]["edition_id"]
    start = body.rindex(LINE)
    ref = dict(
        id=entry["id"], version=entry["version"], edition_id=eid, start=start, end=start + len(LINE)
    )
    pin = call(t, "reading/pins", "POST", 201, reference=ref, expected_quote=LINE, confirm=True)
    path = "reading/pins/" + pin["id"] + "/translation"
    return path, dict(**consent(pin), binding=DIGEST, request_id=uuid4().hex)


def enable(user, fn):
    user.state.translation_selector = fn
    user.state.translation_allowlist = frozenset([DIGEST])


def poll(t, url, version=1):
    for _ in range(150):
        result = call(t, url, version=version)
        if result["status"] != "pending":
            return result
        time.sleep(0.02)
    pytest.fail("no terminal result")


def test_preview_and_client_input_cannot_authorize(user):
    url, data = pin_case(user)
    p = call(user, url + "/preview", "POST", confirm=True, version=1)
    assert not p["eligible"] and p["binding"] == DIGEST and p["sentences"] == list(LINES)
    assert p["source"]["quote"] == LINE
    assert p["source"]["utf16_start"] == p["source"]["start"] + 1
    assert not p["source"]["before"] and not p["source"]["after"]
    user.state.translation_selector = lambda *_: pytest.fail("unexpected generation")
    call(user, url, "POST", 403, **data)
    user.state.translation_allowlist = frozenset([DIGEST])
    for other in ({"version": 2}, {"binding": "f" * 64}):
        call(user, url, "POST", 409, **(data | other))
    for other in ({"confirm": 1}, {"provider": "third-party"}, {"sentences": ["replacement"]}):
        call(user, url, "POST", 422, **(data | other))
    hooks = user.client.app.dependency_overrides
    hooks[logged_in] = lambda: "other"
    try:
        call(user, url, "POST", 404, **data)
        call(user, url + "/preview", "POST", 404, confirm=True, version=1)
    finally:
        hooks.clear()
    assert not user.accounts.calls and not user.calls


def test_complete_and_read_again_with_provider_disabled(paths):
    calls = []

    def provider(system, body):
        calls.append((system, body))
        return REPLY

    with offline(paths) as t:
        t.state = t.client.app.state
        enable(t, provider)
        url, data = pin_case(t)
        status = url + "/" + data["request_id"]
        queued = call(t, url, "POST", 202, **data)
        assert queued["status"] == "pending" and not queued["translations"]
        result = poll(t, status)
        assert result["translations"] == ["新房间还没有开放。", "里面有 6 把椅子。"]
        assert result["source"] == queued["source"]
        assert call(t, url, "POST", 202, **data) == result
        call(t, url, "POST", 409, **(data | dict(request_id=uuid4().hex)))
        assert calls == [(text.SYSTEM, text.payload(LINES))]
    with offline(paths) as t:
        assert call(t, status, version=1) == result
        assert call(t, url, "POST", 202, **data) == result
        with writing(t.client.app.state.db) as db:
            row = db.scalar(select(Translation))
            assert LINE not in row.result
            row.result = '{"translations":["错误。","错误。"]}'
        call(t, status, status=409, version=1)


@pytest.mark.parametrize("change", ["cancel", "logout", "revoke", "timeout", "wrong_number", "crash"])
def test_late_or_untrusted_answer_is_withheld(user, change):
    started, release = threading.Event(), threading.Event()

    def provider(*_):
        started.set()
        assert release.wait(5)
        check_dispatch()
        if change == "timeout":
            raise TimeoutError("private diagnostics")
        return REPLY if change != "wrong_number" else REPLY.replace("6", "7")

    enable(user, provider)
    url, data = pin_case(user)
    status = url + "/" + data["request_id"]
    try:
        call(user, url, "POST", 202, **data)
        assert started.wait(2)
        assert call(user, url, "POST", 202, **data)["status"] == "pending"
        if change == "cancel":
            assert call(user, status, "DELETE", version=1, confirm=True)["status"] == "cancelled"
        if change == "logout":
            with writing(user.state.db) as db:
                db.execute(delete(BrowserSession))
            sign_in(user.client)
        if change == "revoke":
            user.state.translation_allowlist = frozenset()
        if change == "crash":
            user.state.translation_instance = uuid4().hex
            assert poll(user, status)["status"] == "unavailable"
    finally:
        release.set()
    user.state.translation_workers.shutdown(wait=True)
    result = poll(user, status)
    assert result["status"] == ("cancelled" if change == "cancel" else "unavailable")
    assert not result["translations"] and result["source"]["quote"] == LINE
    assert "private diagnostics" not in str(result)
    assert call(user, url, "POST", 202, **data) == result


def test_translation_at_capacity_rejects_third_and_releases_workers(user):
    gate = threading.Event()

    def run(*_):
        assert gate.wait(5)
        return REPLY

    enable(user, run)
    items = [pin_case(user, f"第{i}份.txt", marker=f" Document {i}.") for i in range(3)]
    try:
        for n, (url, data) in enumerate(items):
            call(user, url, "POST", 202 if n < 2 else 429, **data)
    finally:
        gate.set()
    for n, (url, data) in enumerate(items):
        if n == 2:
            call(user, url, "POST", 202, **data)
        assert poll(user, url + "/" + data["request_id"])["status"] == "done"


def test_dedicated_transport_only_accepts_reviewed_format(fake):
    selector = TranslationFlash()
    body = text.payload(LINES)
    for system, payload in [
        ("unsafe", body),
        (text.SYSTEM, '["Other.","One.","Two.","Three."]'),
        (text.SYSTEM, '["The first. The second."]'),
        (text.SYSTEM, "{}"),
    ]:
        with pytest.raises(RuntimeError):
            selector(system, payload)
    assert not fake.attempts
    fake.reply["text"] = REPLY
    assert selector(text.SYSTEM, body) == REPLY
    assert fake.attempts == [{"id": 1, "system": text.SYSTEM, "user": body}]
    assert len(selector.records) == 1 and selector.records[0]["arm"] == "T"


def test_merging_duplicate_body_invalidates_previous_pin(user):
    enable(user, lambda *_: pytest.fail("stale content"))
    url, data = pin_case(user, "原始.txt")
    pin_case(user, "重复.txt")
    call(user, url + "/preview", "POST", 409, version=1, confirm=True)
    call(user, url, "POST", 409, **data)
