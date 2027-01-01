"""Synthetic application histories and real local HTTP handlers. No host application or user data."""

import json
import os

import pytest
from library_support import call, consent, wait
from test_app_discovery import MENU, allow, sandbox, signed
from test_first_use import native, once
from test_project_choices import pending
from test_project_daily import local
from test_project_index import API, act, code, counts, pick

from app.core.config import OWNER
from app.models.library import Source
from app.repositories.owned import writing
from app.tools import conversations, histories, orca_catalog, project_folder
from app.tools import project_hints as tool

NOW = local("2026-12-31 19:00")
PRIVATE = "PRIVATE-CONTENT-NOT-FOR-PROJECTS"


def record(base, app, folder, num=1, *, age=0, fields=None):
    key = f"fe120024-1111-2222-3333-{num:012x}"
    path = base / (app + "_history")
    if app == "codex":
        path = path / "2026/12/31" / f"rollout-2026-12-31T11-11-11-{key}.jsonl"
        head = {"type": "session_meta", "payload": {"cwd": str(folder), "id": key, "source": "cli"}}
    else:
        path = path / "project" / f"{key}.jsonl"
        head = {"type": "user", "sessionId": key, "cwd": str(folder), "message": {"content": PRIVATE}}
    if fields is not None:
        head = fields
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(head, ensure_ascii=False) + "\n")
    stamp = (NOW - age) * 1_000_000
    os.utime(path, ns=(stamp, stamp))
    return path


def recognize(t, rows, status=200, **fields):
    return call(
        t,
        API + "/recognize",
        "POST",
        status,
        **{
            "confirm": True,
            "scope": "selected_projects_once",
            "sources": [{"source_id": r["id"], "version": r["version"]} for r in rows],
            **fields,
        },
    )


def selected(hints):
    return [
        {v: item[v] for v in ("id", "source_id", "version")}
        for group in hints["groups"]
        for item in group["items"]
    ]


def resolve(t, root, hints, status=200):
    grouped = {}
    for h in hints:
        grouped.setdefault(
            h["source_id"], {"source_id": h["source_id"], "version": h["version"], "ids": []}
        )["ids"].append(h["id"])
    packed = list(grouped.values())
    assert len(json.dumps({"selected": packed, **consent(root)}).encode()) < 8192
    return call(t, API + "/" + root["id"] + "/match", "POST", status, **consent(root), selected=packed)


@pytest.fixture
def user_app(paths, tmp_path, monkeypatch):
    def guard(*a, **kw):
        pytest.fail("attempted an unrequested provider, native picker, or project folder scan")

    monkeypatch.setattr(histories, "location", lambda k: tmp_path / k)
    monkeypatch.setattr(conversations, "local_location", guard)
    monkeypatch.setattr(conversations, "require_orca_index", guard)
    monkeypatch.setattr(orca_catalog, "read_fields", guard)
    monkeypatch.setattr(project_folder, "select_folder", guard)
    monkeypatch.setattr(project_folder, "select_root", guard)
    with signed(sandbox(paths, lambda _: (MENU, False))) as t:
        monkeypatch.setattr(t.state.scheduler, "clock", lambda: NOW)
        t.discovered = allow(t)
        yield t


def start(t, *apps, status=201, **extra):
    return call(
        t,
        "discovery/connect",
        "POST",
        status,
        **{
            **consent(t.discovered),
            "run_once": True,
            "recognize_projects": True,
            "choices": [native(key) for key in apps],
            **extra,
        },
    )


