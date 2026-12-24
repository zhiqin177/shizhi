"""No access to real stores. Simulate grants, pauses, ownership, concurrency and failures."""

import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, grant, launch, project, sync, upload, wait
from sqlalchemy import func, select

from app.api.routes import logged_in
from app.core.config import BACKEND, OWNER
from app.main import create_app
from app.models.library import Source, SyncRun
from app.services import scheduler, sources
from app.tools import conversations, documents


@pytest.mark.parametrize(
    "route",
    [
        "sources",
        "library",
        "projects",
        "library/" + "0" * 32,
        "sync-runs/" + "3" * 32,
        "projects/" + "a" * 32,
    ],
)
def test_all_lists_and_details_require_a_session(context, route):
    assert call(context, route, status=401)["error"]["code"] == "login_required"


@pytest.mark.parametrize("value", [False, 0, 1, "true", "yes", None])
def test_confirmation_is_exact_and_never_preopens(context, value, monkeypatch):
    def denied(*_):
        pytest.fail("no access before opt-in")

    sign_in(context.client)
    monkeypatch.setattr(conversations, "local_location", denied)
    monkeypatch.setattr(sources, "authorized_location", denied)
    monkeypatch.setattr(documents, "decode_upload", denied)
    for route, data in (
        ("sources", {"kind": "orca"}),
        ("sources", {"kind": "reports", "location": "/no/location"}),
        ("projects", {"name": "测试"}),
        ("library/import", {"filename": "a.md", "content": "YWFh"}),
    ):
        assert (
            call(context, route, "POST", 422, confirm=value, **data)["error"]["code"] == "invalid_input"
        )
    assert not call(context, "sources")


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "orca", "location": "/private/tmp/elsewhere"},
        {"kind": "grok", "location": "/something"},
        {"kind": "reports"},
        {"kind": "progress_file", "location": "/test/file.json"},
        {"kind": "orca_export", "location": "/fake.json", "project_id": "a" * 32},
        {"kind": "grok", "automatic": 1},
        {"kind": "grok", "sync": True},
    ],
)
def test_scope_cannot_be_repurposed(user, fields):
    assert (
        call(user, "sources", "POST", 422, confirm=True, **fields)["error"]["code"] == "invalid_input"
    )


def test_broad_directories_symlinks_and_duplicated_grants_rejected(user, tmp_path):
    box = tmp_path / "allowed"
    box.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(box, target_is_directory=True)
    masked = tmp_path / ".hidden"
    masked.mkdir()
    for item in (
        Path("/"),
        Path.home(),
        Path.home() / "Desktop",
        Path.home() / "Library",
        BACKEND,
        Path("/Volumes"),
        link,
        masked,
        tmp_path / ".." / "not-allowed",
    ):
        assert grant(user, "reports", item, status=422)["error"]["code"] == "invalid_path"
    selected = grant(user, "reports", box)
    assert selected["enabled"] and not selected["automatic"]
    assert grant(user, "reports", box, status=409)["error"]["code"] == "already_selected"
    file = box / "test.md"
    file.write_text("下一步：查看报告")
    row = project(user)
    assert grant(user, "progress_file", file, row["id"], status=409)["error"]["code"] == "scope_overlap"
    assert (
        grant(user, "progress_drop", box, row["id"], status=409)["error"]["code"] == "already_selected"
    )


def test_followed_path_rechecked_on_every_sync(user, tmp_path):
    folder = tmp_path / "chosen"
    folder.mkdir()
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    (elsewhere / "outside.md").write_text("不可导入")
    source = grant(user, "reports", folder)
    sync(user, source)
    initial = call(user, "sources")[0]["last_success"]
    folder.rmdir()
    folder.symlink_to(elsewhere, target_is_directory=True)
    failed = sync(user, source, "failed")
    assert failed["issues"] == ["invalid_path"] and not call(user, "library")["items"]
    assert call(user, "sources")[0]["last_success"] == initial


def test_picker_only_returns_selection_and_never_authorizes(user, tmp_path, monkeypatch):
    box = tmp_path / "专用"
    box.mkdir()

    def choose(args, **kwargs):
        assert args[:2] == ["/usr/bin/osascript", "-e"] and "choose folder" in args[2]
        assert kwargs["timeout"] <= 120 and not kwargs.get("shell")
        return SimpleNamespace(stdout=str(box).encode() + b"/\n")

    monkeypatch.setattr(sources.subprocess, "run", choose)
    assert call(user, "sources/pick", "POST", kind="reports") == dict(location=str(box))
    assert call(user, "sources") == []


