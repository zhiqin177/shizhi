"""Only synthetic app bundles and local fixtures; no discovery test needs a host application."""

import json
import plistlib
import sqlite3
from contextlib import closing, contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import zstandard
from alembic.config import Config as AlembicConfig
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, grant, sync, wait, write_export
from sqlalchemy import URL, create_engine, func, select
from test_native_deliveries import NINE, direct, fixture_blob

from alembic import command
from app.core.config import BACKEND, OWNER, Config
from app.core.errors import AppError
from app.main import create_app
from app.models.library import AppDiscovery, Source, SyncRun
from app.services import discovery, scheduler
from app.services.research import digest
from app.tools import conversations, histories, installed

QUESTION = "什么是检索增强生成？"
ANSWER = "先检索支持材料，再结合检索结果生成回答。"
PRIVATE = "不应收录的内部信息"
UID = "abc12345-1234-4567-abcd-123456789012"
MENU = {k: v.title for k, v in installed.DIRECT.items()} | {"kimi": "Kimi", "doubao": "豆包"}


def sandbox(paths, scan, *, demo=False):
    return create_app(
        paths,
        accounts=FakeAccounts(),
        generate=lambda *_: pytest.fail("unexpected AI call"),
        discoverer=scan,
        demonstration=demo,
        legacy_ui=False,
    )


@contextmanager
def signed(app):
    with open_client(app) as client:
        sign_in(client)
        yield SimpleNamespace(client=client, state=app.state)


def allow(t):
    state = call(t, "workspace")
    assert "discovery_count" not in state
    return call(
        t,
        "discovery/scan",
        "PUT",
        version=state["discovery_prompt"],
        confirm=True,
        enabled=True,
        locations=["system", "personal"],
    )


@pytest.fixture
def owner(paths, tmp_path, monkeypatch):
    monkeypatch.setattr(histories, "location", lambda k: tmp_path / k)
    with signed(sandbox(paths, lambda _: (MENU, False))) as t:
        allow(t)
        yield t


def install(folder, name, bundle=""):
    entry = folder / (name + ".app") / "Contents"
    entry.mkdir(parents=True)
    (entry / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleIdentifier": bundle, "CFBundleDisplayName": "ignored"})
    )
    return entry


def connect(t, *choices, version=2, status=201, automatic=True, confirm=True):
    return call(
        t,
        "discovery/connect",
        "POST",
        status,
        version=version,
        confirm=confirm,
        automatic=automatic,
        choices=[{"app": c, "mode": "native"} if isinstance(c, str) else c for c in choices],
    )