def test_grant_then_auto_group_confirm_once_and_keep_other_apps_closed(user_app, tmp_path, monkeypatch):
    t = user_app
    folder = tmp_path / "我的产品"
    a = code(folder, "云舟笔记")
    b = code(folder, "行旅地图", "src/trip.js")
    code(folder, "未勾选", "app/home.ts")
    record(tmp_path, "codex", a, 1, age=9000)
    record(tmp_path, "codex", a, 2, age=200)
    record(tmp_path, "claude", a, 1, age=3000)
    record(tmp_path, "claude", b, 2, age=1100)
    record(tmp_path, "workbuddy", folder / "不能展示")
    visited = []

    def limited(kind):
        visited.append(kind)
        assert kind in ("codex_history", "claude_history")
        return tmp_path / kind

    monkeypatch.setattr(histories, "location", limited)
    with monkeypatch.context() as patch:
        patch.setattr(project_folder, "scan_root", lambda *_: pytest.fail("no project grant yet"))
        response = start(t, "claude", "codex")
    assert set(visited) == {"codex_history", "claude_history"}
    assert len(response["sources"]) == 2
    assert all(wait(t, row["recent"])["state"] in {"done", "partial"} for row in response["sources"])
    hints = response["projects"]
    assert hints["schema_version"] == "project.hints.v1" and not hints["partial"]
    assert [i["status"] for i in hints["providers"]] == ["found", "found"]
    assert [g["name"] for g in hints["groups"]] == ["云舟笔记", "行旅地图"]
    assert [g["latest_at"] for g in hints["groups"]] == [NOW - 200, NOW - 1100]
    assert [i["label"] for g in hints["groups"] for i in g["items"]] == [
        "云舟笔记 · Codex",
        "云舟笔记 · Claude Code",
        "行旅地图",
    ]
    assert [i["latest_at"] for g in hints["groups"] for i in g["items"]] == [
        NOW - 200,
        NOW - 3000,
        NOW - 1100,
    ]
    assert str(tmp_path) not in str(hints) and PRIVATE not in str(hints)
    assert not call(t, "projects")["projects"] and counts(t) == [0, 0, 0]
    again = recognize(t, response["sources"])
    assert again == hints
    assert counts(t) == [0, 0, 0] and pending(t) == 0
    # Exact path reconciliation only happens after a real, separate picker decision.
    root = pick(t, monkeypatch, folder)
    values = selected(hints)[:2]
    result = resolve(t, root, values)
    (hit,) = result["matches"]
    assert not result["unmatched"] and hit["review"] == "eligible"
    assert hit["hint_ids"] == [i["id"] for i in values]
    assert next(e["name"] for e in root["entries"] if e["id"] == hit["entry_id"]) == "云舟笔记"
    assert not call(t, "projects")["projects"]
    updated = act(t, root, "follow", follow=True, entry_ids=[hit["entry_id"]], daily_at="09:00")
    assert (
        act(t, root, "follow", 409, follow=True, entry_ids=[hit["entry_id"]], daily_at="09:00")
        == "stale_version"
    )
    (item,) = call(t, "reading/projects")["projects"]
    assert (
        item["name"] == "云舟笔记" and item["following"] and item["folder_check"]["state"] == "verified"
    )
    assert counts(t) == [1, 3, 1] and pending(t) == 2
    assert not item["stage"] and not item["due"] and not item["next_step"]
    assert resolve(t, updated, values)["matches"][0]["review"] == "linked"
    (plan,) = call(t, API + "/daily")["roots"]
    assert plan["mode"] == "daily" and plan["at"] == "09:00"
    assert all(not s["automatic"] for s in call(t, "sources"))
    assert not t.state.accounts.calls


def test_same_name_distinct_directories_and_same_app_repeats_need_review(
    user_app, tmp_path, monkeypatch
):
    t = user_app
    parent = tmp_path / "我的产品"
    a = code(parent / "第一组" / "projects", "同名产品")
    b = code(parent / "第二组" / "projects", "同名产品", "src/canvas.ts")
    c = tmp_path / "第三组" / "同名产品"
    record(tmp_path, "codex", a, 1, age=1000)
    record(tmp_path, "codex", b, 2, age=1000)
    record(tmp_path, "claude", c, 3, age=1000)
    out = start(t, "claude", "codex")
    hints = out["projects"]
    (group,) = hints["groups"]
    assert len(group["items"]) == 3
    assert len({r["id"] for r in group["items"]}) == len({r["label"] for r in group["items"]}) == 3
    assert recognize(t, out["sources"][::-1])["groups"] == hints["groups"]
    root = pick(t, monkeypatch, parent)
    result = resolve(t, root, selected(hints))
    assert len(result["matches"]) == 2 and len(result["unmatched"]) == 1
    assert result["unmatched"] == [i["id"] for i in group["items"] if i["app"] == "claude"]
    assert all(len(i["hint_ids"]) == 1 and i["review"] == "individual" for i in result["matches"])
    ids = [r["entry_id"] for r in result["matches"]]
    assert act(t, root, "follow", 409, entry_ids=ids, follow=True, daily_at=None) == "stale_preview"
    assert counts(t) == [1, 2, 0]
    assert not call(t, "projects")["projects"] and not c.exists()


