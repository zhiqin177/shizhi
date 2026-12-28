"""Offline rehearsal for a pinned .local-desktop. Run with the isolated checkout's Python.

Only the current linked worktree is a CLI input. Never inspect an installed pin, import
launch.py, build an app, invoke a server, or touch the owner's data or configuration.
The fixture exercises the current outer/inner contract, not a historical .app or ZIP.
"""

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"

import local_runtime as rt
import pack_local as pack

MANIFEST = "frontend/" + rt.BUNDLE
ACTIVE = "active.sha256"
OUTER = ("scripts/launch.py", "scripts/local_runtime.py")


class Failure(RuntimeError):
    """Only static explanations reach the console."""


def require(condition, message):
    if not condition:
        raise Failure(message)


def isolated(root):
    # The public repository keeps the product at the top of its worktree.
    git = root / ".git"
    require(
        root == root.resolve(strict=True)
        and not git.is_symlink()
        and git.is_file()
        and git.read_text(encoding="utf-8").startswith("gitdir: ")
        and not any(
            (root / name).exists()
            for name in ("data", ".env", "backend/.env", ".local-desktop")
        ),
        "仅可在隔离工作树运行。",
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def manifest(files):
    return json.dumps(
        {"format": 1, "files": files}, sort_keys=True, ensure_ascii=False
    ).encode()


def pin(local, files):
    raw = manifest(files)
    write(local / MANIFEST, raw)
    write(local / ACTIVE, (digest(raw) + "\n").encode("ascii"))


def regular_files(folder):
    require(
        folder.resolve(strict=True) == folder and folder.is_dir(), "运行文件夹异常。"
    )

    def unreadable(_):
        raise Failure("运行目录无法完整读取。")

    for directory, folders, names in os.walk(
        folder, followlinks=False, onerror=unreadable
    ):
        folders[:] = [
            sub
            for sub in folders
            if sub not in pack.EXCLUDE and not sub.lower().startswith(".env")
        ]
        require(
            not any((Path(directory) / sub).is_symlink() for sub in folders),
            "运行目录含链接。",
        )
        for name in sorted(names):
            path = Path(directory) / name
            require(not path.is_symlink(), "运行目录含链接。")
            yield path


def inputs():
    # This is the installed runtime payload, not pack_local.select_files()'s distribution
    # wrapper. In particular it never validates or reads a .app, .command or demo library.
    for folder in ("app", "alembic"):
        for path in regular_files(ROOT / "backend" / folder):
            if path.suffix == ".py":
                yield path.relative_to(ROOT).as_posix(), path
    for item in pack.RESOURCES:
        yield "backend/app/" + item, ROOT / "backend" / "app" / item
    for name in ("backend/pyproject.toml", "backend/uv.lock"):
        yield name, ROOT / name
    for script in pack.SCRIPTS:
        name = "scripts/" + script + ".py"
        yield name, ROOT / name
    for item in ("BUILD_ID", "shizhi-ready", *("reader/" + s for s in rt.READER)):
        yield "frontend/.next/" + item, FRONTEND / ".next" / item
    standalone = FRONTEND / ".next/standalone"
    for path in regular_files(standalone):
        if path.suffix == ".map":
            continue
        rel = path.relative_to(standalone).as_posix()
        require(
            rel
            in {
                "server.js",
                "package.json",
                "public/icon.svg",
                "public/phosphor-license.txt",
            }
            or rel.startswith(("node_modules/", ".next/")),
            "前端运行目录含额外文件。",
        )
        yield pack.DESKTOP + rel, path


def stage(local):
    build = FRONTEND / ".next"
    require(not (FRONTEND / rt.BUNDLE).exists(), "需要原生产构建，不能复用已导出的包。")
    require(
        build.is_dir() and build.resolve(strict=True) == build,
        "前端构建目录缺失或异常。",
    )
    snapshot = rt._read(build / rt.SNAPSHOT)
    indexed = json.loads(snapshot)["files"]
    for name in indexed:
        pack.safe_name(pack.DESKTOP + name)
    require(rt.complete(FRONTEND), "生产构建、阅读端或图标清单不完整。")
    # The four Next build templates are cleaned in memory before any temporary write.
    transient = pack.ephemeral_values(build / "standalone")
    files = {}
    icons, referenced = set(), set()
    for name, source in inputs():
        pack.safe_name(name)
        require(name not in files, "运行清单重复。")
        raw = rt._read(source)
        if name.startswith(pack.DESKTOP):
            rel = name.removeprefix(pack.DESKTOP)
            if rel in indexed:
                require(digest(raw) == indexed[rel], "复制期间文件版本已变化。")
            else:
                require(
                    rel.startswith("node_modules/")
                    and source.suffix not in rt.RUNTIME_TYPES,
                    "运行目录存在未登记的前端代码。",
                )
        data = pack.bundled(name, raw, transient)
        require(str(FRONTEND.parent).encode() not in data, "运行包包含工作树位置。")
        if name.startswith(pack.DESKTOP):
            rel = name.removeprefix(pack.DESKTOP)
            if rt.MEDIA_SVG.fullmatch(rel):
                icons.add(name)
            if rel.startswith(".next/static/") and rel.endswith(".css"):
                referenced.update(
                    pack.DESKTOP + ".next/static/media/" + svg.decode("ascii")
                    for svg in rt.LINKED_SVG.findall(data)
                )
            for field in rt.TEMPLATES.get(rel, ()):
                require(data.count(rt.placeholder(field)) == 1, "构建模板替换不完整。")
        if name.endswith(".py"):
            ast.parse(data)
        files[name] = digest(data)
        write(local / name, data)
    require(referenced and referenced <= icons, "样式中引用的图标未完整装入。")
    require({pack.DESKTOP + item for item in indexed} <= files.keys(), "运行清单漏项。")
    require(
        any(name.startswith("backend/alembic/versions/") for name in files),
        "缺少迁移版本。",
    )
    require(
        rt._read(build / rt.SNAPSHOT) == snapshot and rt.complete(FRONTEND),
        "复制期间构建发生变化。",
    )
    pin(local, files)
    return files, sorted(icons), sorted(referenced)


def check_imports(project, local):
    # The outer launcher loads local_runtime before prepending the pinned backend
    # and scripts directories. Check the names it imports without executing them.
    launch = ast.parse(rt._read(project / "scripts/launch.py"))
    require(
        any(
            isinstance(n, ast.Call) and ast.unparse(n.func) == "desktop_root"
            for n in ast.walk(launch)
        ),
        "外层启动程序没有选择本机版。",
    )
    require(
        any(
            isinstance(n, ast.Assign)
            and any(ast.unparse(target) == "sys.path[:0]" for target in n.targets)
            and [ast.unparse(item) for item in getattr(n.value, "elts", ())]
            == ["str(EDITION / 'backend')", "str(EDITION / 'scripts')"]
            for n in ast.walk(launch)
        ),
        "内层模块搜索顺序已变化。",
    )
    for node in ast.walk(launch):
        if not isinstance(node, ast.ImportFrom) or node.module in {
            "pathlib",
            "local_runtime",
        }:
            continue
        mod = node.module
        if mod.startswith("app."):
            path = local / "backend" / (mod.replace(".", "/") + ".py")
        elif mod in pack.SCRIPTS:
            path = local / "scripts" / (mod + ".py")
        else:
            continue
        tree = ast.parse(rt._read(path))
        names = {getattr(n, "name", None) for n in tree.body}
        names.update(
            target.id
            for n in tree.body
            if isinstance(n, ast.Assign)
            for target in n.targets
            if isinstance(target, ast.Name)
        )
        require(
            all(item.name in names for item in node.names),
            "内层程序缺少外层引用的入口。",
        )


def verify(project, expected):
    """Require a closed inventory in addition to the launcher's own structural checks."""
    local = project / ".local-desktop"
    require(rt.desktop_root(project, isolated=False) == local, "没有选中本机版。")
    require(
        rt.desktop_root(project, isolated=True) == project, "隔离模式错误选中了本机版。"
    )
    require(
        rt.contents(local / "frontend") == expected, "候选清单与已核对的构建不一致。"
    )
    for name in OUTER:
        require(
            digest(rt._read(project / name)) == expected[name], "内外启动脚本不一致。"
        )
    check_imports(project, local)
    for script in ("launch", "desk_host", "mac_desktop", "reader_host"):
        tree = ast.parse(rt._read(local / "scripts" / (script + ".py")))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "local_runtime":
                require(
                    all(hasattr(rt, x.name) for x in node.names), "运行辅助函数不兼容。"
                )
    return local


def cold_imports(project, local):
    """Exercise the sealed payload in fresh interpreters, without launching the app."""
    code = """
import importlib, os, sys
from pathlib import Path

base = Path(sys.argv[1])
work = Path.cwd()
assert work == Path(os.environ["SHIZHI_INSTANCE_DIR"])

def offline(event, args):
    if event in ("socket.connect", "socket.bind", "socket.getaddrinfo",
                 "subprocess.Popen", "os.system", "sqlite3.connect"):
        raise RuntimeError("No services, credentials, subprocesses or databases in this probe")

sys.addaudithook(offline)
sys.path.insert(0, str(base / "scripts"))
from local_runtime import desktop_root

inner = desktop_root(base, isolated=False)
assert inner == base / ".local-desktop"
sys.path[:0] = [str(inner / "backend"), str(inner / "scripts")]
import app.core.config
for name in sys.argv[2:]:
    module = importlib.import_module(name)
    assert Path(module.__file__).resolve().is_relative_to(inner)
for name, module in sys.modules.items():
    if name == "app" or name.startswith("app."):
        assert Path(module.__file__).resolve().is_relative_to(inner / "backend/app")
assert not list(work.iterdir())
"""
    require(local == project / ".local-desktop", "未选中待测程序。")
    probes = {
        "desktop": ["desk_host", "mac_desktop", "app.main"],
        "reader": ["reader_host", "app.main"],
        "workspace": ["app.services.workspace_proof"],
    }
    for label, modules in probes.items():
        with tempfile.TemporaryDirectory(prefix="shizhi-import-") as folder:
            work = Path(folder).resolve()
            result = subprocess.run(
                [sys.executable, "-IB", "-c", code, str(project), *modules],
                cwd=work,
                env={
                    "HOME": str(work),
                    "TMPDIR": str(work),
                    "SHIZHI_INSTANCE_DIR": str(work),
                    "PATH": os.environ["PATH"],
                },
                timeout=40,
                capture_output=True,
                check=False,  # Validate the exit status with the result below.
            )
            require(
                result.returncode == 0 and not any(work.iterdir()),
                f"封存程序无法独立导入或产生了写入（{label}）。",
            )
    return list(probes)


def check_templates(local, files):
    # Exercise local_runtime.runtime() without issuing credentials or launching Next.
    dummy = SimpleNamespace(
        token_hex=lambda n: "0" * (2 * n), token_bytes=lambda n: bytes(n)
    )
    with patch.object(rt, "secrets", dummy), rt.runtime(local / "frontend") as target:
        target = target.resolve(strict=True)
        expected = {
            name.removeprefix(pack.DESKTOP)
            for name in files
            if name.startswith(pack.DESKTOP)
        }
        require(
            {p.relative_to(target).as_posix() for p in regular_files(target)}
            == expected,
            "临时前端副本漏项。",
        )
        for rel in expected:
            data = rt._read(target / rel)
            if rel in rt.TEMPLATES:
                for key in rt.TEMPLATES[rel]:
                    require(rt.placeholder(key) not in data, "运行模板仍含未替换项。")
                if rel.endswith(".json"):
                    require(
                        isinstance(json.loads(data), dict), "前端模板恢复后格式不符。"
                    )
            else:
                require(
                    digest(data) == files[pack.DESKTOP + rel], "运行时文件复制不一致。"
                )


def rejected(project):
    try:
        rt.desktop_root(project, isolated=False)
    except rt.LaunchError:
        return
    raise Failure("损坏的本机版未被启动检查拒绝。")


def preflight_faults(project, files, svg):
    # These corruptions can leave every manifest digest and active.sha256 matching.
    # A rejection by verify() alone is insufficient: the production path must stop.
    local = project / ".local-desktop"
    rejected_at_startup = []
    preflight_only = []
    # Pinning an incomplete artifact must not make it startable. Test resources
    # independently of the packer's discovery and the digest of its manifest.
    for name, label in (
        *(("backend/app/" + asset, "missing_" + asset) for asset in pack.RESOURCES),
        (svg, "missing_svg_and_manifest_row"),
        (OUTER[0], "outer_launcher_mismatch"),
        (OUTER[1], "outer_runtime_mismatch"),
    ):
        path = (project if name in OUTER else local) / name
        saved = rt._read(path)
        if name not in OUTER:
            path.unlink()
            pin(local, {key: value for key, value in files.items() if key != name})
        else:
            write(path, saved + b"\n# different outer copy\n")
        try:
            rt.desktop_root(project, isolated=False)
        except rt.LaunchError:
            rejected_at_startup.append(label)
        else:
            try:
                verify(project, files)
            except Failure:
                preflight_only.append(label)
            else:
                raise Failure("额外的候选预检没有拒绝缺件或错版。")
        finally:
            write(path, saved)
            pin(local, files)
    verify(project, files)
    require(not preflight_only, "仅离线核对拒绝了缺件或错版，正式启动预检仍会放行。")
    return rejected_at_startup, preflight_only


def faults(project, files, svg):
    local = project / ".local-desktop"
    migration = next(s for s in files if s.startswith("backend/alembic/versions/"))
    missing = (
        ACTIVE,
        MANIFEST,
        svg,
        migration,
        "backend/app/main.py",
        "scripts/desk_host.py",
        "frontend/.next/reader/assets/reader.js",
    )
    for name in missing:
        path = local / name
        original = rt._read(path)
        path.unlink()
        rejected(project)
        write(path, original)
    write(local / ACTIVE, b"0" * 64)
    rejected(project)
    pin(local, files)
    write(local / MANIFEST, manifest(files) + b" ")
    rejected(project)
    pin(local, files)
    extra = local / "backend/app/extra.py"
    write(extra, b"# not in the manifest")
    rejected(project)
    extra.unlink()
    mismatch = "frontend/.next/BUILD_ID"
    previous = rt._read(local / mismatch)
    write(local / mismatch, b"mismatched-build")
    pin(local, files | {mismatch: digest(b"mismatched-build")})
    rejected(project)
    write(local / mismatch, previous)
    pin(local, files)
    verify(project, files)
    return len(missing) + 4


def check():
    isolated(ROOT)
    isolated(FRONTEND.parent)
    require(pack.ROOT == ROOT, "打包脚本必须来自同一工作树。")
    require(
        rt.LAUNCHERS == OUTER and rt.STANDALONE == pack.DESKTOP,
        "启动与打包路径约定不一致。",
    )
    with tempfile.TemporaryDirectory(prefix="shizhi-offline-pin-") as scratch:
        work = Path(scratch).resolve()
        project = work / "project"
        local = project / ".local-desktop"
        local.mkdir(parents=True, mode=0o700)
        files, icons, linked = stage(local)
        for name in OUTER:
            write(project / name, rt._read(ROOT / name))
        verify(project, files)
        check_templates(local, files)
        starts = cold_imports(project, local)
        backup = work / "backup"
        shutil.copytree(local, backup, symlinks=True)
        count = faults(project, files, linked[0])
        blocked, extra = preflight_faults(project, files, linked[0])
        # Finally restore from an independent copy after corrupting a host script.
        write(local / "scripts/mac_desktop.py", b"# damaged copy")
        rejected(project)
        local.rename(work / "rejected")
        restored = work / "restoring"
        shutil.copytree(backup, restored, symlinks=True)
        restored.rename(local)
        verify(project, files)
        require(
            rt._read(local / MANIFEST) == manifest(files), "恢复后的清单字节不一致。"
        )
        require(
            rt._read(local / ACTIVE) == rt._read(backup / ACTIVE),
            "恢复后的校验值不一致。",
        )
        check_templates(local, files)
        require(
            cold_imports(project, local) == starts, "恢复后的启动模块与备份前不一致。"
        )
        return {
            "cold_imports_before_and_after": starts,
            "files": len(files),
            "app_python": sum(
                n.startswith("backend/app/") and n.endswith(".py") for n in files
            ),
            "alembic_python": sum(n.startswith("backend/alembic/") for n in files),
            "resources": len(pack.RESOURCES),
            "scripts": len(pack.SCRIPTS),
            "standalone": sum(n.startswith(pack.DESKTOP) for n in files),
            "reader": len(rt.READER),
            "media_svg": len(icons),
            "css_svg": len(linked),
            "rejected_by_desktop_root": count + len(blocked) + 1,
            "rechecked_by_desktop_root": blocked,
            "rejected_by_preflight_only": extra,
            "restored": True,
            "scope": "temporary runtime only, no app launch or deployment",
        }


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("本检查不接受外部路径或参数。")
    try:
        print(json.dumps(check(), ensure_ascii=False))
    except Failure as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, SyntaxError):
        raise SystemExit("离线检查失败。请核对隔离构建和运行文件清单。") from None
