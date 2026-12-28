"""Real local metadata, virtual native picker. No reads from user folders or code."""

import os
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from conftest import PREFIX, FakeAccounts, open_client, sign_in
from library_support import call, consent, grant, project, sync, user_message, write_export
from test_project_recognition import manifest

from app.main import create_app


@contextmanager
def desktop(paths, **kw):
    app = create_app(paths, accounts=FakeAccounts(), legacy_ui=False, **kw)
    with open_client(app) as client:
        sign_in(client)
        yield SimpleNamespace(client=client, state=app.state)


def endpoint(row, action="verify"):
    return f"reading/projects/{row['id']}/{action}"


def verify(user, row, code=200):
    return call(user, endpoint(row), "POST", code, **consent(row))


def follow(user, row, code=200, value=True):
    return call(
        user, endpoint(row, "decision"), "POST", code, **consent(row), action="follow", following=value
    )


def status_choice(user, row, status, code):
    r = user.client.post(
        PREFIX + endpoint(row, "decision"), json={**consent(row), "action": "status", "status": status}
    )
    assert r.status_code == code
    return r.json()


def sample(tmp_path, name="潮汐"):
    root = tmp_path / name
    (root / "src").mkdir(parents=True)
    (root / "src" / "private_file.py").write_text("print('never read this line')")
    return root


def test_follow_needs_real_directory_at_every_entry(paths, tmp_path):
    with desktop(paths) as user:
        for attrs in ({"legacy_ui": True}, {"folder_check": {}}, {"path": str(tmp_path)}):
            call(user, "projects", "POST", 422, name="潮汐", confirm=True, follow=True, **attrs)
        call(user, "projects", "POST", 409, name="潮汐", confirm=True, follow=True)
        assert not call(user, "projects")["projects"]
        manual = project(user, name="手填名称", follow=False)
        path = write_export(
            tmp_path / "fiction.json",
            [
                user_message("查询一个人名", project_hint="姓名查询"),
                user_message("Orca 派发写代码指令", "T2", project_hint="不存在的项目"),
            ],
            inventory=[manifest()],
        )
        sync(user, grant(user, "orca_export", path))
        before = call(user, "projects")
        assert {p["name"] for p in before["projects"]} == {manual["name"], "潮汐"}
        for p in before["projects"]:
            assert p["state"] == "candidate" and not p["bucket"]
            assert p["folder_check"] == {"state": "candidate", "verified_at": None}
            call(
                user,
                "projects/" + p["id"],
                "PATCH",
                409,
                **consent(p),
                name="改个名字",
                state="active",
                progress={"stage": "已有代码"},
            )
            follow(user, p, 409)
            status_choice(user, p, "working", 409)
        assert call(user, "projects") == before
        assert not user.state.accounts.calls


def test_selected_directory_verifies_without_follow_or_read_and_survives_restart(
    paths, tmp_path, monkeypatch
):
    from app.tools import project_folder

    root = sample(tmp_path)
    monkeypatch.setattr(project_folder, "select_folder", lambda: str(root))
    original = os.open

    def directories_only(path, flags, *args, **kwargs):
        if path == "private_file.py":
            pytest.fail("source opened")
        return original(path, flags, *args, **kwargs)

    with desktop(paths) as user:
        source = write_export(tmp_path / "export.json", [], inventory=[manifest()])
        sync(user, grant(user, "orca_export", source))
        (p,) = call(user, "projects")["projects"]
        with monkeypatch.context() as scope:
            scope.setattr(os, "open", directories_only)
            result = verify(user, p)
        verified = result["project"]
        check = verified["folder_check"]
        assert verified["state"] == "candidate" and not verified["following"]
        assert check["state"] == "verified" and check["verified_at"] > 0
        assert verified["recorded_status"] is None
        assert result["events"][0]["action"] == "folder_verified"
        assert str(tmp_path) not in str(result) and "private_file" not in str(result)
        assert "never read this line" not in str(result)
        assert "未读取代码" in result["events"][0]["evidence"][0]["label"]
        follow(user, p, 409)
        after = follow(user, verified)["project"]
        assert after["following"] and after["recorded_status"] is None
        assert len(call(user, "sources")) == 1
    monkeypatch.setattr(project_folder, "select_folder", lambda: pytest.fail("reopened folder"))
    monkeypatch.setattr(project_folder, "inspect_selected", lambda *_: pytest.fail("rescanned"))
    with desktop(paths) as user:
        assert call(user, "reading/projects")["projects"] == [after]
        updated = status_choice(user, after, "working", 200)
        assert updated["project"]["recorded_status"] == "working"
        assert updated["project"]["folder_check"] == check
        q = project(user, name="第二个", follow=False)
        follow(user, q, 409)


def test_legacy_state_and_history_preserved_until_owner_checks(paths, tmp_path, monkeypatch):
    app = create_app(paths, accounts=FakeAccounts())
    with open_client(app) as client:
        sign_in(client)
        user = SimpleNamespace(client=client)
        p = project(user, "旧记录", due="2027-01-03", stage="已记录")
        assert "folder_check" not in p
    folder = sample(tmp_path, "旧记录")
    monkeypatch.setattr("app.tools.project_folder.select_folder", lambda: str(folder))
    with desktop(paths) as user:
        path = "projects/" + p["id"]
        old = call(user, path)
        assert old.pop("folder_check") == {"state": "legacy", "verified_at": None}
        assert old == p
        for status in ("working", "settled"):
            status_choice(user, p, status, 409)
        paused = follow(user, p, value=False)["project"]
        assert paused["state"] == "paused"
        follow(user, paused, 409)
        for state in ("active", "completed"):
            call(user, path, "PATCH", 409, **consent(paused), state=state)
        new = verify(user, paused)["project"]
        assert not new["following"] and new["stage"] == p["stage"]
        resumed = call(user, path, "PATCH", 200, **consent(new), state="active")
        assert resumed["due"] == p["due"] and resumed["events"][-1] == p["events"][0]
        assert resumed["folder_check"]["state"] == "verified"