def write_history(root, app):
    human = {"role": "user", "content": QUESTION, "id": "q"}
    bot = {"role": "assistant", "content": ANSWER, "id": "a"}
    ignored = {"role": "tool", "content": PRIVATE}

    def text(t, k):
        return [{"type": k, "text": t}]

    rows = [human, ignored, bot]
    if app == "codex":
        f = root / "2026/12/18" / ("rollout-2026-12-18T09-00-00-" + UID + ".jsonl")

        def codex(message, **extra):
            return {"type": "response_item", "payload": {"type": "message", **message, **extra}}

        rows = [
            {"type": "turn_context", "payload": {"turn_id": "t"}},
            codex({"role": "developer", "content": PRIVATE}),
            codex(human, content=text(QUESTION, "input_text")),
            {"type": "event_msg", "payload": {"type": "user_message", "message": QUESTION}},
            codex(bot, phase="commentary", content=PRIVATE),
            {"type": "response_item", "payload": {"type": "reasoning", "text": PRIVATE}},
            codex(bot, phase="final_answer", content=text(ANSWER, "output_text")),
        ]
    elif app == "claude":
        f = root / "project" / (UID + ".jsonl")
        rows = [
            {"type": "user", "uuid": "q", "message": human},
            {
                "type": "assistant",
                "uuid": "b",
                "parentUuid": "q",
                "isSidechain": True,
                "message": {**bot, "content": PRIVATE},
            },
            {
                "type": "assistant",
                "uuid": "a",
                "parentUuid": "q",
                "message": {
                    **bot,
                    "content": [
                        {"type": "thinking", "thinking": PRIVATE},
                        {"type": "text", "text": ANSWER},
                    ],
                },
            },
        ]
    elif app == "workbuddy":
        f = root / "project" / (UID + ".jsonl")
        rows = [
            {**human, "content": text(QUESTION, "input_text"), "type": "message", "requestId": "r"},
            ignored,
            {
                **bot,
                "parentId": "q",
                "content": text(ANSWER, "output_text"),
                "status": "completed",
                "type": "message",
            },
        ]
    elif app == "deepseek":
        f = root / "sample" / "s1" / "session.v4.jsonl.zstd"
        rows = [
            {"type": "session", "createdAt": 1},
            {"type": "entry", "data": {**human, "content": text(QUESTION, "text")}},
            {
                "type": "entry",
                "data": {
                    "message": {**bot, "content": text(PRIVATE, "reasoning") + text(ANSWER, "text")}
                },
            },
        ]
    elif app == "gemini":
        f = root / "project" / "chats" / "session-2026-12-18.json"
        rows = [
            {
                "messages": [
                    {"type": "user", "content": QUESTION},
                    ignored,
                    {"type": "gemini", "content": ANSWER},
                ]
            }
        ]
    elif app == "qwen":
        f = root
        with closing(sqlite3.connect(f)) as db, db:
            db.executescript("""CREATE TABLE chats(id TEXT,deleted_at INTEGER);
                INSERT INTO chats VALUES ('A',NULL),('discard',2);
                CREATE TABLE messages(id TEXT,sub_chat_id TEXT,chat_id TEXT,sequence INTEGER,
                role TEXT,parts TEXT,created_at INTEGER,updated_at INTEGER);
                CREATE TABLE app_settings(private_value TEXT);""")
            for i, item in enumerate(
                [human, ignored, bot, {**human, "id": "hidden", "content": "什么是隐藏问题？"}]
            ):
                db.execute(
                    "insert into messages values(?,?,?,?,?,?,?,?)",
                    (
                        item["id"] if "id" in item else "t",
                        "s",
                        "discard" if i == 3 else "A",
                        i,
                        item["role"],
                        json.dumps(text(item["content"], "text")),
                        1730000000 + i,
                        1730000000 + i,
                    ),
                )
        return f
    else:
        raise AssertionError(app)
    f.parent.mkdir(parents=True, exist_ok=True)
    lines = [(json.dumps(row, ensure_ascii=False) + "\n").encode() for row in rows]
    if app == "deepseek":
        lines = [zstandard.ZstdCompressor().compress(line) for line in lines]
    f.write_bytes(b"".join(lines))
    return f


def test_inventory_has_no_access_to_private_history_or_other_files(tmp_path, monkeypatch):
    apps = tmp_path / "Applications"
    bins = tmp_path / "bin"
    bins.mkdir()
    install(apps, "ChatGPT", "com.openai.codex")
    install(apps, "Safe AI")
    install(apps, "Finder")
    install(apps, "Keynote Creator Studio")
    install(apps, "翻译助手", "com.bot.neotix.doubao")
    install(apps, "Grok Bot")
    install(apps, "Claude").joinpath("Info.plist").write_bytes(b"<bad xml!")
    (apps / "Kimi.app").symlink_to(apps / "Finder.app")
    program = bins / "codex"
    program.write_text("exit 1")
    program.chmod(0o700)
    (bins / "claude").symlink_to(program)
    observed = []
    read = installed.read_bytes

    def check(p, *a):
        assert p.is_relative_to(apps) and p.name == "Info.plist"
        observed.append(p)
        return read(p, *a)

    monkeypatch.setattr(installed, "read_bytes", check)
    monkeypatch.setattr(histories, "location", lambda *_: pytest.fail("read before grant"))
    found, partial = installed.scan([apps], [bins])
    assert not partial and len(observed) == 7
    assert set(found.values()) == {
        "ChatGPT · Codex",
        "Safe AI",
        "豆包",
        "Grok Bot",
        "Claude Code",
        "Claude",
    }
    assert str(tmp_path) not in str(found)
    assert installed.scan([tmp_path / "missing"], []) == ({}, False)


