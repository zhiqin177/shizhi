"""Bounded project discovery using synthetic metadata in disposable local folders."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.errors import AppError
from app.tools import project_folder as finder


def source(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fictional code not to be read")
    return path


def test_nonstandard_engine_folder_counts_without_prd_or_git(tmp_path):
    root = tmp_path / "潮汐观测"
    p = source(root / "engine" / "wave.rs")
    proof = finder.inspect_selected(str(root), tmp_path / "db")
    assert proof.strength == "strong" and proof.source_count == 1
    assert proof.latest_at == p.stat().st_mtime_ns // 1_000_000


def test_workspace_discovers_children_without_promoting_its_tools(tmp_path):
    root = tmp_path / "workspace"
    source(root / "kit.sh")
    source(root / "verify.sh")
    source(root / "projects" / "松风" / "engine" / "forest.py")
    source(root / "projects" / "夜航" / "src" / "nav.py")
    source(root / "麦田" / "main.py")
    got = finder.scan_root(str(root), tmp_path / "db")
    assert {item.name: item.location for item in got.entries} == {
        "松风": "projects/松风",
        "夜航": "projects/夜航",
        "麦田": "麦田",
    }


def test_standalone_and_workspace_agree_on_metadata_and_duplicate_hints(tmp_path, monkeypatch):
    root, data = tmp_path / "工作区", tmp_path / "data"
    a = root / "projects" / "潮汐"
    b = root / "同形独立目录"
    first = source(a / "engine" / "internal_only.rs")
    newer = source(a / "frontend" / "src" / "model.tsx")
    source(b / "frontend" / "src" / "model.tsx")
    source(b / "engine" / "internal_only.rs")
    source(b / "PRD.md")
    source(b / "frontend" / "node_modules" / "fake" / "dep.js")
    source(b / ".git" / "hooks" / "hook.sh")
    source(root / "待核" / "main.py")
    os.utime(first, ns=(1_600_000_000_000_000_000,) * 2)
    os.utime(newer, ns=(1_650_000_000_000_000_000,) * 2)
    opener = os.open

    def dirs_only(name, flags, *args, **kwargs):
        assert flags & os.O_DIRECTORY and flags & os.O_NOFOLLOW
        return opener(name, flags, *args, **kwargs)

    def denied(*args, **kwargs):
        pytest.fail("read file contents or invoked a tool")

    with monkeypatch.context() as scope:
        scope.setattr(os, "open", dirs_only)
        scope.setattr("builtins.open", denied)
        scope.setattr(Path, "open", denied)
        scope.setattr(finder.subprocess, "run", denied)
        batch = finder.scan_root(str(root), data)
        direct = finder.scan_root(str(a), data)
        container = finder.scan_root(str(a.parent), data)
        proof = finder.inspect_selected(str(a), data)
        member = finder.inspect_member(str(root), data, batch.identity, "projects/潮汐")

    rows = {item.name: item.observation for item in batch.entries}
    assert set(rows) == {"潮汐", "同形独立目录", "待核"}
    assert direct.entries[0].location == "." and direct.entries[0].name == a.name
    assert container.entries[0].location == a.name and len(container.entries) == 1
    assert proof.shape and len(proof.shape) == 64
    for result in [
        rows[a.name],
        container.entries[0].observation,
        direct.entries[0].observation,
        member,
    ]:
        assert result.source_count == 2 and result.strength == "strong"
        assert result.identity == proof.identity == direct.identity
        assert result.latest_at == 1_650_000_000_000
        assert result.shape == proof.shape == rows[b.name].shape
        assert result.identity != rows[b.name].identity
    assert rows["待核"].strength == "weak" and rows["待核"].shape is None
    assert "本人" in str(rows["待核"].signals)
    assert not any(
        part in repr(batch) for part in [str(root), "internal_only", "model.tsx", "projects/潮汐"]
    )
    first.write_bytes(b"changed size")
    changed = finder.inspect_selected(str(a), data)
    assert changed.shape != proof.shape and changed.identity == proof.identity


def test_identity_survives_rename_not_recreation_and_never_scans_mismatch(tmp_path, monkeypatch):
    root, data = tmp_path / "客户工程", tmp_path / "private-data"
    a = root / "松林"
    source(a / "main.py")
    initial = finder.scan_root(str(root), data)
    a.rename(root / "听松")
    renamed = finder.scan_root(str(root), data, expected=initial.identity)
    assert renamed.entries[0].name == "听松"
    assert renamed.entries[0].observation.identity == initial.entries[0].observation.identity
    source(a / "main.py")
    assert (
        finder.inspect_member(str(root), data, initial.identity, "松林").identity
        != initial.entries[0].observation.identity
    )
    root.rename(tmp_path / "新位置")
    source(root / "被替换" / "app.js")
    with monkeypatch.context() as scope:
        scope.setattr(os, "scandir", lambda *_: pytest.fail("enumerated a replacement"))
        with pytest.raises(AppError, match="project_root_changed"):
            finder.scan_root(str(root), data, expected=initial.identity)
        with pytest.raises(AppError, match="project_root_changed"):
            finder.inspect_member(str(root), data, initial.identity, "被替换")


def test_no_dependency_worktree_private_or_other_product_as_own_source(tmp_path):
    data, root = tmp_path / "db", tmp_path / "研发集合"
    for relative in (
        "docs",
        "tools",
        "scripts",
        "test",
        "vendor",
        "assets",
        "app",
        "backend",
        "frontend",
        "临时版本",
        "目标-备份",
        "目标 (副本)",
        "target-copy",
        "draft.tmp",
        "foo.backup-20310416",
        "backup",
        "demo",
        "template",
        "worktrees",
        "node_modules",
        "fixtures",
        "examples",
        ".hidden",
        "site-packages",
        "dist",
        "build",
        "generated",
        "src",
        "引擎",
        "子项目样例",
        "case" + "@" + "example.invalid",
        "密钥文件",
        "令牌",
        "x" * 101,
    ):
        source(root / relative / "main.ts")
    source(root / "指向工作树" / ".git")
    source(root / "指向工作树" / "engine" / "main.rs")
    source(root / "合法项目" / "engine" / "reader.py")
    source(root / "合法项目" / "backend" / "node_modules" / "plugin" / "tool.js")
    source(root / "合法项目" / "frontend" / "generated" / "auto.js")
    source(root / "合法项目" / "frontend" / "client.min.js")
    source(root / "合法项目" / "frontend" / "样例" / "main.ts")
    source(root / "空项目" / "src" / "x.ts").write_bytes(b"")
    source(root / "只有文档" / "PRD.md")
    source(root / "只有文档" / "package.json")
    source(root / "只有文档" / "vite.config.ts")
    source(root / "只有文档" / "某个别的项目" / "app.py")
    source(root / "kit.sh")
    source(root / "verify.sh")
    batch = finder.scan_root(str(root), data)
    assert [(row.name, row.observation.source_count) for row in batch.entries] == [("合法项目", 1)]
    for leaf in ["只有文档", "指向工作树", "目标-备份", "foo.backup-20310416"]:
        with pytest.raises(AppError):
            finder.inspect_selected(str(root / leaf), data)


def test_scoped_member_read_never_enumerates_siblings_and_rejects_escapes(tmp_path, monkeypatch):
    data, root = tmp_path / "private", tmp_path / "workspace"
    path = root / "projects" / "海岛"
    source(path / "index.js")
    source(root / "其他" / "main.py")
    linked = tmp_path / "未授权"
    source(linked / "main.py")
    (root / "projects" / "链接").symlink_to(linked, target_is_directory=True)
    (root / "alias").symlink_to(linked, target_is_directory=True)
    (root / "hard").mkdir()
    os.link(linked / "main.py", root / "hard" / "hard.py")
    (root / "hard" / "unsafe.py").symlink_to(linked / "main.py")
    batch = finder.scan_root(str(root), data)
    assert {item.name for item in batch.entries} == {"海岛", "其他"}
    listed = []
    original = os.scandir

    def count(fd):
        listed.append(os.fstat(fd).st_ino)
        return original(fd)

    with monkeypatch.context() as scope:
        scope.setattr(os, "scandir", count)
        found = finder.inspect_member(str(root), data, batch.identity, "projects/海岛")
        assert found.strength == "weak"
        assert listed == [path.stat().st_ino]
        for location in (
            None,
            "",
            "..",
            "../未授权",
            "/absolute",
            "projects/../未授权",
            "projects//海岛",
            "projects/链接",
            "alias",
            "other/海岛",
            "projects/海岛/src",
            "projects/.hidden",
            "projects/.",
            "./其他",
            "projects/海岛\x00",
            "projects/..",
            "projects/海岛/",
        ):
            with pytest.raises(AppError) as exc:
                finder.inspect_member(str(root), data, batch.identity, location)
            assert "未授权" not in str(exc.value) and str(root) not in str(exc.value)
        assert listed == [path.stat().st_ino]


def test_scan_stops_on_revocation_and_limits_without_returning_partial_candidates(
    tmp_path, monkeypatch
):
    root, data = tmp_path / "projects", tmp_path / "db"
    for index in range(4):
        source(root / f"工程{index}" / "engine" / "main.rs")
    calls = 0

    def revoke():
        nonlocal calls
        calls += 1
        return calls < 4

    with pytest.raises(AppError, match="project_scan_revoked"):
        finder.scan_root(str(root), data, active=revoke)
    assert calls == 4
    with monkeypatch.context() as scope:
        scope.setattr(os, "scandir", lambda *_: pytest.fail("enumerated after revocation"))
        with pytest.raises(AppError, match="project_scan_revoked"):
            finder.scan_root(str(root), data, active=lambda: False)
    for key in ("MAX_PROJECTS", "MAX_SCAN_ENTRIES", "MAX_SCAN_SECONDS"):
        with monkeypatch.context() as scope:
            scope.setattr(finder, key, 0)
            with pytest.raises(AppError, match="project_scan_limit"):
                finder.scan_root(str(root), data)
    assert len(finder.scan_root(str(root), data).entries) == 4


def test_picker_and_root_restrictions_in_disposable_home_only(tmp_path, monkeypatch):
    home = tmp_path / "家"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    data = home / "本机库"
    for name in ("Documents", "Desktop", "Library", "Downloads", ".hidden", data.name):
        folder = home / name
        source(folder / "main.py")
        with pytest.raises(AppError, match="invalid_path"):
            finder.scan_root(str(folder), data)
    with pytest.raises(AppError, match="invalid_path"):
        finder.scan_root(str(home), data)
    root = home / "workspace"
    source(root / "青鸟" / "main.ts")
    link = home / "别名"
    link.symlink_to(root, target_is_directory=True)
    for folder in (link, link / "青鸟"):
        with pytest.raises(AppError, match="invalid_path"):
            finder.scan_root(str(folder), data)
    with monkeypatch.context() as scope:
        scope.setattr(os, "geteuid", lambda: -1)
        with pytest.raises(AppError, match="invalid_path"):
            finder.scan_root(str(root), data)
    with monkeypatch.context() as scope:
        scope.setattr(finder.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=b""))
        with pytest.raises(AppError, match="project_not_selected"):
            finder.select_root()


def test_selected_linked_workspace_only_visits_its_projects_container(tmp_path, monkeypatch):
    root, data = tmp_path / "工作区", tmp_path / "数据"
    source(root / ".git")
    source(root / "kit.sh")
    source(root / "scripts" / "helper.py")
    source(root / "忽略这项" / "src" / "app.ts")
    source(root / "projects" / "目录一" / "engine" / "app.swift")
    source(root / "projects" / "目录二" / ".git")
    source(root / "projects" / "目录二" / "main.py")
    original = os.open

    def checked_open(name, flags, *args, **kw):
        assert name not in {".git", "忽略这项", "scripts"}
        return original(name, flags, *args, **kw)

    with monkeypatch.context() as scope:
        scope.setattr(os, "open", checked_open)
        batch = finder.scan_root(str(root), data)
        assert [row.location for row in batch.entries] == ["projects/目录一"]
        proof = finder.inspect_member(str(root), data, batch.identity, "projects/目录一")
        assert proof.identity == batch.entries[0].observation.identity
        for loc in (".", "忽略这项", "projects/目录二"):
            with pytest.raises(AppError):
                finder.inspect_member(str(root), data, batch.identity, loc)


def test_authorized_parent_finds_workspace_products_and_never_promotes_parent_tools(tmp_path):
    root, data = tmp_path / "开发集合", tmp_path / "数据"
    source(root / "tools" / "maintenance.py")
    source(root / "scripts" / "dispatch.py")
    source(root / "task.py")
    for label in ("甲套件", "工作区", "atlas-workshop"):
        source(root / label / "kit.sh")
        source(root / label / "scripts" / "copy.py")
        source(root / label / "frontend" / "app.py")
        source(root / label / "projects" / "松风" / "engine" / "app.py")
    source(root / "独立项目" / "src" / "main.py")
    source(root / "不应进入" / ".git")
    source(root / "不应进入" / "projects" / "候选" / "main.py")
    source(root / "中间层" / "更深工作区" / "projects" / "忽略" / "main.py")
    batch = finder.scan_root(str(root), data)
    assert {row.location for row in batch.entries} == {
        "甲套件/projects/松风",
        "工作区/projects/松风",
        "atlas-workshop/projects/松风",
        "独立项目",
    }
    for row in batch.entries:
        binding = finder.inspect_member(str(root), data, batch.identity, row.location)
        assert binding.identity == row.observation.identity
    for invalid in (
        "不应进入/projects/候选",
        "中间层/更深工作区/projects/忽略",
        "../projects/松风",
        "工作区/scripts/松风",
        "工作区/../松风",
    ):
        with pytest.raises(AppError):
            finder.inspect_member(str(root), data, batch.identity, invalid)


def test_renaming_or_replacing_before_opening_a_child_never_reads_replacement(tmp_path, monkeypatch):
    root, data = tmp_path / "projects", tmp_path / "db"
    victim = root / "约定目录"
    source(victim / "src" / "main.py")
    before = finder.scan_root(str(root), data)
    listed = []
    opened, scandir = os.open, os.scandir

    def replace(name, flags, *args, **kwargs):
        if name == victim.name:
            victim.rename(tmp_path / "收起")
            source(victim / "main.py")
        return opened(name, flags, *args, **kwargs)

    def trace(fd):
        listed.append(os.fstat(fd).st_ino)
        return scandir(fd)

    with monkeypatch.context() as scope:
        scope.setattr(os, "scandir", trace)
        scope.setattr(os, "open", replace)
        with pytest.raises(AppError, match="project_root_changed"):
            finder.scan_root(str(root), data, expected=before.identity)
    assert listed == [root.stat().st_ino]


def test_replacement_mid_scan_and_failing_consent_check_never_publish_results(tmp_path, monkeypatch):
    root, data = tmp_path / "projects", tmp_path / "db"
    source(root / "松林" / "main.py")
    before = finder.scan_root(str(root), data)
    original = os.scandir

    def move(fd):
        if os.fstat(fd).st_ino == root.stat().st_ino:
            root.rename(tmp_path / "收起")
            source(root / "替代" / "main.py")
        return original(fd)

    with monkeypatch.context() as scope:
        scope.setattr(os, "scandir", move)
        with pytest.raises(AppError, match="project_root_changed"):
            finder.scan_root(str(root), data, expected=before.identity)

    def unavailable():
        raise RuntimeError(str(root))

    with pytest.raises(AppError, match="project_scan_revoked") as exc:
        finder.scan_root(str(root), data, active=unavailable)
    assert str(root) not in str(exc.value)


def test_records_cannot_be_inferred_from_equivalent_project_shapes_or_system_files(tmp_path):
    root = tmp_path / "projects"
    data = root / "仅供本机存放"
    source(data / "main.py")
    source(root / "仅依赖" / "src" / "vendor.js")
    source(root / "仅构建" / "frontend" / "dist-web" / "a.js")
    source(root / "仅样例" / "src" / "app.example.py")
    source(root / "仅生成物" / "src" / "target" / "app.js")
    source(root / "仅生成物" / "src" / "generated_pb2_grpc.py")
    source(root / "仅备份" / "src" / "reader.bak.py")
    source(root / "仅归档" / "outputs" / "app.py")
    source(root / ("假工程-13" + "0" * 9) / "main.py")
    source(root / "配置项-credentials" / "main.py")
    source(root / ("工程-" + "1a" * 16) / "main.py")
    assert finder.scan_root(str(root), data).entries == ()


def test_nonstandard_package_names_and_per_project_bounds(tmp_path, monkeypatch):
    root = tmp_path / "projects"
    data = tmp_path / "db"
    for label, module in (
        ("Frost-Meter", "frost_meter"),
        ("量表", "业务引擎"),
        ("潮汐", "core-native"),
    ):
        source(root / label / module / "entry.py")
    scan = finder.scan_root(str(root), data)
    assert len(scan.entries) == 3
    for item in scan.entries:
        checked = finder.inspect_member(str(root), data, scan.identity, item.location)
        assert item.observation.identity == checked.identity
        assert checked.strength == "strong"
    with monkeypatch.context() as scope:
        scope.setattr(finder, "MAX_ENTRIES", 1)
        with pytest.raises(AppError, match="project_scan_limit"):
            finder.inspect_member(str(root), data, scan.identity, "潮汐")
        with pytest.raises(AppError, match="project_scan_limit"):
            finder.scan_root(str(root), data, expected=scan.identity)


def test_batch_ceiling_and_complete_recovery(tmp_path):
    root, data = tmp_path / "projects", tmp_path / "db"
    for index in range(finder.MAX_PROJECTS):
        source(root / f"项目{index}" / "engine" / "a.py")
        source(root / f"项目{index}" / "src" / "b.py")
    batch = finder.scan_root(str(root), data)
    assert len(batch.entries) == finder.MAX_PROJECTS
    assert all(row.observation.source_count == 2 for row in batch.entries)
    assert len({row.observation.identity for row in batch.entries}) == finder.MAX_PROJECTS
    assert len({row.observation.shape for row in batch.entries}) == 1
    extra = source(root / "另一个" / "main.py")
    with pytest.raises(AppError, match="project_scan_limit"):
        finder.scan_root(str(root), data)
    extra.parent.rename(tmp_path / "移出")
    after = finder.scan_root(str(root), data, expected=batch.identity)
    assert [row.observation.identity for row in batch.entries] == [
        row.observation.identity for row in after.entries
    ]


def test_declared_file_can_remain_a_candidate_without_becoming_live_code(tmp_path):
    from app.tools.project_inventory import project_folders

    declared = [
        {
            "folder": "导出资料夹",
            "files": [{"kind": "source", "path": "导出资料夹/example.py", "bytes": 8}],
        }
    ]
    assert project_folders(declared) == ("导出资料夹",)
    root = tmp_path / "projects"
    source(root / "可疑输入" / "example.py")
    assert finder.scan_root(str(root), tmp_path / "db").entries == ()
