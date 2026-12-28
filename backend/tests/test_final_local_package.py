"""Offline startup preflight. All fixtures are inert files in a temporary project."""

import hashlib
import importlib
import json
from pathlib import Path

import pytest
from test_local_release import pin_desktop

SCRIPTS = ("scripts/launch.py", "scripts/local_runtime.py")
STATIC = "frontend/.next/standalone/.next/static/"
ICONS = (STATIC + "media/menu.abc123.svg", STATIC + "media/voice~3.4.svg")


def repin(local):
    """Recreate both layers of the inventory, including only files still present."""
    manifest = local / "frontend/local-release.json"
    active = local / "active.sha256"
    files = {
        p.relative_to(local).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in local.rglob("*")
        if p.is_file() and p not in {manifest, active}
    }
    raw = json.dumps({"format": 1, "files": files}, sort_keys=True).encode()
    manifest.write_bytes(raw)
    active.write_text(hashlib.sha256(raw).hexdigest() + "\n")


@pytest.fixture
def release(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    runtime = importlib.import_module("local_runtime")
    local = pin_desktop(tmp_path, runtime)
    (tmp_path / "scripts").mkdir()
    for name in SCRIPTS:
        for root in (tmp_path, local):
            (root / name).write_text("# " + name + " outer and inner\n")
    (local / "backend/pyproject.toml").write_text("# fictional build\n")
    for name in ICONS:
        (local / name).parent.mkdir(parents=True, exist_ok=True)
        (local / name).write_text("<svg/>")
    css = local / STATIC / "chunks/menu.css"
    css.parent.mkdir()
    css.write_text(
        '.one{mask:url("../media/menu.abc123.svg#menu")}'
        ".two{background:url(/_next/static/media/voice~3.4.svg?v=3)}"
    )
    repin(local)
    assert runtime.desktop_root(tmp_path, isolated=False) == local
    return runtime, local


def refuse(runtime, local):
    project = local.parent
    with pytest.raises(runtime.LaunchError, match="未打开资料库") as err:
        runtime.desktop_root(project, isolated=False)
    assert str(project) not in str(err.value)
    assert runtime.desktop_root(project, isolated=True) == project
    assert not (project / "data").exists() and not (local / "data").exists()


@pytest.mark.parametrize("name", SCRIPTS)
@pytest.mark.parametrize("fault", ["mismatch", "missing", "inner-omitted", "inner-replaced", "link"])
def test_preflight_requires_matching_launcher_pair(release, name, fault):
    runtime, local = release
    outer, inner = local.parent / name, local / name
    if fault == "mismatch":
        outer.write_text("# different host\n")
    elif fault == "missing":
        outer.unlink()
    elif fault == "link":
        outer.unlink()
        outer.symlink_to(inner)
    elif fault == "inner-omitted":
        inner.unlink()
    else:
        inner.write_text("# different embedded version\n")
    repin(local)
    refuse(runtime, local)


@pytest.mark.parametrize("also_omit_inner", [False, True])
def test_preflight_rejects_missing_outer_directory_on_a_release(release, also_omit_inner):
    runtime, local = release
    for name in SCRIPTS:
        (local.parent / name).unlink()
        if also_omit_inner:
            (local / name).unlink()
    (local.parent / "scripts").rmdir()
    repin(local)
    refuse(runtime, local)


@pytest.mark.parametrize("name", ICONS)
@pytest.mark.parametrize("fault", ["omitted", "empty"])
def test_reindexed_css_icon_loss_rejected_before_opening_library(release, name, fault):
    runtime, local = release
    icon = local / name
    original = icon.read_bytes()
    if fault == "omitted":
        icon.unlink()
    else:
        icon.write_bytes(b"")
    repin(local)
    refuse(runtime, local)
    with pytest.raises(runtime.LaunchError):
        runtime.contents(local / "frontend")
    icon.write_bytes(original)
    repin(local)
    assert runtime.desktop_root(local.parent, isolated=False) == local
