"""Export the local Mac app from a production build. Never walk the owner's data directory."""

import hashlib
import json
import os
import platform
import re
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

import build_macos
from desk_host import FRONTEND, ensure_build
from local_runtime import (
    APP_ASSETS,
    BUNDLE,
    READER,
    TEMPLATES,
    LaunchError,
    placeholder,
)

ROOT = FRONTEND.parent
LABEL = "拾知-本机版"
ARCHIVE = FRONTEND / "dist" / "拾知-Mac-arm64-RC12.zip"
DESKTOP = "frontend/.next/standalone/"
SCRIPTS = (
    "desk_host",
    "mac_desktop",
    "launch",
    "reader_host",
    "local_runtime",
    "demo_journal",
    "demo_today",
    "demo_briefs",
    "demo_insights",
    "daily_clips",
    "example_data",
)
RESOURCES = tuple(item for files in APP_ASSETS.values() for item in files)
PRIVATE = re.compile(
    rb"sk-[A-Za-z0-9]{20,}|AK(?:LT|ID)[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{16}"
    rb"|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    rb"""|(?:api[_-]?key|password|secret|token)\s*[=:]\s*["']?[A-Za-z0-9_-]{20,}""",
)
EXCLUDE = {
    ".git",
    "data",
    "tests",
    "evidence",
    "__pycache__",
    ".venv",
    ".npmrc",
    ".DS_Store",
}


def safe_name(name):
    path = Path(name)
    if (
        path.is_absolute()
        or not name
        or "\\" in name
        or ":" in name
        or ".." in path.parts
        or name != path.as_posix()
        or any(
            part in EXCLUDE or part.lower().startswith(".env") for part in path.parts
        )
        or path.suffix.lower()
        in {".sqlite", ".sqlite3", ".db", ".key", ".pem", ".p12", ".pyc", ".log"}
    ):
        raise LaunchError("检测到运行包以外的文件，未打包。")


def select_files():
    build_macos.validate(ROOT / build_macos.NAME)
    for part in sorted(build_macos.FILES):
        name = build_macos.NAME + "/" + part
        yield name, ROOT / name
    for name in (
        "启动拾知.command",
        "体验双端.command",
        "体验今日.command",
        "backend/pyproject.toml",
        "backend/uv.lock",
        "frontend/.next/BUILD_ID",
        "frontend/.next/shizhi-ready",
    ):
        yield name, ROOT / name
    yield "先读我.md", ROOT / "docs/local-package.md"
    for folder in ("app", "alembic"):
        for file in sorted((ROOT / "backend" / folder).rglob("*.py")):
            yield file.relative_to(ROOT).as_posix(), file
    for item in RESOURCES:
        yield "backend/app/" + item, ROOT / "backend/app" / item
    for script in SCRIPTS:
        name = "scripts/" + script + ".py"
        yield name, ROOT / name
    for name in READER:
        path = "frontend/.next/reader/" + name
        yield path, ROOT / path
    for file in sorted((ROOT / DESKTOP).rglob("*")):
        if file.is_symlink():
            raise LaunchError("构建中出现链接，请检查依赖和静态页面。")
        if not file.is_file() or file.suffix == ".map":
            continue
        relative = file.relative_to(ROOT / DESKTOP).as_posix()
        if relative not in (
            "server.js",
            "package.json",
            "public/icon.svg",
            "public/phosphor-license.txt",
        ) and not relative.startswith(("node_modules/", ".next/")):
            raise LaunchError("构建中出现非预期文件，未打包。")
        yield DESKTOP + relative, file
    for package in (
        "react",
        "react-dom",
        "next",
        "zod",
        "@phosphor-icons/react",
        "styled-jsx",
        "sharp",
        "semver",
        "detect-libc",
        "@swc/helpers",
        "@next/env",
        "client-only",
    ):
        folder = FRONTEND / "node_modules" / package
        for file in sorted(folder.iterdir()):
            if file.is_file() and file.stem.lower() in {
                "license",
                "licence",
                "notice",
                "copying",
            }:
                yield "licenses/" + package.replace("/", "-") + "-" + file.name, file


def ephemeral_values(desktop):
    server = desktop / ".next/server"
    props = json.loads((server / "preview-props.json").read_bytes())
    refs = json.loads((server / "server-reference-manifest.json").read_bytes())
    if refs.get("node") or refs.get("edge"):
        raise LaunchError("本机包不支持当前服务端操作配置，未打包。")
    values = {**props, "encryptionKey": refs["encryptionKey"]}
    names = set().union(*TEMPLATES.values())
    if values.keys() != names or any(
        not isinstance(v, str) or len(v) < 32 for v in values.values()
    ):
        raise LaunchError("请核对本机包与 Next.js 构建版本。")
    return {k: v.encode() for k, v in values.items()}


def bundled(name, data, transient):
    safe_name(name)
    if name.removeprefix("backend/app/") in RESOURCES and not data.strip():
        raise LaunchError("运行资源为空，未打包。")
    for key in TEMPLATES.get(name.removeprefix(DESKTOP), ()):
        if data.count(transient[key]) != 1:
            raise LaunchError("服务端构建模板与预期不同，未打包。")
        data = data.replace(transient[key], placeholder(key))
    if (
        PRIVATE.search(data)
        or str(Path.home()).encode() + b"/" in data
        or str(ROOT).encode() in data
        or any(v in data for v in transient.values())
    ):
        raise LaunchError("检测到疑似本机凭据、路径或未移除的运行值，未打包。")
    return data


def write_file(zf, name, data):
    member = zipfile.ZipInfo(LABEL + "/" + name)
    member.create_system = 3
    mode = (
        0o755
        if name.endswith(".command") or name == build_macos.NAME + "/" + build_macos.EXE
        else 0o644
    )
    member.external_attr = (stat.S_IFREG | mode) << 16
    zf.writestr(member, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)


def build():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise LaunchError("此构建适用于 Apple 芯片 Mac，未打包。")
    if (
        ARCHIVE.parent.is_symlink()
        or ARCHIVE.is_symlink()
        or (FRONTEND / BUNDLE).exists()
    ):
        raise LaunchError("请从原工程的本机目录构建。")
    ensure_build()
    transient = ephemeral_values(ROOT / DESKTOP)
    ARCHIVE.parent.mkdir(exist_ok=True)
    files = {}
    with tempfile.TemporaryDirectory(dir=ARCHIVE.parent) as folder:
        target = Path(folder) / ARCHIVE.name
        with zipfile.ZipFile(target, mode="x") as zf:
            for name, path in select_files():
                safe_name(name)
                if name in files or path.resolve() != path or not path.is_file():
                    raise LaunchError("打包文件重复、异常或缺失，请检查本机构建。")
                data = bundled(name, path.read_bytes(), transient)
                files[name] = hashlib.sha256(data).hexdigest()
                write_file(zf, name, data)
            manifest = json.dumps(
                {"format": 1, "files": files}, sort_keys=True, ensure_ascii=False
            )
            write_file(zf, "frontend/" + BUNDLE, manifest.encode())
        with zipfile.ZipFile(target) as zf:
            if zf.testzip() or len(zf.infolist()) != len(files) + 1:
                raise LaunchError("压缩文件复核未通过，保留已有版本。")
        os.replace(target, ARCHIVE)
    return len(files) + 1


if __name__ == "__main__":
    try:
        count = build()
    except LaunchError as error:
        raise SystemExit(str(error)) from None
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        raise SystemExit("未生成新包。请核对 Node.js、依赖及本机目录。") from None
    print(f"已生成 {ARCHIVE.name}，{count} 个文件，{ARCHIVE.stat().st_size:,} 字节。")
