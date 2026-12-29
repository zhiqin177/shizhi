"""Minimal checks shared by the source-tree launcher and the exported Mac build."""

import base64
import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

READER = ("index.html", "assets/reader.js", "assets/reader.css")
BUNDLE = "local-release.json"
STANDALONE = "frontend/.next/standalone/"
LAUNCHERS = ("scripts/launch.py", "scripts/local_runtime.py")
SNAPSHOT = "shizhi-runtime.json"
# Require assets for the modules actually shipped. A prior release or
# frontend-only extraction does not acquire new backend features by accident.
APP_ASSETS = {
    "tools/qwen_voice.py": ("tools/qwen_voice.mjs",),
    "tools/accounts.py": ("tools/harness.mjs", "tools/harness.yml"),
    "services/skill_authoring.py": ("services/prompts/skill_author.v1.txt",),
    "services/project_purpose.py": ("services/prompts/project_purpose.v1.txt",),
    "tools/providers.py": ("services/prompts/summary.v1.txt",),
    "services/methods.py": ("resources/methods.json",),
    "services/permissions.py": (
        "resources/examples.json",
        "resources/library_check.json",
        "resources/insights_check.json",
    ),
    "services/organizer.py": ("services/prompts/organizer.v1.txt",),
    "services/workspace_proof.py": ("services/prompts/workspace.v1.txt",),
    "tools/companion_flash.py": (
        "tools/companion_flash.yml",
        "tools/companion_flash.mjs",
    ),
    "tools/figure_text.py": ("tools/figure_text.m",),
    "tools/voice.py": ("tools/voice.swift",),
    "tools/sentence_vectors.py": ("tools/sentence_vectors.m",),
}
# Match only direct children of Next's generated media directory, as in prepare-local.mjs.
MEDIA_SVG = re.compile(r"\.next/static/media/[A-Za-z0-9_~-][A-Za-z0-9_.~-]*\.svg")
LINKED_SVG = re.compile(rb"/media/([A-Za-z0-9_~-][A-Za-z0-9_.~-]*\.svg)\b")
RUNTIME_TYPES = {
    ".js",
    ".cjs",
    ".mjs",
    ".json",
    ".jsonc",
    ".css",
    ".html",
    ".rsc",
    ".meta",
    ".node",
    ".dylib",
    ".wasm",
}
# These Next server manifests contain build-specific random values. Use templates only
# in the portable copy. The application does not use Server Actions or Draft Mode.
TEMPLATES = {
    ".next/prerender-manifest.json": (
        "previewModeId",
        "previewModeSigningKey",
        "previewModeEncryptionKey",
    ),
    ".next/server/preview-props.json": (
        "previewModeId",
        "previewModeSigningKey",
        "previewModeEncryptionKey",
    ),
    ".next/server/server-reference-manifest.json": ("encryptionKey",),
    ".next/server/server-reference-manifest.js": ("encryptionKey",),
}


class LaunchError(RuntimeError):
    """Show only a safe explanation, never a credential, path, or subprocess output."""


def _read(path):
    # O_NOFOLLOW_ANY on macOS also protects intermediate directories during a rebuild.
    if not hasattr(os, "O_NOFOLLOW_ANY") and path.resolve(strict=True) != path:
        raise ValueError
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError
        return stream.read()


def _linked_icons(name, data):
    """Map generated CSS URLs to files relative to the standalone directory."""
    if not (name.startswith(".next/static/") and name.endswith(".css")):
        return set()
    return {
        ".next/static/media/" + svg.decode("ascii") for svg in LINKED_SVG.findall(data)
    }


