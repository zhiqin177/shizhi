"""New settings use synthetic installations and explicit, temporary file grants only."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import pytest
from conftest import open_client
from library_support import call, consent, launch, project, sync, write_export
from test_app_discovery import allow, sandbox, signed, turns

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.app_profiles import AppProfile
from app.services import app_profiles
from app.tools import project_folder

ROOT = "discovery/profiles"
PLAN = {"mode": "fixed", "days": [2, 5], "times": ["09:15", "18:30"]}


@pytest.fixture
def client(paths):
    with signed(sandbox(paths, Mock(return_value=({"fake": "云谷笔记"}, False)))) as t:
        yield t


def verified_progress_project(t, tmp_path):
    folder = tmp_path / "项目甲"
    folder.mkdir()
    (folder / "main.py").write_text("print('fictional-project')\n", encoding="utf-8")
    with patch.object(project_folder, "select_folder", return_value=str(folder.resolve())):
        # Preserve the one-script fixture. Its folder must be verified before a
        # distinct follow decision; neither step grants a progress source.
        candidate = project(t, follow=False)
        endpoint = "reading/projects/" + candidate["id"]
        checked = call(t, endpoint + "/verify", "POST", **consent(candidate))["project"]
        assert checked["state"] == "candidate" and not checked["following"]
        p = call(
            t, endpoint + "/decision", "POST", **consent(checked), action="follow", following=True
        )["project"]
        assert p["following"] and call(t, "sources") == []
    assert p["folder_check"]["state"] == "verified"
    return p


def preview(t, **changes):
    data = {"name": "青松小站", "purpose": "research", **changes}
    review = call(t, ROOT + "/preview", "POST", **data)
    return {**data, "preview_id": review["preview_id"], "confirm": True}


def add(t, **changes):
    return call(t, ROOT + "/confirm", "POST", **preview(t, **changes))


def update(t, row, field, status=200, **args):
    return call(t, ROOT + "/" + row["id"] + "/" + field, "PUT", status, **consent(row), **args)


def test_grants_are_separate_even_on_restart(paths, tmp_path):
    scan = Mock(return_value=({}, False))
    file = write_export(tmp_path / "report.json", turns())
    with signed(sandbox(paths, scan)) as t:
        data = preview(t)
        assert not call(t, ROOT) and not call(t, "sources")
        call(t, ROOT + "/confirm", "POST", 409, **{**data, "purpose": "reports"})
        for flag in (1, False, "true"):
            call(t, ROOT + "/confirm", "POST", 422, **{**data, "confirm": flag})
        row = call(t, ROOT + "/confirm", "POST", **data)
        assert not row["collecting"] and not row["readable"] and not call(t, "sources")
        call(t, ROOT + "/confirm", "POST", 409, **data)
        update(t, row, "collection", 409, enabled=True)
        paused = update(t, row, "schedule", schedule=PLAN)
        update(t, row, "permission", 409, enabled=True, location=str(file))
        assert not call(t, "sources")
        grant = update(t, paused, "permission", enabled=True, location=str(file))
        assert grant["readable"] and not grant["collecting"] and str(file) not in str(grant)
        s = call(t, "sources")[0]
        assert not s["enabled"] and not s["recent"] and not s["next_collection_at"]
        launch(t, s, 409)
        perm = call(t, "reading/space/permissions")
        assert any(i["key"] == "source." + s["id"] and "暂停" in i["scope"] for i in perm["allowed"])
        assert not call(t, "library")["total"]
    with signed(sandbox(paths, scan)) as t:
        assert call(t, ROOT) == [grant]
        started = update(t, grant, "collection", enabled=True)
        s = call(t, "sources")[0]
        assert s["automatic"] and s["schedule"] == PLAN and s["next_collection_at"] and not s["recent"]
        manual = update(t, started, "schedule", schedule={"mode": "manual"})
        s = call(t, "sources")[0]
        assert s["enabled"] and not s["automatic"] and not s["next_collection_at"]
        assert sync(t, s)["added"] == 1
        paused = update(t, manual, "collection", enabled=False)
        assert paused["readable"] and not paused["collecting"]
        launch(t, call(t, "sources")[0], 409)
        revoked = update(t, paused, "permission", enabled=False)
        assert not revoked["readable"] and revoked["source_id"] is None
        new = update(t, revoked, "permission", enabled=True, location=str(file))
        assert new["source_id"] == s["id"] and not new["collecting"]
        assert call(t, "library")["total"] == 1 and scan.call_count == 0


def test_rescan_requires_new_preview(client):
    t = client
    snap = allow(t)
    data = preview(t, app="fake", discovery_version=snap["version"])
    snap = call(t, "discovery/rescan", "POST", **consent(snap))
    call(t, ROOT + "/confirm", "POST", 409, **data)
    call(
        t,
        ROOT + "/preview",
        "POST",
        409,
        name="云谷",
        purpose="reports",
        app="unknown",
        discovery_version=snap["version"],
    )
    saved = add(t, app="fake", discovery_version=snap["version"])
    assert saved["app"] == "fake"
    call(
        t,
        ROOT + "/preview",
        "POST",
        409,
        name="云谷",
        purpose="reports",
        app="fake",
        discovery_version=snap["version"],
    )
    assert not call(t, "sources")


@pytest.mark.parametrize(
    "label",
    [
        "",
        "  ",
        "/资料",
        "..",
        "账户@例子",
        "https://example.test",
        "文件：名称",
        "应用／目录",
        "字" * 33,
    ],
)
def test_no_private_names(client, label):
    call(client, ROOT + "/preview", "POST", 422, name=label, purpose="reports")
    assert not call(client, ROOT)


def test_stop_on_reclassification_and_legacy_editor(client, tmp_path):
    t = client
    row = add(t, purpose="reports")
    folder = tmp_path / "收件"
    folder.mkdir()
    (folder / "测试.md").write_text("这份虚构资料用于核对自动收件是否停下。")
    row = update(t, row, "permission", enabled=True, location=str(folder))
    row = update(t, row, "schedule", schedule=PLAN)
    row = update(t, row, "collection", enabled=True)
    s = call(t, "sources")[0]
    change = preview(t, profile_id=row["id"], version=row["version"], purpose="progress")
    with patch.object(t.state.scheduler, "dispatch"):
        job = launch(t, s)
        updated = call(t, ROOT + "/confirm", "POST", **change)
    assert not updated["readable"] and not updated["collecting"] and updated["schedule"] == PLAN
    assert call(t, "sync-runs/" + job["id"])["state"] == "paused"
    stopped = call(t, "sources")[0]
    assert not stopped["enabled"] and not stopped["next_collection_at"]
    for old in (s, stopped):
        launch(t, old, 409)
        call(t, "sources/" + s["id"], "PATCH", 409, **consent(old), enabled=True)
    assert not call(t, "library")["total"]
    update(t, row, "collection", 409, enabled=True)
    assert call(t, ROOT) == [updated]


@pytest.mark.parametrize("start", [False, True])
@pytest.mark.parametrize("finish", [False, True])
def test_project_pause_removes_authority_even_before_first_collection(client, tmp_path, start, finish):
    t = client
    p = verified_progress_project(t, tmp_path)
    path = tmp_path / "进度.md"
    path.write_text("项目名称：项目甲\n阶段：内部校对\n截止日期：2027-01-31")
    row = add(t, purpose="progress")
    grant = dict(enabled=True, location=str(path))
    update(t, row, "permission", 422, **grant)
    update(t, row, "permission", 409, **grant, project_id=p["id"], project_version=p["version"] + 1)
    row = update(t, row, "permission", **grant, project_id=p["id"], project_version=p["version"])
    if start:
        row = update(t, row, "collection", enabled=True)
        assert sync(t, call(t, "sources")[0])["added"] == 1
    route = "reading/projects/" + p["id"] + "/decision"
    decision = (
        dict(action="status", status="finished") if finish else dict(action="follow", following=False)
    )

    def decide(entry, fields):
        response = t.client.post("/api/v1/" + route, json={**consent(entry), **fields})
        assert response.status_code == 200, response.text[:150]
        return response.json()["project"]

    changed = decide(p, decision)
    assert not call(t, ROOT)[0]["readable"] and not call(t, "sources")[0]["enabled"]
    decide(
        changed,
        dict(action="status", status="working") if finish else dict(action="follow", following=True),
    )
    update(t, row, "collection", 409, enabled=True)
    assert not call(t, ROOT)[0]["readable"]


def test_input_constraints_and_grant_ownership(client, tmp_path):
    t = client
    row = add(t, name="A小站")
    call(t, ROOT + "/preview", "POST", 409, name="ａ小站", purpose="reports")
    path = write_export(tmp_path / "样例.json", turns())
    update(t, row, "permission", 422, enabled=1, location=str(path))
    update(
        t,
        row,
        "permission",
        422,
        enabled=True,
        location=str(path),
        project_id="a" * 32,
        project_version=1,
    )
    for wrong in (tmp_path, path.with_suffix(".md"), path.with_name("credentials.json")):
        update(t, row, "permission", 422, enabled=True, location=str(wrong))
    assert not call(t, "sources")
    with t.state.db() as db:
        assert not app_profiles.listing(db, "someone-else")
        assert db.get(AppProfile, row["id"]).owner_id == OWNER
        with pytest.raises(AppError) as err:
            app_profiles.change(
                db,
                "someone-else",
                row["id"],
                app_profiles.spec.CollectionSwitch(**consent(row), enabled=True),
                1,
            )
        assert err.value.status == 404
    row = update(t, row, "permission", enabled=True, location=str(path))
    other = add(t, name="另一个工具")
    update(t, other, "permission", 409, enabled=True, location=str(path))
    s = call(t, "sources")[0]
    call(t, "sources/" + s["id"], "PATCH", **consent(s), enabled=False)
    assert not call(t, ROOT)[0]["readable"]
    update(t, row, "collection", 409, enabled=True)


def test_no_double_commit_on_concurrent_confirmation(client):
    data = preview(client)

    def send(_):
        return client.client.post("/api/v1/" + ROOT + "/confirm", json=data).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(send, range(2))) == [200, 409]
    assert len(call(client, ROOT)) == 1


def test_no_anonymous_or_demo_change(paths):
    with open_client(sandbox(paths, Mock())) as c:
        assert c.get("/api/v1/" + ROOT).status_code == 401
    with signed(sandbox(paths, Mock(), demo=True)) as t:
        call(t, ROOT + "/preview", "POST", 403, name="青松", purpose="reports")


def test_permission_rows_follow_current_binding_only(client, tmp_path):
    t = client
    name = "晚风笔记"
    row = add(t, name=name)
    paths = [write_export(tmp_path / f"资料{n}.json", turns()) for n in (1, 2)]

    def check(allowed, key):
        response = call(t, "reading/space/permissions")
        assert str(tmp_path) not in str(response)
        seen = [
            (section, item["key"])
            for section in ("allowed", "blocked")
            for item in response[section]
            if item["label"].startswith(name)
        ]
        assert seen == [("allowed" if allowed else "blocked", key)]

    inactive = "profile." + row["id"]
    check(False, inactive)
    for path in paths:
        row = update(t, row, "permission", enabled=True, location=str(path))
        current = "source." + row["source_id"]
        check(True, current)
        row = update(t, row, "collection", enabled=True)
        check(True, current)
        row = update(t, row, "collection", enabled=False)
        check(True, current)
        row = update(t, row, "permission", enabled=False)
        check(False, inactive)
    assert len(call(t, "sources")) == 2
    assert not call(t, "library")["total"]
    row = add(t, name="新名称", purpose="reports", profile_id=row["id"], version=row["version"])
    name = row["name"]
    check(False, inactive)
    assert "晚风笔记" not in str(call(t, "reading/space/permissions"))


@pytest.mark.parametrize("discovered", [True, False])
def test_old_connect_does_not_lock_a_profile_out_of_edits(client, tmp_path, discovered):
    t = client
    snapshot = allow(t)
    info = {"app": "fake", "discovery_version": snapshot["version"]} if discovered else {}
    row = add(t, name="Alpha · 云谷", **info)
    path = write_export(tmp_path / "问答.json", turns())
    identity = {"app": "fake"} if discovered else {"app": "other", "name": "ａｌｐｈａ · 云谷"}
    choice = {**identity, "mode": "ai_file", "location": str(path), "schedule": {"mode": "manual"}}
    denied = call(t, "discovery/connect", "POST", 409, choices=[choice], **consent(snapshot))
    assert denied["error"]["code"] == "already_classified"
    assert not call(t, "sources") and call(t, "discovery") == snapshot
    other = {**choice, "app": "other", "name": "Alpha · 不同工具"}
    result = call(t, "discovery/connect", "POST", 201, choices=[other], **consent(snapshot))
    assert result["sources"][0]["app_key"] == "other"
    new = add(t, name=row["name"], profile_id=row["id"], version=row["version"], purpose="reports")
    assert not new["readable"] and new["purpose"] == "reports"
    assert not call(t, "library")["total"]


def test_existing_manual_label_is_matched_as_a_whole(client, tmp_path):
    t = client
    path = write_export(tmp_path / "问答.json", turns())
    old = dict(
        app="other", name="晚风 · 研究", mode="ai_file", location=str(path), schedule={"mode": "manual"}
    )
    call(t, "discovery/connect", "POST", 201, choices=[old], **consent(call(t, "discovery")))
    call(t, ROOT + "/preview", "POST", 409, name=old["name"], purpose="research")
    assert add(t, name="晚风")["name"] == "晚风"


def test_profile_namespace_is_not_an_installation_key(client, tmp_path):
    row = add(client)
    path = write_export(tmp_path / "问答.json", turns())
    row = update(client, row, "permission", enabled=True, location=str(path))
    source = call(client, "sources")[0]
    assert source["id"] == row["source_id"]
    assert source["app_key"] is None
    assert source["managed_by_profile"] is True and row["id"] not in str(source)
    update(client, row, "permission", enabled=False)
    assert call(client, "sources")[0]["managed_by_profile"] is True
    assert call(client, "sources")[0]["app_key"] is None
    call(client, "sources/" + source["id"], "PATCH", 409, **consent(source), enabled=True)


@pytest.mark.parametrize(
    "name",
    [
        "青\n松",
        "青\r松",
        "青\t松",
        "青\u2028松",
        "青\u2029松",
        "青松\n",
        "１２３４５６７８９０１",
        "工具 www.example.test",
    ],
)
def test_display_name_is_one_line_not_an_account(client, name):
    call(client, ROOT + "/preview", "POST", 422, name=name, purpose="research")
    assert not call(client, ROOT)


def test_other_owners_profiles_do_not_change_legacy_connections_or_appear_in_permissions(
    client, tmp_path
):
    t = client
    snap = allow(t)
    with t.state.db.begin() as db:
        db.add(
            AppProfile(
                owner_id="other",
                name="他方私有来源",
                normalized_name="他方私有来源",
                app="fake",
                purpose="research",
                schedule={"mode": "manual"},
            )
        )
    path = write_export(tmp_path / "问答.json", turns())
    old = dict(app="fake", mode="ai_file", location=str(path), schedule={"mode": "manual"})
    result = call(t, "discovery/connect", "POST", 201, choices=[old], **consent(snap))
    assert result["sources"][0]["app_key"] == "fake"
    assert "他方私有来源" not in str(call(t, "reading/space/permissions"))
    assert not call(t, ROOT)


def test_profile_does_not_reserve_the_label_of_an_unrelated_report_folder(client, tmp_path):
    t = client
    row = add(t, name="报告收件箱")
    folder = tmp_path / "收件"
    folder.mkdir()
    ordinary = call(t, "sources", "POST", 201, kind="reports", location=str(folder), confirm=True)
    assert ordinary["enabled"] and not ordinary["automatic"]
    assert ordinary["app_key"] is None
    assert ordinary["managed_by_profile"] is False
    changed = add(t, name=row["name"], profile_id=row["id"], version=row["version"], purpose="reports")
    assert changed["purpose"] == "reports" and not changed["readable"]
    assert call(t, "sources") == [ordinary]


def test_source_cards_distinguish_paused_and_revoked_profiles(client, tmp_path):
    row = add(client, purpose="reports")
    folder = tmp_path / "虚构收件箱"
    folder.mkdir()
    row = update(client, row, "permission", enabled=True, location=str(folder))
    row = update(client, row, "schedule", schedule=PLAN)
    paused = call(client, "sources")[0]
    assert paused["profile_access"] == "granted" and not paused["enabled"]
    assert paused["schedule"] == PLAN and paused["next_collection_at"] is None
    assert paused["app_key"] is None and row["id"] not in str(paused)

    row = update(client, row, "collection", enabled=True)
    active = call(client, "sources")[0]
    assert active["profile_access"] == "granted" and active["automatic"]
    assert active["schedule"] == PLAN and active["next_collection_at"]
    row = update(client, row, "collection", enabled=False)
    row = update(client, row, "schedule", schedule={"mode": "interval", "hours": 7})
    paused = call(client, "sources")[0]
    assert paused["schedule"] == row["schedule"] and not paused["enabled"]
    assert paused["profile_access"] == "granted" and call(client, ROOT)[0]["readable"]

    path = "sources/" + paused["id"]
    call(client, path, "PATCH", 409, **consent(active), enabled=False)
    assert call(client, ROOT)[0]["readable"]
    revoked = call(client, path, "PATCH", **consent(paused), enabled=False, automatic=False)
    assert revoked["profile_access"] == "revoked" and not revoked["enabled"]
    assert not call(client, ROOT)[0]["readable"]
    assert call(client, "sources") == [revoked]
    call(client, path, "PATCH", 409, **consent(revoked), enabled=True)

    ordinary = tmp_path / "普通收件箱"
    ordinary.mkdir()
    record = call(client, "sources", "POST", 201, kind="reports", location=str(ordinary), confirm=True)
    assert record["profile_access"] is None and record["app_key"] is None
