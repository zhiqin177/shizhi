"""Offline regressions for the Mac release. Never read the owner's settings or sources."""

import hashlib
import importlib
import json
from pathlib import Path

import pytest

from app.core.config import BACKEND
from app.tools import documents


@pytest.fixture
def tools(monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    return importlib.import_module("local_runtime"), importlib.import_module("pack_local")


def test_source_checkout_preserves_the_entire_kit_boundary(tmp_path, monkeypatch):
    kit = tmp_path / "kit"
    kit.mkdir()
    (kit / "kit.sh").touch()
    project = kit / "projects" / "拾知"
    monkeypatch.setattr(documents, "BACKEND", project / "backend")
    assert documents.installation_boundary(project / "backend") == kit
    fixture = kit / "projects" / "虚构测试" / "日报"
    fixture.mkdir(parents=True)
    with pytest.raises(documents.ReadIssue, match="invalid_path"):
        documents.authorized_location(str(fixture), "grok_folder")


@pytest.mark.parametrize("kind", ["grok_folder", "reports", "progress_drop"])
def test_sibling_folder_in_an_isolated_mac_install(tmp_path, monkeypatch, kind):
    project = tmp_path / "Mac 使用位置" / "拾知"
    protected = project / "backend"
    box = project.parent / "本人另行选择"
    protected.mkdir(parents=True)
    box.mkdir()
    monkeypatch.setattr(documents, "BACKEND", protected)
    assert documents.installation_boundary(protected) == project
    assert documents.authorized_location(str(box), kind) == box
    for location in (protected, project, protected / "reports"):
        with pytest.raises(documents.ReadIssue, match="invalid_path"):
            documents.authorized_location(str(location), kind)


@pytest.mark.parametrize(
    "name",
    [
        "../private.txt",
        "/external/file",
        "backend/.env",
        "backend/.env.local",
        ".ENV.production",
        "frontend/.next/standalone/.env",
        "a/.git/config",
        "backend/data/owner.json",
        "a/history.sqlite3",
        "backend/.venv/file",
        "docs/evidence/text.md",
        "backend/tests/probe.py",
        "cache/temp.db",
        "a/.npmrc",
        "key.pem",
        "a//b.txt",
        "a\\b.txt",
        "x:conf",
        "a/../secret.txt",
        "backend/__pycache__/x.pyc",
    ],
)
def test_rejects_private_and_ambiguous_paths(tools, name):
    runtime, pack = tools
    with pytest.raises(runtime.LaunchError):
        pack.safe_name(name)


def test_only_expected_release_code_is_shipped(tools):
    _, pack = tools
    assert {"desk_host", "reader_host", "demo_journal", "local_runtime", "daily_clips"} <= set(
        pack.SCRIPTS
    )
    assert not any(
        s.startswith(("smoke", "check", "relay", "phone_trial", "journal_trial")) for s in pack.SCRIPTS
    )
    for s in pack.SCRIPTS:
        assert (pack.ROOT / "scripts" / (s + ".py")).is_file()
    assert pack.READER == ("index.html", "assets/reader.js", "assets/reader.css")


def test_release_filters_secrets_and_build_paths_without_echo(tools):
    runtime, pack = tools
    for value in [
        b"sk-" + b"x" * 28,
        b"token=" + b"q" * 22,
        str(Path.home() / "somewhere").encode(),
        b"X" * 56,
    ]:
        with pytest.raises(runtime.LaunchError) as info:
            pack.bundled("server.js", value, {"synthetic": b"X" * 56})
        assert value not in str(info.value).encode()


def make_tree(frontend, files):
    index = {}
    for name, data in files.items():
        target = frontend.parent / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        index[name] = hashlib.sha256(data).hexdigest()
    manifest = frontend / "local-release.json"
    manifest.write_text(json.dumps({"format": 1, "files": index}))
    return manifest


def pin_desktop(project, runtime):
    """A tiny exported build with no database, user configuration or executable app."""
    local = project / ".local-desktop"
    local.mkdir(mode=0o700)
    files = {
        "backend/app/__init__.py": b"",
        "backend/app/main.py": b"fictional",
        "backend/app/core/config.py": b"fixture",
        "backend/app/tools/installed.py": b"fixture",
        "backend/alembic/env.py": b"fixture",
        "scripts/desk_host.py": b"fixture",
        "scripts/mac_desktop.py": b"fixture",
        "scripts/reader_host.py": b"fixture",
        "frontend/.next/BUILD_ID": b"fixed",
        "frontend/.next/shizhi-ready": b"fixed",
    }
    for name in runtime.READER:
        files["frontend/.next/reader/" + name] = b"fixture"
    for name in (
        "server.js",
        "node_modules/next/package.json",
        "public/icon.svg",
        "public/phosphor-license.txt",
        ".next/static/js/part.js",
        ".next/static/app.css",
        ".next/BUILD_ID",
        *runtime.TEMPLATES,
    ):
        files["frontend/.next/standalone/" + name] = b"fixed"
    manifest = make_tree(local / "frontend", files)
    (local / "active.sha256").write_text(hashlib.sha256(manifest.read_bytes()).hexdigest())
    return local


def test_desktop_root_is_opt_in_and_does_not_create_a_library(tools, tmp_path):
    runtime, _ = tools
    assert runtime.desktop_root(tmp_path, isolated=False) == tmp_path
    assert not list(tmp_path.iterdir())
    local = pin_desktop(tmp_path, runtime)
    assert runtime.desktop_root(tmp_path, isolated=False) == local
    assert runtime.desktop_root(tmp_path, isolated=True) == tmp_path
    assert not (tmp_path / "data").exists() and not (local / "data").exists()


def test_isolated_desktop_does_not_even_read_a_damaged_personal_install(tools, tmp_path, monkeypatch):
    runtime, _ = tools
    (tmp_path / ".local-desktop").mkdir()
    monkeypatch.setattr(
        runtime, "_read", lambda *_: pytest.fail("isolation must skip the installed build")
    )
    assert runtime.desktop_root(tmp_path, isolated=True) == tmp_path


@pytest.mark.parametrize(
    "problem",
    [
        "missing-pin",
        "different-manifest",
        "malformed",
        "unlisted",
        "missing-entry",
        "changed-script",
        "extra-migration",
        "unknown-link",
        "file-link",
        "linked-checksum",
        "linked-root",
        "dangling-root",
        "shared-write",
    ],
)
def test_bad_desktop_pin_never_falls_back_to_a_development_backend(tools, tmp_path, problem):
    runtime, _ = tools
    local = pin_desktop(tmp_path, runtime)
    checksum = local / "active.sha256"
    manifest = local / "frontend" / runtime.BUNDLE
    script = local / "scripts/desk_host.py"
    if problem == "missing-pin":
        checksum.unlink()
    elif problem == "different-manifest":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    elif problem == "malformed":
        manifest.write_bytes(b"{")
        checksum.write_text(hashlib.sha256(manifest.read_bytes()).hexdigest())
    elif problem == "unlisted":
        index = json.loads(manifest.read_text())
        del index["files"]["backend/app/main.py"]
        (local / "backend/app/main.py").unlink()
        manifest.write_text(json.dumps(index))
        checksum.write_text(hashlib.sha256(manifest.read_bytes()).hexdigest())
    elif problem == "missing-entry":
        script.unlink()
    elif problem == "changed-script":
        script.write_text("different")
    elif problem == "extra-migration":
        (local / "backend/alembic/extra.py").write_text("unexpected")
    elif problem == "unknown-link":
        (local / "scripts/other").symlink_to(tmp_path / "missing")
    elif problem in {"file-link", "linked-checksum"}:
        file = script if problem == "file-link" else checksum
        moved = file.rename(tmp_path / "relocated")
        file.symlink_to(moved)
    elif problem == "linked-root":
        moved = local.rename(tmp_path / "elsewhere")
        local.symlink_to(moved, target_is_directory=True)
    elif problem == "dangling-root":
        local.rename(tmp_path / "elsewhere")
        local.symlink_to(tmp_path / "not-there", target_is_directory=True)
    elif problem == "shared-write":
        local.chmod(0o770)
    with pytest.raises(runtime.LaunchError) as failure:
        runtime.desktop_root(tmp_path, isolated=False)
    assert str(tmp_path) not in str(failure.value)
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("damage", ["missing", "wrong", "link", "traversal", "malformed", "empty"])
def test_release_detects_damage_before_launch(tools, tmp_path, damage):
    runtime, pack = tools
    frontend = tmp_path / "frontend"
    name = pack.DESKTOP + "server.js"
    path = tmp_path / name
    manifest = make_tree(frontend, {name: b"test"})
    assert name in runtime.contents(frontend)
    if damage == "wrong":
        path.write_bytes(b"changed")
    elif damage == "missing":
        path.unlink()
    elif damage == "link":
        elsewhere = tmp_path / "other.js"
        path.rename(elsewhere)
        path.symlink_to(elsewhere)
    elif damage == "traversal":
        manifest.write_text(json.dumps({"format": 1, "files": {"../x.js": "unknown"}}))
    elif damage == "empty":
        manifest.write_text(json.dumps({"format": 1, "files": {}}))
    else:
        manifest.write_text("incomplete")
    with pytest.raises(runtime.LaunchError):
        runtime.contents(frontend)


def test_private_per_process_runtime_and_cleanup(tools, tmp_path):
    runtime, pack = tools
    names = set().union(*runtime.TEMPLATES.values())
    transient = {key: ("simulated-" + key).encode() for key in names}
    files = {pack.DESKTOP + "server.js": b"application"}
    for file, keys in runtime.TEMPLATES.items():
        name = pack.DESKTOP + file
        body = b"|".join(transient[key] for key in keys)
        files[name] = pack.bundled(name, body, transient)
        assert not any(value in files[name] for value in transient.values())
    frontend = tmp_path / "frontend"
    make_tree(frontend, files)
    (tmp_path / pack.DESKTOP / "extra.txt").write_text("excluded")
    with runtime.runtime(frontend) as first, runtime.runtime(frontend) as second:
        assert not (first / "extra.txt").exists()
        assert (first / "server.js").read_bytes() == b"application"
        for file in runtime.TEMPLATES:
            body = (first / file).read_bytes()
            assert b"__SHIZHI_RUNTIME_" not in body
            assert (second / file).read_bytes() != body
            assert body != (tmp_path / pack.DESKTOP / file).read_bytes()
        assert (first / ".next/server/preview-props.json").read_bytes() == (
            first / ".next/prerender-manifest.json"
        ).read_bytes()
    assert not first.exists() and not second.exists()


def build_source(runtime, tmp_path, version):
    base = tmp_path / ".next"
    desktop = base / "standalone"
    files = {}
    for name in (
        "server.js",
        "package.json",
        "node_modules/next/package.json",
        "public/icon.svg",
        "public/phosphor-license.txt",
        ".next/static/js/a.js",
        ".next/static/b.css",
        ".next/BUILD_ID",
        *runtime.TEMPLATES,
    ):
        file = desktop / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(version)
        files[name] = hashlib.sha256(file.read_bytes()).hexdigest()
    for name in runtime.READER:
        file = base / "reader" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(version)
    (base / "shizhi-ready").write_text(version)
    (base / "BUILD_ID").write_text(version)
    (base / runtime.SNAPSHOT).write_text(json.dumps({"format": 1, "build": version, "files": files}))
    return desktop


def test_source_tree_reuses_existing_build(tools, tmp_path):
    runtime, _ = tools
    assert not runtime.complete(tmp_path)
    with pytest.raises(runtime.LaunchError), runtime.runtime(tmp_path):
        pytest.fail("must not serve an incomplete source build")
    source = build_source(runtime, tmp_path, "one")
    with runtime.runtime(tmp_path) as folder:
        assert folder != source
        build_source(runtime, tmp_path, "two")
        with runtime.runtime(tmp_path) as other:
            assert (folder / ".next/static/js/a.js").read_text() == "one"
            assert (other / ".next/static/js/a.js").read_text() == "two"
    assert not folder.exists() and not other.exists() and source.exists()


def test_mixed_desktop_and_reader_builds_require_rebuild(tools, tmp_path):
    runtime, _ = tools
    base = tmp_path / ".next"
    build_source(runtime, tmp_path, "one")
    assert runtime.complete(tmp_path)
    (base / "shizhi-ready").write_text("old")
    assert not runtime.complete(tmp_path)
    (base / "shizhi-ready").write_text("one")
    (base / "reader/assets/reader.js").write_text("")
    assert not runtime.complete(tmp_path)


def test_release_runtime_uses_loopback_server_and_minimal_build_context(tools):
    _, pack = tools
    frontend = pack.FRONTEND
    pkg = json.loads((frontend / "package.json").read_text())
    assert pkg["scripts"]["start"].startswith("HOSTNAME=127.0.0.1 ")
    assert "standalone/server.js" in pkg["scripts"]["start"]
    assert "prepare-local.mjs" in pkg["scripts"]["build"]
    docker = (frontend / "Dockerfile").read_text()
    assert docker.count("FROM ") >= 2
    assert "USER node" in docker and 'CMD ["node", "server.js"]' in docker
    assert "EXPOSE 3000" in docker and "HOSTNAME=127.0.0.1" in docker
    assert "BACKEND_URL" not in docker
    ignore = (frontend / ".dockerignore").read_text().splitlines()
    assert ignore[0] == "**" and "**/.env*" in ignore
    assert not any(line in ignore for line in ("!node_modules", "!.next", "!dist", "!tests", "!.npmrc"))


def test_one_relay_choice_does_not_try_unapproved_provider(tools, monkeypatch):
    from types import SimpleNamespace

    trial = importlib.import_module("phone_trial")
    visited = []

    def refuse(host, *args):
        visited.append(host)
        raise trial.Unavailable("test only")

    monkeypatch.setattr(trial, "transport", refuse)
    exercise = trial.Trial(formal=True, pinggy_only=True)
    with exercise.connect(SimpleNamespace(demonstration=True)) as endpoint:
        assert endpoint is None
    assert visited == ["free.pinggy.io"] and exercise.process is None
    with (
        pytest.raises(RuntimeError, match="虚构"),
        exercise.connect(SimpleNamespace(demonstration=False)),
    ):
        pytest.fail("never attach the personal instance")
    assert visited == ["free.pinggy.io"]


def test_smoke_batch_is_independent_and_once_only(tools, tmp_path, monkeypatch):
    from types import SimpleNamespace

    smoke = importlib.import_module("smoke_operations")
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    monkeypatch.setattr(smoke.Paths, "local", classmethod(lambda cls: cls(tmp_path, tmp_path / ".env")))
    a = smoke.locations(smoke.OPERATIONS)
    b = smoke.locations(smoke.RELEASE)
    assert a[0] == b[0] and a[1:] != b[1:]
    assert a[1].name == "check-operations-3-2" and a[3].name == "operations-3-2-once.json"
    assert b[1].name == "check-release-3-4" and b[3].name == "release-3-4-once.json"
    assert smoke.OPERATIONS.evidence.name == "阶段3-2"
    assert smoke.RELEASE.evidence.name == "阶段3-4"
    native = smoke.locations(smoke.NATIVE)
    assert native[1].name == "check-native-3-5" and native[3].name == "native-3-5-once.json"
    assert smoke.NATIVE.evidence.name == "阶段3-5"
    assert len({a[1], b[1], native[1]}) == len({a[3], b[3], native[3]}) == 3
    found = smoke.locations(smoke.DISCOVERY)
    assert found[1].name == "check-discovery-3-6" and found[3].name == "discovery-3-6-once.json"
    assert smoke.DISCOVERY.evidence.name == "阶段3-6"
    assert len({a[1], b[1], native[1], found[1]}) == len({a[3], b[3], native[3], found[3]}) == 4
    job = SimpleNamespace(id="a" * 32, provider=smoke.Provider.CHATGPT)
    smoke.reserve(found[0], smoke.DISCOVERY.name + "-once", job)
    assert found[3].is_file() and not b[3].exists() and not native[3].exists()
    desktop = smoke.locations(smoke.DESKTOP)
    assert desktop[1].name == "check-desktop-3-7" and desktop[3].name == "desktop-3-7-once.json"
    assert smoke.DESKTOP.evidence.name == "阶段3-7" and not desktop[3].exists()
    smoke.reserve(desktop[0], smoke.DESKTOP.name + "-once", job)
    with pytest.raises(SystemExit, match="已用过"):
        smoke.reserve(desktop[0], smoke.DESKTOP.name + "-once", job)
    with pytest.raises(SystemExit, match="已用过"):
        smoke.reserve(found[0], smoke.DISCOVERY.name + "-once", job)
    smoke.reserve(b[0], smoke.RELEASE.name + "-once", job)
    assert b[3].is_file() and not a[3].exists() and not native[3].exists()
    smoke.reserve(native[0], smoke.NATIVE.name + "-once", job)
    assert native[3].is_file()
    with pytest.raises(SystemExit, match="已用过"):
        smoke.reserve(native[0], smoke.NATIVE.name + "-once", job)
    with pytest.raises(SystemExit, match="已用过"):
        smoke.reserve(b[0], smoke.RELEASE.name + "-once", job)
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", str(tmp_path))
    with pytest.raises(SystemExit, match="独立"):
        smoke.locations(smoke.RELEASE)


def test_default_scan_check_requires_successful_desktop_run_and_its_own_marker(
    tools, tmp_path, monkeypatch
):
    from types import SimpleNamespace

    smoke = importlib.import_module("smoke_operations")
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    monkeypatch.setattr(smoke, "PRODUCT", tmp_path)
    monkeypatch.setattr(smoke.Paths, "local", classmethod(lambda cls: cls(tmp_path, tmp_path / ".env")))
    _, _, _, original = smoke.confirm_new_batch(smoke.DESKTOP)
    data, root, _, marker = smoke.locations(smoke.SCAN_DEFAULTS)
    assert marker != original and marker.name == "scan-defaults-3-7-once.json"
    assert root.name == "check-scan-defaults-3-7" and smoke.SCAN_DEFAULTS.prefix
    with pytest.raises(SystemExit, match="双击启动"):
        smoke.confirm_new_batch(smoke.SCAN_DEFAULTS)
    job = SimpleNamespace(id="d" * 32, provider=smoke.Provider.CHATGPT)
    smoke.reserve(data, smoke.DESKTOP.name + "-once", job)
    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "is_file", lambda p: True)
        row = (
            f"| 2000-01-01 | {smoke.DESKTOP.description} · ChatGPT 订阅 / test | 首测合规 | 0 | 通过 |"
        )
        for bad in ("", row.replace("通过", "失败"), row.replace("双击启动", "其他"), row + "\n" + row):
            ctx.setattr(Path, "read_text", lambda *_a, bad=bad, **_k: bad)
            with pytest.raises(SystemExit, match="禁止重发"):
                smoke.confirm_new_batch(smoke.SCAN_DEFAULTS)
        ctx.setattr(Path, "read_text", lambda *_a, **_k: row)
        assert smoke.confirm_new_batch(smoke.SCAN_DEFAULTS)[3] == marker
        smoke.reserve(data, smoke.SCAN_DEFAULTS.name + "-once", job)
        with pytest.raises(SystemExit, match="禁止重发"):
            smoke.confirm_new_batch(smoke.SCAN_DEFAULTS)