def test_scan_is_once_per_enabled_start_and_rescan_does_not_open_files(paths, monkeypatch):
    calls = []

    def scan(locations):
        calls.append(locations)
        return ({"codex": "Codex"} if len(calls) <= 3 else MENU, False)

    monkeypatch.setattr(histories, "location", lambda *_: pytest.fail("read before grant"))
    for attempt in range(2):
        with signed(sandbox(paths, scan)) as t:
            if not attempt:
                assert not calls
                allow(t)
            assert call(t, "workspace")["discovery_count"] == 1
            assert call(t, "discovery")["apps"][0]["key"] == "codex"
            assert not call(t, "sources")
    assert calls == [("system", "personal")] * 2
    with signed(sandbox(paths, scan)) as t:
        updated = call(t, "discovery/rescan", "POST", version=4, confirm=True)
        assert updated["version"] == 5 and len(updated["apps"]) == len(MENU)
        assert connect(t, "codex", status=409)["error"]["code"] == "stale_version"
        call(t, "discovery", "PATCH", confirm=True, version=5)
    with signed(sandbox(paths, scan)) as t:
        assert "discovery_count" not in call(t, "workspace")
        assert call(t, "discovery")["dismissed"]
        assert not call(t, "sources") and calls == [("system", "personal")] * 5
        with pytest.raises(AppError):
            discovery.report(t.state, "nobody")


def test_demo_and_logged_out_never_receive_inventory(paths):
    with signed(sandbox(paths, lambda _: pytest.fail("scan happened"), demo=True)) as t:
        call(t, "discovery", status=403)
        call(t, "discovery/rescan", "POST", 403, version=1, confirm=True)
        connect(t, "codex", status=403)
    with open_client(sandbox(paths, lambda _: ({}, False))) as client:
        for uri in ["discovery", "sources"]:
            assert client.get("/api/v1/" + uri).status_code == 401
        assert client.post("/api/v1/discovery/connect", json={}).status_code == 401


@pytest.mark.parametrize("confirm", [False, None, 1, "true", "yes"])
def test_confirmation_is_strict(owner, confirm):
    connect(owner, "codex", confirm=confirm, status=422)
    assert not call(owner, "sources")


@pytest.mark.parametrize(
    "choices",
    [
        [],
        ["codex", "codex"],
        ["absent"],
        ["kimi"],
        ["codex", "doubao"],
        [{"app": "codex", "mode": "native", "location": "/"}],
        [{"app": "other", "name": "Other", "mode": "native"}],
        [{"app": "codex", "mode": "ai_folder", "location": "/"}],
        [{"app": "../", "mode": "native"}],
        [{"app": "codex", "mode": "native", "name": "Orca"}],
        [{"app": "codex", "mode": "native", "kind": "orca"}],
        [{"app": "codex", "mode": "native", "project_id": "a" * 32}],
        [{"app": "kimi", "mode": "ai_file", "location": "/etc/passwd"}],
    ],
)
def test_rejects_unapproved_locations_and_modes(owner, choices):
    connect(owner, *choices, status=422)
    assert not call(owner, "sources")
    assert call(owner, "discovery")["version"] == 2


@pytest.mark.parametrize("app", ["codex", "claude", "deepseek", "workbuddy", "gemini", "qwen"])
def test_selected_native_application_only(owner, tmp_path, app, monkeypatch):
    f = write_history(tmp_path / (app + "_history"), app)
    original = f.read_bytes()
    seen = []

    def local(kind):
        seen.append(kind)
        assert kind == app + "_history"
        return tmp_path / kind

    monkeypatch.setattr(histories, "location", local)
    app_key = "gemini_cli" if app == "gemini" else app
    saved = connect(owner, app_key)["sources"][0]
    result = wait(owner, saved["recent"])
    assert result["state"] == "done" and result["stats"]["added"] == 1, result
    source = call(owner, "sources")[0]
    assert source["app_key"] == app_key and source["automatic"]
    assert source["collected"] == {"total": 1, "answered": 1}
    assert seen == [app + "_history"]
    cards = call(owner, "library", source=app)
    assert cards["total"] == 1 and QUESTION in str(cards) and ANSWER in str(cards)
    assert PRIVATE not in str(cards) and "隐藏问题" not in str(cards)
    assert sync(owner, source)["checked"] == 0
    assert connect(owner, app_key, version=3, status=409)["error"]["code"] == "already_selected"
    assert f.read_bytes() == original and call(owner, "jobs")["jobs"] == []
    paused = call(
        owner, "sources/" + source["id"], "PATCH", enabled=False, automatic=False, **consent(source)
    )
    before = len(seen)
    owner.state.scheduler.check_due()
    call(owner, "discovery/rescan", "POST", confirm=True, version=3)
    assert not paused["enabled"] and len(seen) == before
    assert len(call(owner, "sources")) == 1 and not call(owner, "sources")[0]["enabled"]