def test_opt_in_is_literal_legacy_and_installation_only_do_not_recognize(
    user_app, monkeypatch, tmp_path
):
    t = user_app
    monkeypatch.setattr(tool, "read", lambda *_: pytest.fail("no project reading grant"))
    for fields in [
        {"recognize_projects": 1},
        {"recognize_projects": "true"},
        {"confirm": False},
        {"run_once": False},
        {"location": "/not-allowed"},
        {"project_source": "codex"},
        {
            "choices": [
                {"app": "claude", "mode": "ai_file", "location": "x", "schedule": {"mode": "manual"}}
            ]
        },
    ]:
        start(t, "claude", status=422, **fields)
    assert not call(t, "sources")
    record(tmp_path, "claude", tmp_path / "云舟笔记")
    response = once(t, t.discovered, native("claude"))
    assert set(response) == {"version", "sources"}
    assert len(response["sources"]) == 1
    assert counts(t) == [0, 0, 0]
    start(t, "codex", status=409)
    assert not call(t, "projects")["projects"]


def test_grant_revoked_during_read_discards_entire_result(user_app, monkeypatch, tmp_path):
    t = user_app
    record(tmp_path, "codex", tmp_path / "不可泄露")
    (row,) = once(t, t.discovered, native("codex"))["sources"]
    wait(t, row["recent"])
    original = tool.read

    def revoked(*args):
        data = original(*args)
        with writing(t.state.db) as db:
            src = db.get(Source, row["id"])
            assert src.owner_id == OWNER
            src.enabled = False
            src.touch()
        return data

    monkeypatch.setattr(tool, "read", revoked)
    err = recognize(t, [row], 409)
    assert err["error"]["code"] == "stale_version" and "不可泄露" not in str(err)
    monkeypatch.setattr(tool, "read", lambda *_: pytest.fail("revoked grant"))
    assert recognize(t, call(t, "sources"), 409)["error"]["code"] == "project_source_unavailable"
    assert counts(t) == [0, 0, 0]


def test_permission_selection_is_exact_and_errors_precede_io(user_app, tmp_path, monkeypatch):
    t = user_app
    record(tmp_path, "claude", tmp_path / "航海")
    (src,) = once(t, t.discovered, native("claude"))["sources"]
    monkeypatch.setattr(tool, "read", lambda *_: pytest.fail("invalid request"))
    for rows, status, fields in [
        ([], 422, {}),
        ([src, src], 422, {}),
        ([src], 422, {"confirm": 1}),
        ([src], 422, {"scope": "all"}),
        ([src], 422, {"location": "untrusted"}),
        ([src, dict(src, id="0" * 32)], 404, {}),
        ([dict(src, version=19)], 409, {}),
    ]:
        recognize(t, rows, status, **fields)


def test_a_broken_app_does_not_erase_the_remaining_group(user_app, tmp_path):
    t = user_app
    record(tmp_path, "claude", tmp_path / "小树")
    result = start(t, "codex", "claude")
    assert result["projects"]["partial"]
    assert [r["status"] for r in result["projects"]["providers"]] == ["unavailable", "found"]
    assert [g["name"] for g in result["projects"]["groups"]] == ["小树"]
    assert [s["app_key"] for s in call(t, "sources") if s["enabled"]].count("claude") == 1


def test_catalog_is_one_optional_adapter_never_the_fallback(user_app, tmp_path, monkeypatch):
    t = user_app
    # Only register a grant, without authorizing a session import or starting an external tool.
    result = call(
        t, "discovery/connect", "POST", 201, **consent(t.discovered), choices=[native("orca")]
    )
    assert result["sources"][0]["recent"] is None
    projects = [{"id": "p", "displayName": "云舟", "sourceRepoIds": ["r"]}]
    repos = [{"id": "r", "hidden": False}]
    spaces = [
        dict(
            id=f"s{i}",
            instanceId=f"b{i}",
            projectId="p",
            repoId="r",
            displayName=f"branch{i}",
            isArchived=i == 2,
            lastActivityAt=NOW - 20 + i,
        )
        for i in range(3)
    ]
    table = {
        "projects": projects,
        "repos": repos,
        "spaces": dict(records=spaces, truncated=False, totalCount=3, returned=3),
    }
    calls = []

    def fake(key, **kwargs):
        calls.append(key)
        return table[key]

    monkeypatch.setattr(orca_catalog, "read_fields", fake)
    hints = recognize(t, result["sources"])
    assert calls == ["projects", "repos", "spaces"]
    assert len(hints["groups"]) == len(hints["groups"][0]["items"]) == 1
    assert hints["groups"][0]["latest_at"] == NOW - 19
    assert hints["groups"][0]["items"][0]["evidence"] == "registered"
    # Name equality is not proof the chosen folder is this registration.
    folder = tmp_path / "在研"
    code(folder, "云舟")
    root = pick(t, monkeypatch, folder)
    matches = resolve(t, root, selected(hints))
    assert not matches["matches"] and len(matches["unmatched"]) == 1
    assert not call(t, "projects")["projects"]


