"""Only synthetic image and bundle fixtures. No production inventory, apps or settings."""

import base64
import json
import struct
import subprocess
import zlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from library_support import call, wait
from test_app_discovery import allow, connect, install, sandbox, signed, write_history

from app.core.config import OWNER
from app.models.library import AppDiscovery
from app.tools import app_icons, histories, installed


def fixture_icon(width=80):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", width, 80, 8, 6, 0, 0, 0)
    raster = zlib.compress((b"\0" + b"\x19\x59\x48\xff" * width) * 80)
    return base64.b64encode(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raster) + chunk(b"IEND", b"")
    ).decode()


def test_icons_from_app_bundles_only_and_cli_cannot_replace_artwork(tmp_path, monkeypatch):
    apps = tmp_path / "Applications"
    bins = tmp_path / "bin"
    bins.mkdir()
    install(apps, "ChatGPT", "com.openai.codex")
    install(apps, "普通笔记")
    install(apps, "New AI")
    (apps / "Claude.app").symlink_to(apps / "普通笔记.app")
    for name in ("codex", "claude"):
        f = bins / name
        f.touch()
        f.chmod(0o700)
    icon = fixture_icon()

    def render(paths):
        assert sorted(p.name for p in paths.values()) == ["ChatGPT.app", "New AI.app"]
        return {"codex": icon}

    monkeypatch.setattr(histories, "location", lambda *_: pytest.fail("reading before consent"))
    results, partial = installed.scan([apps], [bins], icon_reader=render)
    assert not partial and results["codex"] == {"title": "ChatGPT · Codex", "icon": icon}
    assert results["claude"] == {"title": "Claude Code"} and len(results) == 3
    assert str(tmp_path) not in str(results)


def test_renderer_accepts_only_small_png_and_no_symlinks_or_scripts(tmp_path, monkeypatch):
    monkeypatch.setattr(app_icons.sys, "platform", "darwin")
    actual = tmp_path / "本地 AI's icon.app"
    actual.mkdir()
    alias = tmp_path / "Alias.app"
    alias.symlink_to(actual)
    other = tmp_path / "not_an_application"
    other.mkdir()
    expected = fixture_icon()
    command = Mock(return_value=SimpleNamespace(stdout=json.dumps([expected]).encode()))
    monkeypatch.setattr(subprocess, "run", command)
    assert app_icons.read({"real": actual, "shortcut": alias, "not": other}) == {"real": expected}
    args = command.call_args.args[0]
    assert args == ["/usr/bin/osascript", "-l", "JavaScript", "-e", app_icons.RENDER, "--", str(actual)]
    assert str(actual) not in app_icons.RENDER
    opts = command.call_args.kwargs
    assert opts["timeout"] <= 4 and opts["stderr"] == opts["stdin"] == subprocess.DEVNULL
    assert not opts.get("shell") and set(opts["env"]) == {"PATH", "HOME"}
    assert app_icons.validated(expected) == expected
    assert app_icons.validated(fixture_icon(32)) is None


@pytest.mark.parametrize(
    "unexpected",
    [
        None,
        True,
        {},
        "javascript:ignored",
        "data:image/svg+xml;base64,x",
        "https://invalid.example/",
        "A" * 46000,
        " " * 200,
        fixture_icon()[:-10] + "XXXX",
        base64.b64encode(b"x" * 512).decode(),
    ],
)
def test_invalid_artwork_falls_back_to_text(unexpected):
    assert app_icons.validated(unexpected) is None


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(),
        subprocess.TimeoutExpired("icon", 4),
        subprocess.CalledProcessError(1, "icon"),
    ],
)
def test_unavailable_renderer_preserves_candidates(tmp_path, monkeypatch, error):
    monkeypatch.setattr(app_icons.sys, "platform", "darwin")
    install(tmp_path, "Kimi")
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=error))
    names, partial = installed.scan([tmp_path], [], icon_reader=app_icons.read)
    assert names == {"kimi": {"title": "Kimi"}} and not partial


def test_app_icons_survive_restart_without_changing_authority_and_rescan_can_drop_them(
    paths, tmp_path, monkeypatch
):
    icon = fixture_icon()
    next_scan = Mock(return_value=({"codex": {"title": "ChatGPT · Codex", "icon": icon}}, False))
    write_history(tmp_path / "codex_history", "codex")
    monkeypatch.setattr(histories, "location", lambda k: tmp_path / k)
    with signed(sandbox(paths, next_scan)) as t:
        assert not next_scan.called
        allow(t)
        view = call(t, "discovery")
        assert view["apps"][0]["icon"] == icon and not call(t, "sources")
        assert "icon" not in call(t, "workspace") and str(tmp_path) not in str(view)
        connect(t, {"app": "codex", "mode": "native", "icon": icon}, status=422)
        saved = connect(t, "codex", automatic=False)["sources"][0]
        assert "icon" not in saved and wait(t, saved["recent"])["state"] == "done"
        before = call(t, "sources")
    with signed(sandbox(paths, next_scan)) as t:
        assert next_scan.call_count == 2 and call(t, "discovery")["apps"][0]["icon"] == icon
        next_scan.return_value = ({"codex": {"title": "ChatGPT · Codex"}}, False)
        updated = call(t, "discovery/rescan", "POST", version=4, confirm=True)
        assert updated["apps"][0]["icon"] is None
        assert call(t, "sources") == before
        with t.state.db() as db:
            assert icon not in str(db.get(AppDiscovery, OWNER).apps)


def test_upgrading_plain_titles_leaves_them_exactly_untouched_until_explicit_rescan(paths, monkeypatch):
    with signed(
        sandbox(paths, lambda _: ({"orca": "Orca", "claude": "Claude Code", "grok": "Grok Bot"}, False))
    ) as t:
        allow(t)
        call(t, "discovery", "PATCH", confirm=True, version=2)
        call(
            t,
            "discovery/scan",
            "PUT",
            confirm=True,
            version=2,
            enabled=False,
            locations=["system", "personal"],
        )
    scan = Mock(
        return_value=(
            {
                "orca": {"title": "Orca", "icon": fixture_icon()},
                "grok": {"title": "Different", "icon": fixture_icon()},
                "kimi": {"title": "Kimi"},
            },
            False,
        )
    )
    monkeypatch.setattr(installed, "installed_applications", scan)
    for _ in range(2):
        with signed(sandbox(paths, scan)) as t:
            view = call(t, "discovery")
            assert view["version"] == 3 and view["dismissed"] and not view["scan_enabled"]
            assert [a["title"] for a in view["apps"]] == ["Orca", "Claude Code", "Grok Bot"]
            assert [a["icon"] for a in view["apps"]] == [None, None, None]
            assert not scan.called
            assert not call(t, "sources")
    with signed(sandbox(paths, scan)) as t:
        updated = call(
            t, "discovery/scan", "PUT", version=3, confirm=True, enabled=True, locations=["system"]
        )
        assert updated["dismissed"] and updated["version"] == 4
        assert [a["icon"] for a in updated["apps"]] == [fixture_icon(), fixture_icon(), None]
        assert not call(t, "sources")
    assert scan.call_count == 1
