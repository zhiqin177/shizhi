"""Fictional isolated owners, private local socket frames and offline API contracts only."""

import io
import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from conftest import ORIGIN, PREFIX
from library_support import call, consent, project
from pydantic import ValidationError
from test_skill_receiving import BOX, SKILL, dispatch, enable, incoming, local, prepare, release, route

from app import skill_receiver as cli
from app.core.errors import AppError
from app.services import skill_receiver_host as host
from app.services import skill_receiving as receiving
from app.services.skill_enrollment import ENDPOINT, REGISTRY, administer, private_file, save_private

ROOT = "settings/skills/receivers"
BOX_DATA = {"role": BOX.role, "target": BOX.target, "project_id": None}


@pytest.fixture
def env(tmp_path, monkeypatch):
    with local(tmp_path) as t:
        version = enable(t)["version"]
        previous = prepare(t)
        paths = t.state.config.paths
        password = t.state.config.read().invite
        assert not (paths.data / REGISTRY).exists()
        assert not (paths.data / ENDPOINT).exists()
    monkeypatch.setattr(cli, "_password", lambda: password)
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", str(paths.data.parent))
    return SimpleNamespace(
        paths=paths,
        root=tmp_path,
        version=version,
        previous=previous,
        key=tmp_path / "test-private" / "test.key",
        receipt=tmp_path / "test-private" / "task.json",
    )


def register(env, action="install", box=None, key=None, **overrides):
    data = {"confirm": True, "password": cli._password(), **overrides}
    administer(env.paths, action, box or BOX_DATA, key or env.key, **data)


@contextmanager
def active(env, demo=False):
    with local(env.root) as t:
        t.client.headers["origin"] = ORIGIN
        t.state.desktop_entry = SimpleNamespace(demo=demo)
        with host.receiver_host(t.state):
            yield t
    assert not (env.paths.data / ENDPOINT).exists()


def draft(t, env, status=200, **changes):
    return call(
        t,
        ROOT + "/draft",
        "POST",
        status,
        **(
            {
                "confirm": True,
                "version": env.version,
                "skill": SKILL,
                "public_only": True,
                "subject": "虚构样本",
                **BOX_DATA,
            }
            | changes
        ),
    )


def invoke(env, action, **kw):
    return host.request(env.paths, env.key, {"action": action, **kw})


def test_explicit_registration_scoped_draft_and_atomic_rollback(env, monkeypatch):
    with active(env) as t:
        assert not t.state.skill_receivers and call(t, ROOT) == []
        assert not (env.paths.data / ENDPOINT).exists()
        draft(t, env, 403)
        with pytest.raises(AppError, match="busy"):
            register(env)
    register(env)
    with active(env, demo=True) as t:
        assert not t.state.skill_receivers and not (env.paths.data / ENDPOINT).exists()
        assert call(t, ROOT, status=403)["error"]["code"] == "restricted_mode"
    with active(env) as t:
        assert call(t, ROOT) == [BOX_DATA]
        assert call(t, route(env.previous) + "/delivery")["binding"] is None
        call(t, ROOT, status=403, extra="1")
        before = call(t, "skill-tasks")
        settings = call(t, "skills")
        draft(t, env, 403, target="other-recipient")
        draft(t, env, 403, target=None)
        draft(t, env, 403, role="coordinator")
        draft(t, env, 403, project_id="b" * 32)
        draft(t, env, 422, confirm=1)
        draft(t, env, 422, transport="remote")
        draft(t, env, 409, public_only=False)
        draft(t, env, 409, version=1)
        with monkeypatch.context() as m:
            preview = receiving.preview
            m.setattr(receiving, "preview", lambda *a: preview(*a).model_copy(update={"binding": None}))
            draft(t, env, 409)
        assert call(t, "skill-tasks") == before and call(t, "skills") == settings
        del t.client.headers["origin"]
        draft(t, env, 403)
        t.client.headers["origin"] = ORIGIN
        run = draft(t, env)
        assert run["state"] == "draft" and not run["sent"] and run["binding"]
        assert run == call(t, "skill-tasks/" + run["task_id"] + "/delivery")
        assert not invoke(env, "waiting")["tasks"]
        t.client.cookies.clear()
        call(t, ROOT, status=401)
        draft(t, env, 401)