def no_sync(t, *apps):
    return call(
        t, "discovery/connect", "POST", 201, **consent(t.discovered), choices=[native(k) for k in apps]
    )["sources"]


def test_bulk_128_hints_sorted_as_groups_match_once_and_no_text_in_response(
    user_app, tmp_path, monkeypatch
):
    t = user_app
    folder = tmp_path / "批量核验"
    refs = no_sync(t, "codex", "claude")
    for i in range(64):
        project = code(folder, f"产品{i:02}")
        record(tmp_path, "codex", project, i + 1, age=1000 + i)
        record(tmp_path, "claude", project, i + 1, age=20_000 + i)
    hints = recognize(t, refs)
    assert not hints["partial"] and len(hints["groups"]) == 64
    assert len(selected(hints)) == 128
    assert [[row["label"] for row in g["items"]] for g in hints["groups"]] == [
        [f"产品{i:02} · Codex", f"产品{i:02} · Claude Code"] for i in range(64)
    ]
    assert hints == recognize(t, refs)
    root = pick(t, monkeypatch, folder)
    groups = resolve(t, root, selected(hints))
    assert len(groups["matches"]) == 64 and not groups["unmatched"]
    assert all(h["review"] == "eligible" and len(h["hint_ids"]) == 2 for h in groups["matches"])
    ids = [h["entry_id"] for h in groups["matches"]]
    act(t, root, "follow", follow=True, daily_at="21:05", entry_ids=ids)
    assert counts(t) == [1, 64, 64] and pending(t) == 0
    assert len(call(t, "reading/projects")["projects"]) == 64
    assert len(call(t, API + "/daily")["roots"][0]["activities"]) == 64
    assert not t.state.accounts.calls


def test_daily_only_and_metadata_unavailable_are_not_synthetic_projects(
    user_app, tmp_path, monkeypatch
):
    t = user_app
    refs = no_sync(t, "grok", "claude")

    def limited(kind):
        assert kind == "claude_history"
        return tmp_path / kind

    monkeypatch.setattr(histories, "location", limited)
    # Only a heading, a name inquiry and a tool payload. No usable host metadata.
    record(
        tmp_path,
        "claude",
        "",
        fields={
            "type": "user",
            "message": {"cwd": "/arbitrary/资料/不存在", "content": "项目叫什么名字？"},
        },
    )
    record(tmp_path, "claude", "", num=2, fields={"type": "tool", "cwd": str(tmp_path / "误识别")})
    record(
        tmp_path,
        "claude",
        "",
        num=3,
        fields={"type": "assistant", "isSidechain": True, "cwd": str(tmp_path / "其他")},
    )
    out = recognize(t, refs)
    assert not out["groups"] and out["providers"][0]["status"] == "unsupported"
    assert not call(t, "projects")["projects"] and not call(t, "library")["total"]
    assert not any(row["recent"] for row in call(t, "sources"))


