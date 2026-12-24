"""Minimal checks shared by the source-tree launcher and the exported Mac build."""

import base64
import hashlib
import json
import secrets
import tempfile
from contextlib import contextmanager
from pathlib import Path

READER = ("index.html", "assets/reader.js", "assets/reader.css")
BUNDLE = "local-release.json"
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


def complete(frontend):
    build = frontend / ".next"
    desktop = build / "standalone"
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
        if index["format"] != 1 or not isinstance(index["files"], dict) or not index["files"]:
            raise ValueError
        for name, digest in index["files"].items():
            path = root / name
            if (
                Path(name).is_absolute()
                or ".." in Path(name).parts
                or path.resolve() != path
                or not path.is_file()
                or hashlib.sha256(path.read_bytes()).hexdigest() != digest
            ):
                raise ValueError
        return index["files"]
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        raise LaunchError("本机包不完整或文件已变化。请重新解压到新文件夹，保留原资料。") from None


def placeholder(name):
    return ("__SHIZHI_RUNTIME_" + name + "__").encode("ascii")


@contextmanager
def runtime(frontend):
    source = frontend / ".next/standalone"
    if not (frontend / BUNDLE).is_file():
        yield source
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
        prefix = "frontend/.next/standalone/"
        for name in files:
            if not name.startswith(prefix):
                continue
            item = name.removeprefix(prefix)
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