def test_cli_end_to_end_no_automatic_ack_no_unreviewed_write(env, monkeypatch, capsys):
    assert (
        cli.main(
            [
                "install",
                "--role",
                BOX.role,
                "--target",
                BOX.target,
                "--credential",
                str(env.key),
                "--confirm",
            ]
        )
        == 0
    )
    assert env.key.stat().st_mode & 0o077 == 0
    base = ["--credential", str(env.key)]
    with active(env) as t:
        created = draft(t, env)
        task = {**created, "id": created["task_id"]}
        q = dispatch(t, task)
        identity = {"task_id": task["id"], "binding": q["binding"]}
        assert invoke(env, "waiting") == {"tasks": [task["id"]]}
        assert cli.main(["read", *base, "--task-id", task["id"], "--out", str(env.receipt)]) == 0
        assert json.loads(private_file(env.receipt)) == q
        assert cli.main(["read", *base, "--task-id", task["id"], "--out", str(env.receipt)]) == 1
        assert invoke(env, "waiting")["tasks"] == [task["id"]]
        fragment = {"part": 1, "total": 1, "quote": "虚构的一段原话。", "locator": "虚构样例第一段"}
        with pytest.raises(AppError):
            invoke(env, "offer", **identity, fragment=fragment)
    with active(env) as t:
        follow = [*base, "--receipt", str(env.receipt), "--confirm"]
        assert cli.main(["ack", *follow]) == 0
        assert invoke(env, "ack", **identity)["duplicate"]
        assert not invoke(env, "waiting")["tasks"]
        assert call(t, route(task) + "/delivery")["state"] == "received"
        monkeypatch.setattr(
            cli.sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(fragment).encode()))
        )
        assert cli.main(["offer", *follow]) == 0
        result = invoke(env, "offer", **identity, fragment=fragment)
        assert not result["approved"]
        slot = result["fragment_id"]
        assert call(t, route(task) + "/delivery/incoming") == [slot]
        assert not call(t, route(task) + "/progress")["received"]
        assert call(t, incoming(task, slot))["quote"] == fragment["quote"]
        assert release(t, task, slot)["complete"]
        assert call(t, route(task) + "/parts/1")["quote"] == fragment["quote"]
        assert not call(t, route(task) + "/delivery/incoming")
        call(t, route(task), "DELETE", **consent(q))
        with pytest.raises(AppError):
            invoke(env, "offer", **identity, fragment=fragment)
    out = capsys.readouterr()
    for value in (
        fragment["quote"],
        q["instruction"],
        cli._password(),
        json.loads(private_file(env.key))["secret"],
    ):
        assert value not in out.out + out.err


def test_revocation_rotation_and_alias_do_not_inherit_tasks(env):
    register(env)
    original = private_file(env.paths.data / REGISTRY)
    with active(env) as t:
        pending = draft(t, env)
        first = draft(t, env)
        q = dispatch(t, {**first, "id": first["task_id"]})
        assert invoke(env, "waiting")["tasks"] == [q["task_id"]]
    register(env, "revoke")
    disabled = private_file(env.paths.data / REGISTRY)
    (env.paths.data / REGISTRY).write_bytes(original)
    with active(env) as t:
        assert call(t, ROOT) == [] and not (env.paths.data / ENDPOINT).exists()
    (env.paths.data / REGISTRY).write_bytes(disabled)
    with active(env) as t:
        assert call(t, ROOT) == [] and not (env.paths.data / ENDPOINT).exists()
    fresh = env.key.with_name("second.key")
    register(env, key=fresh)
    with active(env) as t:
        with pytest.raises(AppError):
            invoke(env, "waiting")
        env.key = fresh
        assert not invoke(env, "waiting")["tasks"]
        assert not call(t, "skill-tasks/" + pending["task_id"] + "/delivery")["binding"]
        call(t, "skill-tasks/" + q["task_id"] + "/delivery", status=409)
        with pytest.raises(AppError):
            invoke(env, "read", task_id=q["task_id"])
        assert draft(t, env)["binding"]
    register(env, "disable")
    with active(env) as t:
        assert call(t, ROOT) == [] and not (env.paths.data / ENDPOINT).exists()