def test_icon_check_only_once_after_successful_first_sample(tools, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    smoke = importlib.import_module("smoke_operations")
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    monkeypatch.setattr(smoke, "PRODUCT", tmp_path)
    monkeypatch.setattr(smoke.Paths, "local", classmethod(lambda cls: cls(tmp_path, tmp_path / ".env")))
    first = smoke.confirm_new_batch(smoke.DISCOVERY)
    icons = smoke.locations(smoke.ICONS)
    assert first[1] != icons[1] and first[3] != icons[3]
    assert smoke.ICONS.evidence == smoke.DISCOVERY.evidence and smoke.ICONS.prefix
    assert icons[1].name == "check-app-icons-3-6" and icons[3].name == "app-icons-3-6-once.json"
    with pytest.raises(SystemExit, match="首次发现"):
        smoke.confirm_new_batch(smoke.ICONS)

    job = SimpleNamespace(id="b" * 32, provider=smoke.Provider.CHATGPT)
    smoke.reserve(first[0], smoke.DISCOVERY.name + "-once", job)
    with pytest.raises(SystemExit, match="禁止重发"):
        smoke.confirm_new_batch(smoke.DISCOVERY)
    with pytest.raises(SystemExit, match="首次发现"):
        smoke.confirm_new_batch(smoke.ICONS)
    # Mock the journal interface. Never open or write an evidence file.
    row = f"| 2000-01-01 | {smoke.DISCOVERY.description} · ChatGPT 订阅 / test | 首测合规 | 0 | 通过 |"
    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "is_file", lambda path: True)
        read = Mock()
        ctx.setattr(Path, "read_text", read)
        for result in ("", row.replace("通过", "失败"), row.replace("发现", "其他"), row + "\n" + row):
            read.return_value = result
            with pytest.raises(SystemExit, match="禁止重发"):
                smoke.confirm_new_batch(smoke.ICONS)
        read.return_value = row
        assert smoke.confirm_new_batch(smoke.ICONS) == icons
        icons[1].mkdir()
        with pytest.raises(SystemExit, match="禁止重发"):
            smoke.confirm_new_batch(smoke.ICONS)
        icons[1].rmdir()
        smoke.reserve(icons[0], smoke.ICONS.name + "-once", job)
        with pytest.raises(SystemExit, match="禁止重发"):
            smoke.confirm_new_batch(smoke.ICONS)
        with pytest.raises(SystemExit, match="已用过"):
            smoke.reserve(icons[0], smoke.ICONS.name + "-once", job)