def test_partial_read_and_missing_file_preserve_records(user, tmp_path):
    inbox = tmp_path / "box"
    inbox.mkdir()
    ok = inbox / "ok.md"
    ok.write_text("可以导入")
    (inbox / "unknown.exe").write_text("拒绝未知格式")
    (inbox / "symlink.txt").symlink_to(ok)
    src = grant(user, "reports", inbox)
    result = sync(user, src, "partial")
    assert result["added"] == 1 and result["failed"] == 2
    assert set(result["issues"]) == {"unsupported", "unreadable"}
    (inbox / "symlink.txt").unlink()
    (inbox / "unknown.exe").unlink()
    assert sync(user, src)["checked"] == 0
    ok.unlink()
    assert sync(user, src)["checked"] == 0 and call(user, "library")["total"] == 1


def test_change_during_read_does_not_save_checkpoint(user, tmp_path, monkeypatch):
    box = tmp_path / "box"
    box.mkdir()
    file = box / "f.md"
    file.write_text("旧内容")
    real = scheduler.read_bytes

    def read(*args, **kwargs):
        data = real(*args, **kwargs)
        file.write_text("新内容，模拟读取时被更新")
        return data

    src = grant(user, "reports", box)
    with monkeypatch.context() as m:
        m.setattr(scheduler, "read_bytes", read)
        assert sync(user, src, "failed")["issues"] == ["changed"]
    assert not call(user, "library")["total"]
    assert sync(user, src)["added"] == 1 and call(user, "library", q="新内容")["total"] == 1


def test_duplicate_sync_and_pause_during_extract_abort_without_commit(user, tmp_path, monkeypatch):
    box = tmp_path / "box"
    box.mkdir()
    (box / "item.md").write_text("一份报告")
    src = grant(user, "reports", box)
    started, finish = threading.Event(), threading.Event()

    def block(*_):
        started.set()
        assert finish.wait(3)
        return "已解析，不得入库"

    with monkeypatch.context() as m:
        m.setattr(scheduler, "extract", block)
        task = launch(user, src)
        try:
            assert started.wait(3)
            assert launch(user, src, 409)["error"]["code"] == "already_syncing"
            off = call(user, "sources/" + src["id"], "PATCH", enabled=False, **consent(src))
            assert off["recent"]["state"] == "paused"
        finally:
            finish.set()
    assert wait(user, task)["state"] == "paused"
    assert launch(user, src, 409)["error"]["code"] == "stale_version"
    assert call(user, "library")["total"] == 0
    on = call(user, "sources/" + src["id"], "PATCH", enabled=True, **consent(off))
    assert sync(user, on)["added"] == 1
    assert call(user, "library")["items"][0]["excerpt"] == "一份报告"


def test_automatic_is_opt_in_throttled_and_stops(user, tmp_path):
    box = tmp_path / "box"
    box.mkdir()
    file = box / "a.md"
    file.write_text("初稿")
    src = grant(user, "reports", box)
    worker = user.state.scheduler
    worker.check_due()
    assert not call(user, "sources")[0]["recent"]
    src = call(user, "sources/" + src["id"], "PATCH", enabled=True, automatic=True, **consent(src))
    worker.check_due()
    first = call(user, "sources")[0]["recent"]
    assert wait(user, first)["stats"]["added"] == 1
    file.write_text("更新")
    worker.check_due()
    assert call(user, "sources")[0]["recent"]["id"] == first["id"]
    with user.state.db.begin() as db:
        db.get(Source, src["id"]).last_attempt -= 301000
    worker.check_due()
    recent = call(user, "sources")[0]["recent"]
    assert recent["id"] != first["id"] and wait(user, recent)["stats"]["updated"] == 1
    call(user, "sources/" + src["id"], "PATCH", enabled=False, **consent(src))
    with user.state.db.begin() as db:
        db.get(Source, src["id"]).last_attempt = None
    worker.check_due()
    assert call(user, "sources")[0]["recent"]["id"] == recent["id"]
    with user.state.db() as db:
        assert db.scalar(select(func.count()).select_from(SyncRun)) == 2


def test_read_limits_resume_from_atomic_checkpoints(user, tmp_path, monkeypatch):
    inbox = tmp_path / "box"
    inbox.mkdir()
    for i in range(3):
        (inbox / f"{i}.txt").write_text("文件" + str(i))
    src = grant(user, "reports", inbox)
    monkeypatch.setattr(scheduler, "MAX_FILES", 2)
    first = sync(user, src, "partial")
    assert first["added"] == 2 and first["issues"] == ["scan_limit"]
    assert sync(user, src)["added"] == 1
    assert call(user, "library")["total"] == 3