def test_identity_credential_permissions_and_invalid_installation_fail_closed(env):
    for bad in (
        {"target": "Main_Bot"},
        {"target": "grok-bot"},
        {"target": "PrimaryBot"},
        {"target": "default"},
        {"role": "orca"},
        {"project_id": "a" * 32},
        {"role": "orca", "project_id": "a" * 32},
    ):
        with pytest.raises((ValidationError, AppError)):
            register(env, box=BOX_DATA | bad)
    with pytest.raises(AppError):
        register(env, password="not-the-owner")
    with pytest.raises(AppError):
        register(env, confirm=False)
    assert not env.key.exists()
    register(env)
    with active(env) as t:
        env.key.chmod(0o644)
        with pytest.raises(AppError):
            invoke(env, "waiting")
        env.key.chmod(0o600)
        fake = env.key.with_name("invalid.key")
        raw = json.loads(private_file(env.key))
        save_private(fake, json.dumps({**raw, "secret": "0" * 64}).encode())
        with pytest.raises(AppError):
            host.request(env.paths, fake, {"action": "waiting"})
        with pytest.raises(ValidationError):
            invoke(env, "waiting", target=BOX.target)
        with pytest.raises(ValidationError):
            invoke(env, "release")
        assert not invoke(env, "waiting")["tasks"]
        assert t.client.post(PREFIX + ROOT + "/ack", json={}).status_code in (404, 405)
    file = env.paths.data / REGISTRY
    file.write_text(file.read_text().replace("specialist", "coordinator"))
    with active(env) as t:
        assert call(t, ROOT) == [] and not (env.paths.data / ENDPOINT).exists()


def test_orca_scope_and_other_recipient_cannot_claim(env):
    with local(env.root) as t:
        pr = project(t)
        row = enable(t, skill="project-progress")
    orca = {"role": "orca", "target": "local-development", "project_id": pr["id"]}
    other = env.key.with_name("orca.key")
    register(env)
    register(env, box=orca, key=other)
    with active(env) as t:
        assert call(t, ROOT) == [BOX_DATA, orca]
        fields = {
            **orca,
            "project_version": pr["version"],
            "version": row["version"],
            "skill": "project-progress",
            "public_only": False,
            "subject": None,
        }
        d = draft(t, env, **fields)
        q = dispatch(t, {**d, "id": d["task_id"]})
        assert not invoke(env, "waiting")["tasks"]
        with pytest.raises(AppError):
            invoke(env, "read", task_id=q["task_id"])
        request = {"action": "read", "task_id": q["task_id"]}
        assert host.request(env.paths, other, request)["delivery"] == q
        call(t, "projects/" + pr["id"], "PATCH", state="paused", **consent(pr))
        assert call(t, ROOT) == [BOX_DATA]
        with pytest.raises(AppError):
            host.request(env.paths, other, request)


def test_installed_cli_matches_the_outer_desktop_without_initializing_storage(tmp_path, monkeypatch):
    package = tmp_path / ".local-desktop"
    (package / "frontend").mkdir(parents=True)
    monkeypatch.setattr(cli, "BACKEND", package / "backend")
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    with pytest.raises(AppError):
        cli.receiver_paths()
    (package / "frontend/local-release.json").write_text("{}")
    assert cli.receiver_paths() == cli.Paths(tmp_path / "data", tmp_path / "backend/.env")
    override = tmp_path / "isolated"
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", str(override))
    assert cli.receiver_paths() == cli.Paths(override / "data", override / ".env")
    assert not (tmp_path / "data").exists() and not override.exists()
