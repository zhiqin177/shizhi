"""Offline packaging policy tests. No binaries are distributed. Never walk the owner's data directory."""

import re
from pathlib import Path

from desk_host import FRONTEND
from local_runtime import READER as READER
from local_runtime import TEMPLATES, LaunchError, placeholder

ROOT = FRONTEND.parent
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
RESOURCES = (
    "tools/harness.mjs",
    "tools/harness.yml",
    "services/prompts/summary.v1.txt",
    "resources/methods.json",
    "resources/examples.json",
    "resources/library_check.json",
    "resources/insights_check.json",
)
PRIVATE = re.compile(
    rb"sk-[A-Za-z0-9]{20,}|AK(?:LT|ID)[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{16}"
    rb"|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"
    rb"""|(?:api[_-]?key|password|secret|token)\s*[=:]\s*["']?[A-Za-z0-9_-]{20,}""",
)
EXCLUDE = {".git", "data", "tests", "evidence", "__pycache__", ".venv", ".npmrc", ".DS_Store"}


def safe_name(name):
    path = Path(name)
    if (
        path.is_absolute()
        or not name
        or "\\" in name
        or ":" in name
        or ".." in path.parts
        or name != path.as_posix()
        or any(part in EXCLUDE or part.lower().startswith(".env") for part in path.parts)
        or path.suffix.lower() in {".sqlite", ".sqlite3", ".db", ".key", ".pem", ".p12", ".pyc", ".log"}
    ):
        raise LaunchError("检测到运行包以外的文件，未打包。")


def bundled(name, data, transient):
    safe_name(name)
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
