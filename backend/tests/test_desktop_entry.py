"""Only loopback, private temporary entries and synthetic credentials. No actual clipboard or app use."""

import importlib
import os
import re
import stat
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from conftest import ORIGIN, PREFIX, open_client

from app.core.config import BACKEND
from app.repositories.sessions import COOKIE
from app.services.desktop_entry import ENTRY_PATH, FORM_TYPE, LIFETIME, DesktopEntry

DESK = "http://127.0.0.1:8423"
FORM = {
    "Origin": "null",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "cross-site",
    "Sec-Fetch-Dest": "document",
    "Content-Type": FORM_TYPE,
}


@pytest.fixture
def opened(context):
    now = [18.0]
    entry = DesktopEntry(ORIGIN, DESK, demo=False, clock=lambda: now[0])
    context.state.desktop_entry = entry
    secret = context.state.config.read().invite
    page = entry.prepare(secret)
    try:
        yield SimpleNamespace(
            context=context,
            client=context.client,
            entry=entry,
            now=now,
            secret=secret,
            page=page,
            body=body_for(page),
        )
    finally:
        context.state.desktop_entry = None
        entry.close()


def body_for(file):
    match = re.search(rb'name="proof" value="([A-Za-z0-9_-]{43})"', file.read_bytes())
    assert match is not None
    return b"proof=" + match.group(1)


def submit(o, headers=None, *, path=ENTRY_PATH, body=None):
    return o.client.post(
        path,
        headers=FORM | (headers or {}),
        content=o.body if body is None else body,
        follow_redirects=False,
    )


def denied(r):
    assert "set-cookie" not in r.headers
    if r.status_code == 303:
        assert r.headers["location"] == DESK + "/login?launch"
    else:
        assert 400 <= r.status_code < 500 and set(r.json()["error"]) == {"code", "message"}


def active(client):
    return client.get(PREFIX + "session/status").json()["authenticated"]


def test_one_time_sign_in_is_private_and_logout_cannot_redeem_again(opened):
    o = opened
    assert not active(o.client)
    assert (
        stat.S_IMODE(o.page.stat().st_mode) == 0o600
        and stat.S_IMODE(o.page.parent.stat().st_mode) == 0o700
    )
    assert o.secret not in o.page.read_text()
    assert not re.search(r"localStorage|sessionStorage|[?]proof", o.page.read_text())
    assert o.body[6:].decode() not in o.page.as_uri()
    r = submit(o)
    assert r.status_code == 303 and r.headers["location"] == DESK + "/today"
    assert not o.page.exists() and r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert all(
        item in r.headers["set-cookie"]
        for item in (COOKIE, "SameSite=strict", "HttpOnly", "Path=/api/v1", "Max-Age=43200")
    )
    assert o.secret not in str(r.headers) and o.body[6:].decode() not in str(r.headers)
    assert active(o.client) and not o.context.calls
    other = open_client(o.client.app)
    try:
        assert not active(other) and other.get(PREFIX + "sources").status_code == 401
    finally:
        other.close()
    assert o.client.request("DELETE", PREFIX + "session", json={}).status_code == 200
    assert not active(o.client)
    denied(submit(o))
    assert not active(o.client)
    assert submit(o, body=body_for(o.entry.prepare(o.secret))).headers["location"] == DESK + "/today"
    assert active(o.client)


