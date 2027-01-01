"""Desktop, temporary folders and virtual picker only. No host applications."""

import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import sign_in
from library_support import call
from test_project_folder import desktop, sample

from app.core.errors import AppError
from app.services import project_selection
from app.tools import project_folder

API = "reading/project-index/manual/"
NAME = "虚构阅读器"


@pytest.fixture
def chosen(tmp_path, monkeypatch):
    folder = sample(tmp_path, "虚构根目录")
    monkeypatch.setattr(project_folder, "select_folder", lambda: str(folder))
    return folder


def preview(user, status=200):
    return call(user, API + "preview", "POST", status, confirm=True, name=NAME)


def confirm(user, receipt, status=201, name=NAME):
    return call(user, API + "confirm", "POST", status, confirm=True, id=receipt["id"], name=name)


def cancel(user, receipt):
    return call(user, API + "cancel", "POST", confirm=True, id=receipt["id"])["discarded"]


def untouched(user):
    assert not call(user, "projects")["projects"]
    assert not call(user, "sources")
    assert not call(user, "reading/project-index")["roots"]


def test_only_explicit_confirm_creates_one_and_never_reads_files(paths, chosen, monkeypatch):
    original = os.open

    def directories_only(path, flags, *args, **kwargs):
        if str(path).endswith("private_file.py"):
            pytest.fail("source content opened")
        return original(path, flags, *args, **kwargs)

    with desktop(paths) as user:
        monkeypatch.setattr(os, "open", directories_only)
        receipt = preview(user)
        untouched(user)
        assert receipt == dict(
            id=receipt["id"],
            folder=chosen.name,
            name=NAME,
            schema_version="project.folder.v1",
            strength="strong",
            source_count=1,
        )
        monkeypatch.setattr(project_folder, "select_folder", lambda: pytest.fail("second picker"))
        created = confirm(user, receipt)
        assert created["state"] == "active" and created["folder_check"]["state"] == "verified"
        assert created["name"] == NAME
        for text in (str(chosen.parent), "private_file", "never read this line"):
            assert text not in str((receipt, created))
        assert confirm(user, receipt, 409)["error"]["code"] == "project_selection_stale"
        assert not cancel(user, receipt)
        assert not call(user, "reading/project-index")["roots"]
        assert not call(user, "sources")
    with desktop(paths) as user:
        items = call(user, "projects")["projects"]
        assert [p["id"] for p in items] == [created["id"]]
        assert items[0]["folder_check"]["state"] == "verified"


def test_requires_active_desktop_and_strict_input(paths, monkeypatch):
    monkeypatch.setattr(project_folder, "select_folder", lambda: pytest.fail("unexpected picker"))
    with desktop(paths, demonstration=True) as user:
        preview(user, 403)
    with desktop(paths) as user:
        for extra in (
            {"confirm": 1},
            {"confirm": False},
            {"name": "  "},
            {"path": "/fictional"},
            {"location": "/fictional"},
            {"follow": True},
            {"id": "f" * 32},
        ):
            call(user, API + "preview", "POST", 422, **({"name": NAME, "confirm": True} | extra))
        call(user, API + "preview?path=test", "POST", 422, name=NAME, confirm=True)
        for extra in ({"confirm": False}, {"id": "no"}, {"location": "/fictional"}, {"verified": True}):
            call(
                user,
                API + "confirm",
                "POST",
                422,
                **({"name": NAME, "confirm": True, "id": "f" * 32} | extra),
            )
        with user.state.project_picker:
            preview(user, 409)
        untouched(user)
        user.client.cookies.clear()
        preview(user, 401)