def test_unsafe_directory_and_malformed_metadata_are_not_examined_or_leaked(user_app, tmp_path):
    t = user_app
    refs = no_sync(t, "codex")
    for i, leaf in enumerate(
        [
            ".hidden",
            "项目备份",
            "node_modules",
            "projects",
            "src",
            "文档",
            "Desktop",
            "示例",
            "../../bad",
            "临时副本",
            "api_token",
            "工作区",
            "bad\nlabel",
        ]
    ):
        record(tmp_path, "codex", tmp_path / leaf, i + 1)
    outside = record(tmp_path, "codex", tmp_path / "不应出现在建议里", 98)
    os.link(outside, tmp_path / "extra-link")
    record(tmp_path, "codex", tmp_path / "安全项目", 99)
    record(tmp_path, "codex", tmp_path / "不解析", 100).write_bytes(b"{oops")
    bad = record(tmp_path, "codex", tmp_path / "排除链接", 101)
    bad.unlink()
    bad.symlink_to(outside)
    out = recognize(t, refs)
    assert [g["name"] for g in out["groups"]] == ["安全项目"]
    assert out["partial"] and out["providers"][0]["status"] == "partial"
    assert str(tmp_path) not in str(out)
    assert not (tmp_path / "安全项目").exists() and counts(t) == [0, 0, 0]


def test_reselect_before_workspace_commit_never_binds_by_name_or_stale_source(
    user_app, tmp_path, monkeypatch
):
    t = user_app
    f = tmp_path / "工作组"
    a = code(f, "手帐")
    record(tmp_path, "codex", a)
    (ref,) = no_sync(t, "codex")
    tokens = selected(recognize(t, [ref]))
    root = pick(t, monkeypatch, f)
    stale = act(t, root, "refresh")
    assert resolve(t, root, tokens, 409)["error"]["code"] == "stale_version"
    assert resolve(t, stale, tokens + tokens, 422)["error"]["code"] == "invalid_input"
    bogus = dict(tokens[0], id="f" * 43)
    view = resolve(t, stale, [bogus])
    assert not view["matches"] and view["unmatched"] == [bogus["id"]]
    call(t, "sources/" + ref["id"], "PATCH", **consent(ref), enabled=False, automatic=False)
    assert resolve(t, stale, tokens, 409)["error"]["code"] == "stale_version"
    assert counts(t) == [1, 1, 0] and pending(t) == 1


def test_explicit_work_directory_only_for_four_more_synthetic_formats(user_app, tmp_path):
    """These optional fields are fixtures, not a claim about installed application versions."""
    import sqlite3
    from contextlib import closing

    import zstandard

    t = user_app
    work = tmp_path / "灯塔"
    record(
        tmp_path,
        "workbuddy",
        work,
        age=2000,
        fields={"type": "message", "role": "user", "cwd": str(work), "content": PRIVATE},
    )
    gem = tmp_path / "gemini_history/label/chats/session-2026-01-02.json"
    gem.parent.mkdir(parents=True)
    gem.write_text(
        json.dumps({"messages": [{"type": "user", "content": PRIVATE}], "cwd": str(work)}, indent=2)
    )
    deep = tmp_path / "deepseek_history/label/s1/session.v4.jsonl.zstd"
    deep.parent.mkdir(parents=True)
    deep.write_bytes(
        zstandard.ZstdCompressor().compress(
            (
                json.dumps(dict(type="session", cwd=str(work)))
                + "\n"
                + json.dumps(dict(type="entry", data=PRIVATE))
            ).encode()
        )
    )
    for age, path in [(500, gem), (1000, deep)]:
        stamp = (NOW - age) * 1_000_000
        os.utime(path, ns=(stamp, stamp))
    qwen = tmp_path / "qwen_history"
    with closing(sqlite3.connect(qwen)) as db, db:
        db.execute("CREATE TABLE chats(id TEXT,deleted_at INTEGER,updated_at INTEGER,cwd TEXT)")
        db.executemany(
            "INSERT INTO chats VALUES (?,?,?,?)",
            [
                ("one", None, NOW - 250, str(work)),
                ("hidden", NOW - 10, NOW - 99, str(tmp_path / "已删除记录")),
            ],
        )
        db.execute("CREATE TABLE app_settings(secret TEXT)")
        db.execute("INSERT INTO app_settings VALUES (?)", (PRIVATE,))
    refs = no_sync(t, "workbuddy", "qwen", "gemini_cli", "deepseek", "grok")
    info = recognize(t, refs)
    assert not info["partial"]
    assert [row["status"] for row in info["providers"]] == ["found"] * 4 + ["unsupported"]
    (group,) = info["groups"]
    assert group["name"] == "灯塔"
    assert [p["app"] for p in group["items"]] == ["qwen", "gemini_cli", "deepseek", "workbuddy"]
    assert [p["latest_at"] for p in group["items"]] == [NOW - x for x in (250, 500, 1000, 2000)]
    assert not work.exists() and not call(t, "projects")["projects"]
    assert PRIVATE not in str(info) and str(tmp_path) not in str(info) and "已删除记录" not in str(info)
    assert all(not s["recent"] for s in call(t, "sources"))