@pytest.mark.parametrize(
    "change",
    [
        {"Origin": "http://127.0.0.1:8423"},
        {"Origin": "https://example.invalid"},
        {"Origin": ""},
        {"Host": "localhost:8421"},
        {"Host": "127.0.0.1:8423"},
        {"Host": "127.0.0.1"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Mode": "cors"},
        {"Sec-Fetch-Dest": "iframe"},
        {"Content-Type": "application/json"},
        {"Referer": DESK + "/today"},
        {"Content-Encoding": "gzip"},
        {"X-Forwarded-Host": DESK},
    ],
)
def test_wrong_context_does_not_issue_or_consume(opened, change):
    denied(submit(opened, change))
    assert not active(opened.client)
    assert submit(opened).headers["location"] == DESK + "/today"


@pytest.mark.parametrize(
    "value",
    [
        b"",
        b"proof=",
        b"proof=" + b"!" * 43,
        b"wrong=" + b"a" * 43,
        b"proof=" + b"x" * 43,
        b"proof=" + b"z" * 9000,
    ],
)
def test_invalid_submission_does_not_consume(opened, value):
    denied(submit(opened, body=value))
    assert not active(opened.client)
    assert submit(opened).headers["location"] == DESK + "/today"


def test_no_public_mint_or_query_endpoint(opened):
    o = opened
    denied(o.client.get(ENTRY_PATH))
    denied(submit(o, path=ENTRY_PATH + "?other=1"))
    denied(submit(o, path="/api/v1/desktop/enter"))
    o.context.state.desktop_entry = None
    denied(submit(o))
    assert not active(o.client)


def test_timeout_replacement_cancellation_and_close(opened):
    o = opened
    assert o.entry.opening()
    o.now[0] += 1.6
    assert not o.entry.opening()
    other = o.entry.prepare(o.secret)
    assert not o.page.exists() and other.exists()
    denied(submit(o))
    second = body_for(other)
    o.now[0] += LIFETIME
    denied(submit(o, body=second))
    assert not other.exists()
    page = o.entry.prepare(o.secret)
    o.now[0] += LIFETIME
    assert o.entry.expire() and not page.exists() and not o.entry.expire()
    page = o.entry.prepare(o.secret)
    o.entry.cancel()
    assert not page.exists()
    assert not active(o.client)
    folder = page.parent
    o.entry.close()
    assert not folder.exists()
    with pytest.raises(RuntimeError):
        o.entry.prepare(o.secret)


@pytest.mark.parametrize("change", ["invalid_invite", "demo", "other_instance"])
def test_changed_credential_or_cross_instance_rejected(opened, change):
    o = opened
    other = DesktopEntry(ORIGIN, DESK, demo=change == "demo")
    try:
        if change == "invalid_invite":
            o.body = body_for(o.entry.prepare("invalid"))
        elif change == "demo":
            o.body = body_for(other.prepare(o.secret))
            o.context.state.desktop_entry = other
        else:
            o.context.state.desktop_entry = other
        denied(submit(o))
        assert not active(o.client)
    finally:
        other.close()


def test_one_winner_when_presented_concurrently(opened):
    barrier = threading.Barrier(6)

    def attempt():
        barrier.wait(timeout=6)
        return bool(opened.entry._issue(opened.context.state, opened.body[6:]))

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(w.result(timeout=10) for w in [pool.submit(attempt) for _ in range(6)]) == 1
    assert not opened.page.exists()


@pytest.mark.parametrize(
    "bad",
    [
        "http://localhost:8423",
        "http://127.0.0.1:8423/",
        "https://127.0.0.1:8423",
        ORIGIN,
        "http://0.0.0.0:8423",
        "http://127.0.0.1:99999",
        "http://127.0.0.1:8423@elsewhere",
        "http://127.0.0.1:0",
    ],
)
def test_only_dedicated_loopback_endpoints(bad):
    with pytest.raises(ValueError):
        DesktopEntry(ORIGIN, bad, demo=False)


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    return importlib.import_module("mac_desktop"), importlib.import_module("desk_host")


def test_second_double_click_notifies_primary_only(desktop, paths):
    mac, _ = desktop
    with mac.instance(paths) as primary:
        assert callable(primary) and not primary()
        for _ in range(2):
            with mac.instance(paths) as other:
                assert other is None
        assert primary() and not primary()
        assert (paths.data / ".desktop-active").read_bytes() == b""
    with mac.instance(paths) as primary:
        assert not primary()


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "public"])
def test_invalid_control_file_not_written(desktop, paths, tmp_path, kind):
    mac, desk = desktop
    paths.data.mkdir(exist_ok=True, parents=True)
    untouched = tmp_path / "untouched"
    untouched.write_bytes(b"safe")
    file = paths.data / ".desktop-active"
    if kind == "symlink":
        file.symlink_to(untouched)
    elif kind == "hardlink":
        os.link(untouched, file)
    else:
        file.write_text("test")
        file.chmod(0o644)
    with pytest.raises((desk.LaunchError, OSError)), mac.instance(paths):
        pytest.fail("unsafe control path")
    assert untouched.read_bytes() == b"safe"


def test_browser_handoff_only_passes_temporary_path_and_no_automatic_copy(
    desktop, opened, tmp_path, monkeypatch, capsys
):
    mac, desk = desktop
    browser = tmp_path / "Synthetic.app"
    browser.mkdir()
    opened.entry.cancel()
    record = Mock(return_value=SimpleNamespace(stdout=str(browser)))
    monkeypatch.setattr(subprocess, "run", record)
    monkeypatch.setattr(mac.sys, "platform", "darwin")
    config = opened.context.state.config
    assert desk.open_desktop(opened.entry, config)
    assert desk.open_desktop(opened.entry, config)
    assert record.call_count == 2
    cmd = record.call_args.args[0]
    assert cmd[:3] == ["/usr/bin/open", "-a", str(browser)]
    from pathlib import Path

    path = Path(cmd[-1])
    assert path.is_file() and path.suffix == ".html"
    assert opened.secret not in str(record.call_args_list)
    assert body_for(path)[6:].decode() not in str(record.call_args_list)
    assert "pbcopy" not in str(record.call_args_list)
    desk.copy_invitation(config)
    assert record.call_count == 3 and record.call_args.args[0] == ["/usr/bin/pbcopy"]
    assert opened.secret not in capsys.readouterr().out


def test_failed_open_destroys_entry_without_clipboard(desktop, opened, monkeypatch):
    mac, desk = desktop
    opened.entry.cancel()
    browser = Mock(return_value=False)
    monkeypatch.setattr(mac, "show_page", browser)
    monkeypatch.setattr(
        desk, "copy_invitation", Mock(side_effect=AssertionError("unexpected clipboard"))
    )
    assert not desk.open_desktop(opened.entry, opened.context.state.config)
    assert not browser.call_args.args[0].exists() and not opened.entry.opening()