def test_other_owner_cannot_search_or_mutate_any_object(user, tmp_path):
    p = project(user)
    file = tmp_path / "status.json"
    file.write_text(json.dumps(dict(next_step="不可见")))
    source = grant(user, "progress_file", file, p["id"])
    run = launch(user, source)
    wait(user, run)
    entry = upload(user, "报告.md", "某位用户的材料")["entry"]
    change = call(user, "projects/" + p["id"])["changes"][0]
    route = "library/" + entry["id"]
    user.client.app.dependency_overrides[logged_in] = lambda: "someone-else"
    try:
        assert (
            not call(user, "sources")
            and not call(user, "library")["total"]
            and not call(user, "projects")["projects"]
        )
        for r in (
            route,
            route + "/versions/" + entry["versions"][0]["id"],
            "sync-runs/" + run["id"],
            "projects/" + p["id"],
        ):
            assert call(user, r, status=404)["error"]["code"] == "not_found"
        for r, method, params in [
            (route, "DELETE", consent(entry)),
            (route, "PATCH", dict(**consent(entry), favorite=True)),
            ("projects/" + p["id"], "PATCH", dict(**consent(p), name="他人项目")),
            (
                "changes/" + change["id"] + "/review",
                "POST",
                dict(**consent(change), project_version=p["version"], action="accept"),
            ),
            ("sources/" + source["id"], "PATCH", dict(**consent(source), enabled=False)),
            ("sources/" + source["id"] + "/sync", "POST", consent(source)),
        ]:
            assert call(user, r, method, 404, **params)["error"]["code"] == "not_found"
    finally:
        user.client.app.dependency_overrides.clear()
    assert call(user, route)["body"] == entry["body"] and call(user, "sources")[0]["enabled"]


def test_restart_interrupted_and_confirmed_data_survive(paths, tmp_path):
    app = create_app(paths, accounts=FakeAccounts())
    with open_client(app) as client:
        sign_in(client)
        u = SimpleNamespace(client=client)
        p = project(u, due="2026-12-25")
        file = tmp_path / "primary.txt"
        file.write_text("截止日：2026-12-27")
        src = grant(u, "progress_file", file, p["id"])
        sync(u, src)
        row = upload(u, "sample.md", "持久化材料")["entry"]
        with app.state.db.begin() as db:
            pending = SyncRun(owner_id=OWNER, source_id=src["id"], state="running", source_version=1)
            db.add(pending)
    with open_client(create_app(paths, accounts=FakeAccounts())) as client:
        sign_in(client)
        u = SimpleNamespace(client=client)
        assert call(u, "sync-runs/" + pending.id)["state"] == "interrupted"
        assert call(u, "library/" + row["id"])["body"] == "持久化材料"
        restored = call(u, "projects/" + p["id"])
        assert restored["due"] == "2026-12-25"
        assert restored["changes"][0]["fields"]["due"] == "2026-12-27"
        assert sync(u, src)["checked"] == 0


def test_active_local_credentials_never_become_document_or_progress_fields(user, tmp_path, caplog):
    original = user.state.config.read().invite
    # A nonstandard synthetic marker with no recognisable credential prefix.
    unusual = "fictional-marker-" + "only-in-local-config"
    from conftest import save

    assert save(user, api_key=unusual).status_code == 200
    box = tmp_path / "incoming"
    box.mkdir()
    for i, value in enumerate((original, unusual)):
        label = "示例中误粘贴了 " + value + " 的情况"
        assert upload(user, "a.md", label, status=422)["error"]["code"] == "sensitive"
        assert (
            call(user, "projects", "POST", 422, confirm=True, name="测试", next_step=label)["error"][
                "code"
            ]
            == "unsafe_content"
        )
        (box / f"{i}.txt").write_text(label)
    src = grant(user, "reports", box)
    stats = sync(user, src, "failed")
    assert stats["failed"] == 2 and stats["issues"] == ["sensitive"]
    assert call(user, "library")["total"] == 0
    for value in (original, unusual):
        assert value not in str(stats) and value not in caplog.text


@pytest.mark.parametrize("blocked", ["/uSr", "/LiBraRy", "/vOlUmEs", "/aPpLiCaTioNs"])
def test_restricted_scope_is_case_insensitive(blocked):
    with pytest.raises(documents.ReadIssue, match="invalid_path"):
        documents.authorized_location(blocked + "/Demo", "reports")