def choice(item, app="kimi", **extra):
    return dict(app=app, mode="ai_folder" if item.is_dir() else "ai_file", location=str(item), **extra)


def turns(q=QUESTION, a=ANSWER):
    return [{"role": "user", "content": q}, {"role": "assistant", "content": a}]


def test_legacy_source_routes_cannot_bypass_discovery(owner, tmp_path):
    for kind in ("codex_history", "qwen_history", "ai_file", "ai_folder", "deepseek_history"):
        grant(owner, kind, tmp_path / "export.json" if "ai_" in kind else None, status=422)
    for value in (1, "yes", None):
        connect(owner, "claude", automatic=value, status=422)
    connect(owner, "grok", automatic=False, status=422)
    assert call(owner, "sources") == []


def test_last_invalid_path_rolls_back_every_grant_and_task(owner, tmp_path, monkeypatch):
    opener = Mock(side_effect=AssertionError("no partial dispatch"))
    monkeypatch.setattr(owner.state.scheduler, "dispatch", opener)
    export = write_export(tmp_path / "talk.json", turns())
    error = connect(owner, "codex", choice(export), choice(export, "doubao"), status=409)
    assert error["error"]["code"] == "already_selected"
    assert not call(owner, "sources") and not opener.called
    with owner.state.db() as db:
        assert not db.scalar(select(func.count()).select_from(SyncRun))
        row = db.get(AppDiscovery, OWNER)
        assert not row.dismissed and row.version == 2
    folder = tmp_path / "inbox"
    folder.mkdir()
    file = write_export(folder / "talk.json", turns())
    assert (
        connect(owner, choice(folder), choice(file, "doubao"), status=409)["error"]["code"]
        == "scope_overlap"
    )
    assert not call(owner, "sources") and not opener.called


def test_rescan_failed_and_removed_do_not_revoke_or_duplicate(owner, tmp_path):
    f = write_history(tmp_path / "codex_history", "codex")
    response = connect(owner, "codex", automatic=False)
    assert wait(owner, response["sources"][0]["recent"])["state"] == "done"
    prior = call(owner, "sources")
    assert not prior[0]["automatic"]
    owner.state.discoverer = Mock(side_effect=PermissionError("denied"))
    assert (
        call(owner, "discovery/rescan", "POST", 503, version=3, confirm=True)["error"]["code"]
        == "scan_unavailable"
    )
    assert call(owner, "discovery")["version"] == 3
    owner.state.discoverer = lambda _: ({}, False)
    assert not call(owner, "discovery/rescan", "POST", confirm=True, version=3)["apps"]
    connect(owner, "codex", version=4, status=422)
    assert call(owner, "sources") == prior
    f.unlink()
    stats = sync(owner, prior[0], "failed")
    assert stats["issues"] == ["missing_history"]
    assert call(owner, "library")["total"] == 1


def test_manual_unknown_application_and_empty_scan(paths, tmp_path, monkeypatch):
    def offline(_):
        raise OSError("folder missing")

    export = write_export(tmp_path / "研究.json", turns())
    with signed(sandbox(paths, offline)) as t:
        allow(t)
        view = call(t, "discovery")
        assert not view["apps"] and view["partial"] and call(t, "workspace")["discovery_count"] == 0
        for name in [" ", "file://x", "/tmp/Test", "one\ntwo", "X" * 37]:
            connect(t, choice(export, "other", name=name), status=422)
        with monkeypatch.context() as patch:
            response = SimpleNamespace(stdout=(str(export) + "\n").encode())
            picker = Mock(return_value=response)
            patch.setattr("app.services.sources.subprocess.run", picker)
            patch.setattr(scheduler, "read_bytes", lambda *_: pytest.fail("picker must not read"))
            assert call(t, "sources/pick", "POST", kind="ai_file") == {"location": str(export)}
            assert picker.call_args.args[0][0] == "/usr/bin/osascript"
            assert not call(t, "sources") and not call(t, "library")["total"]
        added = connect(t, choice(export, "other", name="未识别 AI"), automatic=False)["sources"][0]
        assert added["label"] == "未识别 AI · 导出文件"
        assert not added["automatic"] and added["enabled"]
        assert wait(t, added["recent"])["state"] == "done"
        rows = call(t, "library", source="ai")
        assert rows["total"] == 1 and ANSWER in str(rows) and "研究.json" in str(rows)
        assert str(tmp_path) not in str(rows) and not call(t, "projects")["projects"]
        assert "discovery_count" not in call(t, "workspace")


