"""One native selection, one bounded metadata check. No path comes from the browser."""

import os
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from app.core.config import BACKEND
from app.core.errors import AppError
from app.models.library import now_ms
from app.services.research import normalized
from app.tools.documents import ReadIssue, pinned_directory, private_text
from app.tools.project_inventory import CONTAINER, EXCLUDED, source_name

# Never look through a workspace for the project. A root source file suffices;
# below the root, enter only conventional source trees of this project.
TREES = frozenset(
    "src source sources app apps client server frontend backend web mobile desktop lib libs "
    "cmd internal pkg packages components modules scripts api core main android ios code "
    "源码 源代码 代码 前端 后端".split()
)
BROAD = frozenset(
    "project projects workspace workspaces repositories repos downloads documents desktop "
    "applications library trash 项目 项目集 工作区 桌面 文稿 下载".split()
)
MAX_DEPTH = 8
MAX_ENTRIES = 4096
MAX_SECONDS = 2


@dataclass(frozen=True)
class Observation:
    observed_at: int


def select_folder() -> str:
    # No server or user text is interpolated into a shell command or AppleScript.
    prompt = (
        'POSIX path of (choose folder with prompt "请选择当前项目自己的根文件夹。'
        '拾知只核对源文件的名称、类型和大小，不会读取代码或保存路径。")'
    )
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", prompt],
            cwd="/",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=True,
        )
        return result.stdout.decode("utf-8").removesuffix("\n")
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise AppError("project_not_selected", "未选定项目文件夹，可重新选择。", 422) from None


def _permitted(value, data):
    if (
        not value.startswith("/")
        or value.startswith("//")
        or private_text(value)
        or any(c in value for c in "\n\r\t:\\")
    ):
        return False
    path = Path(value)
    parts = [normalized(p) for p in path.parts[1:]]
    if (
        len(parts) < 3
        or len(parts) > 64
        or parts[-1] in BROAD
        or CONTAINER.search(parts[-1])
        or any(not p or p.startswith((".", "~")) or p in EXCLUDED or p.endswith(".app") for p in parts)
    ):
        return False
    folded = Path("/", *parts)
    home = Path.home()
    restricted = (
        "/Applications",
        "/System",
        "/Volumes",
        "/Network",
        "/Library",
        "/etc",
        "/bin",
        "/dev",
        "/opt",
        "/sbin",
        "/usr",
        "/private/etc",
        "/var",
        home / "Library",
        BACKEND.parent,
        data,
    )
    return folded != Path(normalized(str(home))) and not any(
        folded.is_relative_to(Path(normalized(str(root)))) for root in restricted
    )


def _source_present(root):
    deadline = time.monotonic() + MAX_SECONDS
    left = MAX_ENTRIES
    device = os.fstat(root).st_dev
    owner = os.geteuid()
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

    def visit(fd, depth):
        nonlocal left
        children = []
        with os.scandir(fd) as entries:
            for entry in entries:
                left -= 1
                if left < 0 or time.monotonic() > deadline:
                    raise ReadIssue("scan_limit")
                name = normalized(entry.name)
                if not name or name.startswith((".", "~", "$")) or name in EXCLUDED:
                    continue
                # lstat only. Neither a link nor a second hard link can prove ownership.
                info = entry.stat(follow_symlinks=False)
                if info.st_dev != device or info.st_uid != owner:
                    continue
                if stat.S_ISREG(info.st_mode):
                    if info.st_size > 0 and info.st_nlink == 1 and source_name(name):
                        return True
                elif (
                    stat.S_ISDIR(info.st_mode)
                    and depth < MAX_DEPTH
                    and (depth or name in TREES)
                    and not name.endswith(".app")
                ):
                    children.append((entry.name, info.st_ino))
        for name, inode in children:
            if time.monotonic() > deadline:
                raise ReadIssue("scan_limit")
            child = os.open(name, flags, dir_fd=fd)
            try:
                actual = os.fstat(child)
                if (actual.st_dev, actual.st_ino, actual.st_uid) != (device, inode, owner):
                    raise ReadIssue("changed")
                if visit(child, depth + 1):
                    return True
            finally:
                os.close(child)
        return False

    return os.fstat(root).st_uid == owner and visit(root, 0)


def inspect_selected(value: str, data: Path) -> Observation:
    if not _permitted(value, data):
        raise AppError("invalid_path", "请选择独立的本机项目文件夹。", 422)
    try:
        # Resolve from / using O_NOFOLLOW on every component, including parents.
        root = pinned_directory(Path(value))
        try:
            if _source_present(root):
                return Observation(now_ms())
        finally:
            os.close(root)
    except (OSError, ReadIssue, ValueError) as exc:
        if isinstance(exc, ReadIssue) and exc.code == "scan_limit":
            raise AppError(
                "project_scan_limit", "核验已达上限，请选择更具体的项目文件夹。", 422
            ) from None
        raise AppError("invalid_path", "请检查文件夹、链接和读取权限。", 422) from None
    raise AppError("project_no_source", "未找到项目自己的非空源文件，请重新选择。", 422)
