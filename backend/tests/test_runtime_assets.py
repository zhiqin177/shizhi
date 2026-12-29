"""Packaging must be checked independently of the list the packer happened to use."""

import importlib
from pathlib import Path

import pytest
from test_final_local_package import refuse, repin
from test_local_release import pin_desktop

ASSETS = {
    "services/organizer.py": ("services/prompts/organizer.v1.txt",),
    "services/workspace_proof.py": ("services/prompts/workspace.v1.txt",),
    "services/methods.py": ("resources/methods.json",),
    "services/permissions.py": (
        "resources/examples.json",
        "resources/library_check.json",
        "resources/insights_check.json",
    ),
    "tools/accounts.py": ("tools/harness.yml", "tools/harness.mjs"),
    "services/skill_authoring.py": ("services/prompts/skill_author.v1.txt",),
    "services/project_purpose.py": ("services/prompts/project_purpose.v1.txt",),
    "tools/providers.py": ("services/prompts/summary.v1.txt",),
    "tools/companion_flash.py": ("tools/companion_flash.yml", "tools/companion_flash.mjs"),
    "tools/figure_text.py": ("tools/figure_text.m",),
    "tools/voice.py": ("tools/voice.swift",),
    "tools/qwen_voice.py": ("tools/qwen_voice.mjs",),
    "tools/sentence_vectors.py": ("tools/sentence_vectors.m",),
}
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def runtime(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return importlib.import_module("local_runtime")


def test_release_assets_include_cold_imports_and_optional_local_tools(runtime):
    pack = importlib.import_module("pack_local")
    required = {name for names in ASSETS.values() for name in names}
    assert len(pack.RESOURCES) == len(required)
    assert set(pack.RESOURCES) == required
    for name in required:
        path = ROOT / "backend/app" / name
        assert path.resolve() == path and path.is_file() and path.read_bytes().strip()
        raw = path.read_bytes()
        assert pack.bundled("backend/app/" + name, raw, {}) == raw
        with pytest.raises(runtime.LaunchError):
            pack.bundled("backend/app/" + name, b"   ", {})


@pytest.mark.parametrize(
    ("module", "name"),
    [(module, name) for module, names in ASSETS.items() for name in names],
)
@pytest.mark.parametrize("damage", ["omit_and_repin", "blank_and_repin"])
def test_startup_catches_self_consistent_missing_assets(runtime, tmp_path, module, name, damage):
    package = pin_desktop(tmp_path, runtime)
    app = package / "backend/app"
    for file in (module, *ASSETS[module]):
        path = app / file
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("fictional")
    repin(package)
    assert runtime.desktop_root(tmp_path, isolated=False) == package
    target = app / name
    if damage == "omit_and_repin":
        target.unlink()
    else:
        target.write_bytes(b" \n\t")
    repin(package)
    refuse(runtime, package)
    with pytest.raises(runtime.LaunchError):
        runtime.contents(package / "frontend")
    target.write_text("fictional")
    repin(package)
    assert runtime.desktop_root(tmp_path, isolated=False) == package