def test_folder_reads_only_normal_direct_files_and_no_credentials(owner, tmp_path, monkeypatch):
    folder = tmp_path / "exports"
    folder.mkdir()
    (folder / "inner").mkdir()
    write_export(folder / "inner/ignored.json", turns("什么是隐藏问题？", PRIVATE))
    (folder / "archive.md").write_text("# 虚构研究材料\n公开测试摘要")
    write_export(folder / "fixture.json", turns())
    (folder / "token.json").write_text(PRIVATE)
    (folder / ".hidden.txt").write_text(PRIVATE)
    (folder / "图像.png").write_text(PRIVATE)
    (folder / "linked.txt").symlink_to(folder / "inner/ignored.json")
    read = scheduler.read_bytes
    seen = []

    def probe(p, *args):
        seen.append(p.name)
        assert p.parent == folder
        return read(p, *args)

    monkeypatch.setattr(scheduler, "read_bytes", probe)
    source = connect(owner, choice(folder))["sources"][0]
    run = wait(owner, source["recent"])
    assert run["state"] == "partial" and run["stats"]["added"] == 2, run
    assert {"unsafe_file", "unsupported"}.issubset(run["stats"]["issues"])
    assert set(seen) == {"archive.md", "fixture.json"}
    assert call(owner, "sources")[0]["collected"] == {"total": 2, "answered": 1}
    cards = call(owner, "library")
    assert cards["total"] == 2 and PRIVATE not in str(cards) and "隐藏问题" not in str(cards)
    assert (
        call(owner, "library", source="reports")["total"] == 1
        and call(owner, "library", source="ai")["total"] == 1
    )
    again = sync(owner, source, "partial")
    assert again["checked"] == 0 and again["failed"] == 3 and "unsafe_file" in again["issues"]
    (folder / "second.ndjson").write_text(
        "\n".join(map(json.dumps, turns("什么是向量检索？", "查找语义相近的向量。")))
    )
    assert sync(owner, source, "partial")["added"] == 1 and call(owner, "library")["total"] == 3


@pytest.mark.parametrize(
    "name",
    [
        "credentials.json",
        "cookie.txt",
        "token.json",
        "profile.json",
        "api_key.json",
        "密码.txt",
        "config.json",
        "settings.json",
        "密钥.md",
    ],
)
def test_forbidden_export_names_rejected_before_grant(owner, tmp_path, name):
    f = write_export(tmp_path / name, turns())
    assert connect(owner, choice(f), status=422)["error"]["code"] == "unsafe_file"
    assert not call(owner, "sources")


def test_manual_export_symlinks_and_replacement(owner, tmp_path):
    export = write_export(tmp_path / "turns.json", turns())
    pointer = tmp_path / "report.json"
    pointer.symlink_to(export)
    connect(owner, choice(pointer), status=422)
    source = connect(owner, choice(export))["sources"][0]
    assert wait(owner, source["recent"])["state"] == "done"
    export.unlink()
    other = write_export(tmp_path / "other.json", turns("为什么不能访问？", PRIVATE))
    export.symlink_to(other)
    assert sync(owner, source, "failed")["issues"] == ["invalid_path"]
    assert PRIVATE not in str(call(owner, "library"))


def test_scoped_native_read_skips_shortcuts_and_unsupported_items(owner, tmp_path):
    f = write_history(tmp_path / "claude_history", "claude")
    secret = write_export(tmp_path / "secret.json", turns("什么是隐藏问题？", PRIVATE))
    (f.parent / "settings.jsonl").write_text(PRIVATE)
    (f.parent / ("f" + UID[1:] + ".jsonl")).symlink_to(secret)
    (f.parent / "subagents").mkdir()
    (f.parent / "subagents" / f.name).write_bytes(secret.read_bytes())
    added = connect(owner, "claude")["sources"][0]
    run = wait(owner, added["recent"])
    assert run["state"] == "partial" and "unsafe_file" in run["stats"]["issues"]
    assert run["stats"]["added"] == 1 and PRIVATE not in str(call(owner, "library"))