def _snapshot(frontend, target=None):
    """Verify and optionally freeze a complete source build before starting Next."""
    build = frontend.resolve(strict=True) / ".next"
    desktop = build / "standalone"
    ready = _read(build / "shizhi-ready").strip()
    raw = _read(build / SNAPSHOT)
    index = json.loads(raw)
    files = index["files"]
    required = {
        "server.js",
        "package.json",
        "node_modules/next/package.json",
        "public/icon.svg",
        "public/phosphor-license.txt",
        ".next/BUILD_ID",
        *TEMPLATES,
    }
    if (
        not ready
        or index["format"] != 1
        or index["build"] != ready.decode()
        or _read(build / "BUILD_ID").strip() != ready
        or not isinstance(files, dict)
        or not required.issubset(files)
        or not all(
            any(f.startswith(".next/static/") and f.endswith(ext) for f in files)
            for ext in (".js", ".css")
        )
    ):
        raise ValueError
    linked = set()
    for name, digest in files.items():
        rel = Path(name)
        svg = MEDIA_SVG.fullmatch(name)
        if (
            rel.is_absolute()
            or name != rel.as_posix()
            or "\\" in name
            or any(p.startswith(".") for p in rel.parts[1:])
            or (
                name not in required
                and not svg
                and (
                    not name.startswith(("node_modules/", ".next/"))
                    or rel.suffix not in RUNTIME_TYPES
                )
            )
        ):
            raise ValueError
        data = _read(desktop / rel)
        if hashlib.sha256(data).hexdigest() != digest or (
            (svg or name in required) and not data
        ):
            raise ValueError
        linked.update(_linked_icons(name, data))
        if name == ".next/BUILD_ID" and data.strip() != ready:
            raise ValueError
        if target is not None:
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
    if not linked.issubset(files):
        # An old pre-SVG index can otherwise appear complete but serve broken controls.
        raise ValueError
    if _read(build / "shizhi-ready").strip() != ready or _read(build / SNAPSHOT) != raw:
        raise ValueError


def complete(frontend):
    build = frontend / ".next"
    desktop = build / "standalone"
    if not (frontend / BUNDLE).is_file():
        try:
            _snapshot(frontend)
            return all(
                _read(frontend.resolve() / ".next/reader" / name) for name in READER
            )
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            return False
    required = [
        desktop / "server.js",
        desktop / "node_modules/next/package.json",
        desktop / "public/icon.svg",
        desktop / "public/phosphor-license.txt",
        *(desktop / item for item in TEMPLATES),
        *(build / "reader" / name for name in READER),
    ]
    try:
        build_id = (build / "BUILD_ID").read_text().strip()
        return (
            bool(build_id)
            and (build / "shizhi-ready").read_text().strip() == build_id
            and (desktop / ".next/BUILD_ID").read_text().strip() == build_id
            and all(f.is_file() and f.stat().st_size for f in required)
            and any((desktop / ".next/static").rglob("*.css"))
            and any((desktop / ".next/static").rglob("*.js"))
        )
    except (OSError, UnicodeError):
        return False


def contents(frontend):
    """The package checksum catches partial extractions. It is not a publisher signature."""
    root = frontend.parent
    try:
        index = json.loads((frontend / BUNDLE).read_text())
        if (
            index["format"] != 1
            or not isinstance(index["files"], dict)
            or not index["files"]
        ):
            raise ValueError
        # A re-created checksum list can itself omit a required prompt or tool.
        required = {
            "backend/app/" + name
            for module, files in APP_ASSETS.items()
            if "backend/app/" + module in index["files"]
            for name in files
        }
        if not required.issubset(index["files"]):
            raise ValueError
        linked = set()
        for name, digest in index["files"].items():
            path = root / name
            if (
                Path(name).is_absolute()
                or ".." in Path(name).parts
                or path.resolve() != path
                or not path.is_file()
            ):
                raise ValueError
            data = _read(path)
            if hashlib.sha256(data).hexdigest() != digest or (
                name in required and not data.strip()
            ):
                raise ValueError
            if name.startswith(STANDALONE):
                rel = name.removeprefix(STANDALONE)
                if MEDIA_SVG.fullmatch(rel) and not data:
                    raise ValueError
                linked.update(STANDALONE + item for item in _linked_icons(rel, data))
        # Rebuilding the manifest without an icon must not hide a broken CSS reference.
        if not linked.issubset(index["files"]):
            raise ValueError
        return index["files"]
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        raise LaunchError(
            "本机包不完整或文件已变化。请重新解压到新文件夹，保留原资料。"
        ) from None