def test_picker_cannot_be_forged_or_started_without_consent(paths, tmp_path, monkeypatch):
    from app.tools import project_folder

    def forbidden():
        pytest.fail("unexpected dialog")

    monkeypatch.setattr(project_folder, "select_folder", forbidden)
    with desktop(paths) as user:
        p = project(user, follow=False)
        for extra in ({"confirm": 1}, {"path": str(tmp_path)}, {"legacy_ui": True}, {"verified": True}):
            call(user, endpoint(p), "POST", 422, **{**consent(p), **extra})
        call(user, endpoint(p) + "?path=x", "POST", 422, **consent(p))
        call(user, endpoint(p), "POST", 409, confirm=True, version=99)
        call(user, endpoint({"id": "0" * 32}), "POST", 404, **consent(p))
        call(user, "projects", "POST", 422, name="潮汐", confirm=True, follow=True, verify_folder=1)
        with user.state.project_picker:
            verify(user, p, 422)
        user.client.cookies.clear()
        verify(user, p, 401)
    with desktop(paths, demonstration=True) as user:
        verify(user, p, 403)
        call(user, "projects", "POST", 403, name="潮汐", confirm=True, follow=True, verify_folder=True)


def test_cancel_reselect_and_check_after_concurrent_version_or_logout(paths, tmp_path, monkeypatch):
    import subprocess

    from app.tools import project_folder

    root = sample(tmp_path)
    with desktop(paths) as user:
        p = project(user, follow=False)

        def cancelled(*args, **kwargs):
            raise subprocess.CalledProcessError(1, "synthetic")

        with monkeypatch.context() as scope:
            scope.setattr(project_folder.subprocess, "run", cancelled)
            assert verify(user, p, 422)["error"]["code"] == "project_not_selected"
        assert call(user, "projects/" + p["id"]) == p

        def select_then_change():
            call(user, "projects/" + p["id"], "PATCH", 200, **consent(p), name="新名称")
            return str(root)

        with monkeypatch.context() as scope:
            scope.setattr(project_folder, "select_folder", select_then_change)
            scope.setattr(project_folder, "inspect_selected", lambda *_: pytest.fail("stale scan"))
            verify(user, p, 409)
        updated = call(user, "projects/" + p["id"])

        def select_then_logout():
            call(user, "session", "DELETE")
            return str(root)

        with monkeypatch.context() as scope:
            scope.setattr(project_folder, "select_folder", select_then_logout)
            scope.setattr(project_folder, "inspect_selected", lambda *_: pytest.fail("after logout"))
            verify(user, updated, 401)
        sign_in(user.client)
        assert call(user, "projects/" + p["id"]) == updated
        monkeypatch.setattr(project_folder, "select_folder", lambda: str(root))
        result = verify(user, updated)
        assert result["project"]["folder_check"]["state"] == "verified"


def test_own_source_only_rejects_unsafe_scopes_and_fake_projects(paths, tmp_path, monkeypatch):
    from app.tools import project_folder

    root = tmp_path / "虚构工程"
    root.mkdir()
    external = sample(tmp_path)
    link = tmp_path / "alias"
    link.symlink_to(external, target_is_directory=True)
    (root / "src").symlink_to(external / "src", target_is_directory=True)
    (root / "linked.py").symlink_to(external / "src" / "private_file.py")
    os.link(external / "src" / "private_file.py", root / "hardlink.py")
    (root / "empty.py").touch()
    for filename in (
        "PRD.md",
        "README.md",
        "package.json",
        "build.gradle.kts",
        "vite.config.js",
        "main.d.ts",
        "bundle.js",
        "index.min.js",
        "examples/main.py",
        "node_modules/module/app.js",
        "vendor/file.go",
        "dist/app.js",
        "generated/result.ts",
        ".hidden/app.ts",
        "backend/.venv/site-packages/dep.py",
        "frontend/build/bundle.js",
        "lib/third_party/dep.ts",
        "某个别的项目/app.py",
    ):
        path = root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    with desktop(paths) as user:
        for folder in (
            link,
            link / "src",
            root / "vendor",
            root / ".hidden",
            root / "PRD.md",
            root,
            tmp_path / "missing",
            root / "src",
            root / "backend" / ".venv",
        ):
            monkeypatch.setattr(project_folder, "select_folder", lambda folder=folder: str(folder))
            result = call(
                user,
                "projects",
                "POST",
                422,
                name="虚构工程",
                confirm=True,
                follow=True,
                verify_folder=True,
            )
            assert str(tmp_path) not in str(result)
        assert not call(user, "projects")["projects"]
        monkeypatch.setattr(project_folder, "select_folder", lambda: str(root))
        (root / "frontend" / "main.tsx").write_text("export default 1")
        checked = project(user, name="虚构工程", verify_folder=True)
        assert checked["state"] == "active" and checked["folder_check"]["state"] == "verified"
        assert "main.tsx" not in str(checked) and "export default" not in str(checked)
        assert not call(user, "sources")
        with monkeypatch.context() as scope:
            scope.setattr(project_folder, "MAX_ENTRIES", 0)
            assert verify(user, checked, 422)["error"]["code"] == "project_scan_limit"
        assert call(user, "projects/" + checked["id"]) == checked