def test_existing_formats_missing_project_positions_never_fall_back_to_prompts(user_app, tmp_path):
    from test_app_discovery import write_history

    t = user_app
    for key in ("claude", "qwen", "workbuddy", "gemini", "codex", "deepseek"):
        write_history(tmp_path / (key + "_history"), key)
    refs = no_sync(t, "claude", "qwen", "workbuddy", "gemini_cli", "codex", "deepseek", "grok")
    info = recognize(t, refs)
    assert not info["groups"] and not info["partial"]
    assert all(r["status"] in {"empty", "unsupported"} for r in info["providers"])
    assert all(not s["automatic"] for s in call(t, "sources"))
    assert counts(t) == [0, 0, 0]


def test_non_active_and_wrong_owner_sources_cannot_supply_projects(user_app, tmp_path, monkeypatch):
    t = user_app
    a, b = no_sync(t, "codex", "claude")
    monkeypatch.setattr(
        tool, "read", lambda *args: pytest.fail("all grants must be live before scanning")
    )
    with writing(t.state.db) as db:
        row = db.get(Source, b["id"])
        row.owner_id = "fictional-other"
    assert recognize(t, [a, b], 404)["error"]["code"] == "not_found"
    with writing(t.state.db) as db:
        row = db.get(Source, b["id"])
        row.owner_id = OWNER
        row.enabled = False
    assert recognize(t, [a, b], 409)["error"]["code"] == "project_source_unavailable"
    assert not call(t, "projects")["projects"]


def test_more_than_128_does_not_split_a_same_named_pair_across_the_limit(user_app, tmp_path):
    t = user_app
    refs = no_sync(t, "codex", "claude")
    for i in range(128):
        record(tmp_path, "codex", tmp_path / f"项目{i:03}", i, age=5 + i)
    record(tmp_path, "claude", tmp_path / "项目127", 0, age=200)
    hints = recognize(t, refs)
    # The complete group can be shown even if selections must be confirmed in batches.
    assert not hints["partial"] and len(hints["groups"]) == 128
    assert len(hints["groups"][-1]["items"]) == 2
    assert hints["matched_count"] == 129 and not hints["omitted_count"]
    assert hints["selection_limit"] == 128
    assert not call(t, "projects")["projects"]


def test_group_over_receipt_limit_is_explicit_and_never_cut_in_two(user_app, tmp_path, monkeypatch):
    from app.services import project_hints

    t = user_app
    refs = no_sync(t, "codex", "claude")
    record(tmp_path, "codex", tmp_path / "手记", 1, age=50)
    record(tmp_path, "codex", tmp_path / "专栏", 2, age=70)
    record(tmp_path, "claude", tmp_path / "专栏", 1, age=90)
    monkeypatch.setattr(project_hints, "MAX_RESULTS", 2)
    hints = recognize(t, refs)
    assert hints["partial"] and [g["name"] for g in hints["groups"]] == ["手记"]
    assert hints["matched_count"] == 3 and hints["omitted_count"] == 2


def test_history_does_not_scan_apps_again_on_startup(paths, tmp_path, monkeypatch):
    monkeypatch.setattr(histories, "location", lambda k: tmp_path / k)
    record(tmp_path, "codex", tmp_path / "手记")
    with signed(sandbox(paths, lambda _: (MENU, False))) as t:
        t.discovered = allow(t)
        initial = start(t, "codex")
        assert len(initial["projects"]["groups"]) == 1
        wait(t, initial["sources"][0]["recent"])
        assert counts(t) == [0, 0, 0]

    def block(*_):
        pytest.fail("a one-time project scan must not repeat or authorize new apps")

    monkeypatch.setattr(tool, "read", block)
    monkeypatch.setattr(histories, "location", block)
    with signed(sandbox(paths, lambda _: (MENU, False))) as t:
        t.state.scheduler.check_due()
        assert not call(t, API + "/daily")["roots"]
        assert call(t, "sources")[0]["automatic"] is False
        assert not call(t, "projects")["projects"]