def placeholder(name):
    return ("__SHIZHI_RUNTIME_" + name + "__").encode("ascii")


def desktop_root(project, *, isolated):
    """Keep an explicitly installed local release separate from ongoing development."""
    local = project / ".local-desktop"
    if isolated or not os.path.lexists(local):
        return project
    # Never fall back to a newer backend (and its migrations) if a pinned build is damaged.
    try:
        manifest = local / "frontend" / BUNDLE
        digest = _read(local / "active.sha256").decode("ascii").strip()
        if (
            local.resolve(strict=True) != local
            or local.stat().st_uid != os.getuid()
            or local.stat().st_mode & 0o022
            or hashlib.sha256(_read(manifest)).hexdigest() != digest
        ):
            raise ValueError
        files = contents(local / "frontend")
        required = {
            "backend/app/__init__.py",
            "backend/app/main.py",
            "backend/app/core/config.py",
            "backend/app/tools/installed.py",
            "backend/alembic/env.py",
            "scripts/desk_host.py",
            "scripts/mac_desktop.py",
            "scripts/reader_host.py",
            "frontend/.next/standalone/server.js",
        }
        if not required.issubset(files) or not complete(local / "frontend"):
            raise ValueError
        # Both modules execute from the outer project before the pinned import path
        # takes effect. A bare backend snapshot can lack an outer host entirely,
        # but an installed host or an exported release must have both matching files.
        if os.path.lexists(project / "scripts") or any(
            name in files for name in (*LAUNCHERS, "backend/pyproject.toml")
        ):
            for name in LAUNCHERS:
                data = _read(project / name)
                if not data or hashlib.sha256(data).hexdigest() != files[name]:
                    raise ValueError
        # Additional source or migration files could alter which code Python loads.
        for path in local.rglob("*"):
            name = path.relative_to(local).as_posix()
            if path.is_symlink() or (
                not path.is_dir()
                and name not in files
                and name not in {"active.sha256", "frontend/" + BUNDLE, ".DS_Store"}
            ):
                raise ValueError
        return local
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, LaunchError):
        raise LaunchError(
            "本机版文件不完整，未打开资料库。请恢复原本机版后再试。"
        ) from None


@contextmanager
def runtime(frontend):
    source = frontend / ".next/standalone"
    if not (frontend / BUNDLE).is_file():
        # Running Next in .next/standalone itself lets a later 'next build'
        # replace its files while the process is still serving old manifests.
        with tempfile.TemporaryDirectory(prefix="shizhi-desktop-") as folder:
            target = Path(folder)
            try:
                _snapshot(frontend, target)
            except (OSError, ValueError, TypeError, KeyError, RuntimeError):
                raise LaunchError(
                    "本机页面构建不完整或正在更新。请等构建结束后重新打开拾知。"
                ) from None
            yield target
        return
    files = contents(frontend)
    values = {
        "previewModeId": secrets.token_hex(16).encode(),
        "previewModeSigningKey": secrets.token_hex(32).encode(),
        "previewModeEncryptionKey": secrets.token_hex(32).encode(),
        "encryptionKey": base64.b64encode(secrets.token_bytes(32)),
    }
    # A private temporary tree also isolates Next caches between two simultaneous demos.
    # Do not copy anything the user may have placed next to the packaged files.
    with tempfile.TemporaryDirectory(prefix="shizhi-desktop-") as folder:
        target = Path(folder)
        for name in files:
            if not name.startswith(STANDALONE):
                continue
            item = name.removeprefix(STANDALONE)
            path = target / item
            path.parent.mkdir(parents=True, exist_ok=True)
            data = (source / item).read_bytes()
            for key in TEMPLATES.get(item, ()):
                token = placeholder(key)
                if data.count(token) != 1:
                    raise LaunchError("本机包版本不一致，请重新解压。")
                data = data.replace(token, values[key])
            path.write_bytes(data)
        yield target