@pytest.mark.parametrize("change", ["cancel", "refresh", "name", "expiry", "logout", "restart"])
def test_selection_is_ephemeral_and_bound_to_the_request(paths, chosen, monkeypatch, change):
    with desktop(paths) as user:
        receipt = preview(user)
        if change == "cancel":
            assert cancel(user, receipt)
        elif change == "refresh":
            assert preview(user)["id"] != receipt["id"]
        elif change == "name":
            confirm(user, receipt, 409, name="另一个名称")
        elif change == "expiry":
            monkeypatch.setattr(project_selection, "TTL", 0)
            receipt = preview(user)
        elif change == "logout":
            call(user, "session", "DELETE")
            confirm(user, receipt, 401)
            sign_in(user.client)
        monkeypatch.setattr(project_selection, "inspect_member", lambda *_: pytest.fail("inspected"))
        if change != "restart":
            confirm(user, receipt, 409)
        untouched(user)
    with desktop(paths) as user:
        confirm(user, receipt, 409)
        untouched(user)


@pytest.mark.parametrize("change", ["replace", "more", "missing", "same_count", "symlink"])
def test_confirmation_rechecks_own_folder_metadata(paths, chosen, monkeypatch, change):
    with desktop(paths) as user:
        receipt = preview(user)
        if change in ("replace", "symlink"):
            moved = chosen.rename(chosen.parent / "原文件夹")
            if change == "replace":
                sample(chosen.parent, chosen.name)
            else:
                chosen.symlink_to(moved, target_is_directory=True)
            monkeypatch.setattr(project_folder, "_list", lambda *_: pytest.fail("replacement scanned"))
        elif change == "more":
            (chosen / "src" / "extra.js").write_text("fiction")
        elif change == "missing":
            (chosen / "src" / "private_file.py").unlink()
        else:
            os.utime(chosen / "src" / "private_file.py", (1000000000, 1000000000))
        assert confirm(user, receipt, 409)["error"]["code"] == "project_selection_stale"
        untouched(user)


def test_demo_file_does_not_supply_source_evidence(paths, chosen):
    (chosen / "src" / "private_file.py").rename(chosen / "demo.py")
    with desktop(paths) as user:
        assert preview(user, 422)["error"]["code"] == "project_no_source"
        untouched(user)


def test_root_script_is_not_enough_to_follow(paths, chosen):
    (chosen / "src" / "private_file.py").rename(chosen / "main.py")
    with desktop(paths) as user:
        receipt = preview(user)
        assert receipt["strength"] == "weak"
        assert confirm(user, receipt, 409)["error"]["code"] == "project_weak"
        untouched(user)


@pytest.mark.parametrize("when", ["choosing", "after_check"])
def test_session_revoked_mid_operation(paths, chosen, monkeypatch, when):
    with desktop(paths) as user:
        if when == "choosing":

            def logout():
                call(user, "session", "DELETE")
                return str(chosen)

            monkeypatch.setattr(project_folder, "select_folder", logout)
            monkeypatch.setattr(project_folder, "inspect_selected", lambda *_: pytest.fail("scan"))
            preview(user, 401)
        else:
            receipt = preview(user)

            def recheck(*args):
                proof = project_folder.inspect_member(*args)
                call(user, "session", "DELETE")
                return proof

            monkeypatch.setattr(project_selection, "inspect_member", recheck)
            confirm(user, receipt, 401)
        sign_in(user.client)
        untouched(user)


def test_other_session_cannot_drop_or_consume_and_racing_replays_are_blocked(chosen, tmp_path):
    pool = project_selection.Selections()
    proof = project_folder.inspect_selected(str(chosen), tmp_path / "data")
    try:
        receipt = pool.add("owner", "first", NAME, str(chosen), proof)
        for owner, session in [("owner", "other"), ("someone", "first")]:
            assert not pool.discard(receipt.id, owner, session)
            with pytest.raises(AppError, match="project_selection_stale"):
                pool.take(owner, session, receipt)

        def attempt(_):
            try:
                return pool.take("owner", "first", receipt).proof == proof
            except AppError as exc:
                assert exc.code == "project_selection_stale"
                return False

        with ThreadPoolExecutor(max_workers=4) as workers:
            assert list(workers.map(attempt, range(8))).count(True) == 1
    finally:
        pool.close()