def test_native_batch_once_only_and_pause_survives_restart(paths, tmp_path, monkeypatch):
    for name in ("claude", "workbuddy", "codex"):
        write_history(tmp_path / (name + "_history"), name)
    occurred = []

    def path(kind):
        occurred.append(kind)
        return tmp_path / kind

    monkeypatch.setattr(histories, "location", path)
    with signed(sandbox(paths, lambda _: (MENU, False))) as t:
        allow(t)
        old = grant(t, "orca", automatic=False)
        created = connect(t, "codex", "workbuddy")
        assert len(created["sources"]) == 2 and created["version"] == 3
        for item in created["sources"]:
            assert wait(t, item["recent"])["state"] == "done"
            call(t, "sources/" + item["id"], "PATCH", enabled=False, automatic=False, **consent(item))
        connect(t, "claude", status=409)
        assert sorted(occurred) == ["codex_history", "workbuddy_history"]
        known = call(t, "sources")
        assert len(known) == 3 and next(s for s in known if s["id"] == old["id"]) == old
        assert not call(t, "projects")["projects"]
        call(
            t,
            "discovery/scan",
            "PUT",
            version=3,
            enabled=False,
            locations=["system", "personal"],
            confirm=True,
        )
    with signed(sandbox(paths, lambda _: pytest.fail("no rescan on restart"))) as t:
        t.state.scheduler.check_due()
        assert call(t, "sources") == known
        assert call(t, "discovery")["dismissed"]
        assert len(occurred) == 2
        current = next(s for s in known if s["kind"] == "codex_history")
        assert (
            call(t, "sources/" + current["id"] + "/sync", "POST", 409, **consent(current))["error"][
                "code"
            ]
            == "paused"
        )
        restored = call(
            t, "sources/" + current["id"], "PATCH", enabled=True, automatic=False, **consent(current)
        )
        assert sync(t, restored)["checked"] == 0
        assert occurred[-1] == "codex_history"


def test_grok_added_through_discovery_remains_day_only(owner, tmp_path, monkeypatch):
    path = tmp_path / "cache"
    path.mkdir()
    fixture_blob(path, "daily", {"entries": [direct("普通聊天", id="other"), direct()]})
    calls = []

    def location(kind):
        calls.append(kind)
        return path

    monkeypatch.setattr(conversations, "local_location", location)
    monkeypatch.setattr(owner.state.scheduler, "clock", lambda: NINE - 1000)
    saved = connect(owner, "grok")["sources"][0]
    assert saved["kind"] == "grok_daily" and saved["recent"] is None
    assert calls == []
    monkeypatch.setattr(owner.state.scheduler, "clock", lambda: NINE)
    owner.state.scheduler.check_due()
    last = call(owner, "sources")[0]["recent"]
    assert wait(owner, last)["state"] == "done" and calls == ["grok"]
    assert call(owner, "library", source="grok_daily")["total"] == 1
    assert not call(owner, "library", source="grok")["total"]
    assert "普通聊天" not in str(call(owner, "library"))


def test_0004_two_source_upgrade_keeps_switches_and_cursors(paths):
    Config(paths)
    file = paths.data / "shizhi.sqlite3"
    engine = create_engine(URL.create("sqlite", database=str(file)))
    migration = AlembicConfig()
    migration.set_main_option("script_location", str(BACKEND / "alembic"))
    with engine.begin() as db:
        migration.attributes["connection"] = db
        command.upgrade(migration, "0004_insights")
        for i, kind in enumerate(("orca", "grok_daily")):
            db.exec_driver_sql(
                """INSERT INTO sources(id,owner_id,created_at,version,updated_at,kind,identity,label,location,enabled,automatic,checkpoint)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    str(i + 1) * 32,
                    OWNER,
                    100,
                    7,
                    100,
                    kind,
                    digest("native", kind),
                    kind,
                    "",
                    0,
                    0,
                    json.dumps({"cursor": "saved"}),
                ),
            )
    engine.dispose()
    with signed(sandbox(paths, lambda _: (MENU, False))) as t:
        allow(t)
        rows = call(t, "sources")
        assert len(rows) == 2 and {x["app_key"] for x in rows} == {"orca", "grok"}
        assert all(not x["enabled"] and not x["automatic"] and x["version"] == 7 for x in rows)
        with t.state.db() as db:
            assert all(g.checkpoint == {"cursor": "saved"} for g in db.scalars(select(Source)))
        assert connect(t, "orca", status=409)["error"]["code"] == "already_selected"
        assert call(t, "sources") == rows
