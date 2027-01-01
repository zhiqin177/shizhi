"""Owner-selected project locations. Walk only bounded, pinned directory descriptors."""

import os
import re
import stat
import subprocess
import time
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from app.core.config import BACKEND
from app.core.errors import AppError
from app.models.library import now_ms
from app.services.research import digest, normalized
from app.tools.documents import ReadIssue, pinned_directory, private_text
from app.tools.project_inventory import CONTAINER, EXCLUDED, display_name, excluded_folder, source_name

# Only descend into a product's own code trees. Project discovery itself has
# just three shapes: the selected root, its direct children, or projects/<child>.
TREES = frozenset(
    "src source sources app apps client server frontend backend web mobile desktop lib libs "
    "cmd internal pkg packages components modules scripts api core main android ios code "
    "engine engines logic runtime domain services service handlers workers plugins "
    "platform shared common kernel models ui views routes pages screens features include "
    "impl implementation codebase native classes functions processor processors algorithms "
    "packages-src library-src appsrc application applications extensions framework render "
    "源码 源代码 代码 前端 后端 主程序 主体 程序 服务端 客户端 引擎 业务 业务逻辑 核心 核心代码".split()
)
WORKSPACES = frozenset(
    "project projects workspace workspaces repositories repos 项目 项目集 工作区".split()
)
BROAD = frozenset("downloads documents desktop applications library trash 桌面 文稿 下载".split())
NON_PRODUCTS = TREES | frozenset(
    "assets public resources static media docs doc tools tooling tests test spec specs e2e "
    "data database migrations output deploy vendor config configs infrastructure infra "
    "submodules submodule modules packages shared monorepo ci bin util utils support "
    "文档 工具 脚本 资源 测试 数据 资料".split()
)
MAX_DEPTH = 8
MAX_ENTRIES = 4096
MAX_SECONDS = 2
MAX_SCAN_ENTRIES = 32_768
MAX_SCAN_SECONDS = 6
MAX_PROJECTS = 128
DIRECTORY = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


@dataclass(frozen=True)
class Observation:
    observed_at: int
    identity: str
    strength: Literal["strong", "weak"]
    source_count: int
    signals: tuple[str, ...]
    latest_at: int | None
    shape: str | None = None


@dataclass(frozen=True, repr=False)
class Container:
    """A selected position with possible child projects. No child inspection yet."""

    identity: str


@dataclass(frozen=True)
class Found:
    name: str
    location: str = field(repr=False)
    observation: Observation


@dataclass(frozen=True)
class Scan:
    identity: str
    entries: tuple[Found, ...]


def _pick(script: str) -> str:
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            cwd="/",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=120,
            check=True,
        )
        selected = result.stdout.decode("utf-8").removesuffix("\n")
        if selected:
            return selected
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    raise AppError("project_not_selected", "未选定项目文件夹，可重新选择。", 422)


def select_folder() -> str:
    return _pick(
        'POSIX path of (choose folder with prompt "请选择当前项目自己的根文件夹。'
        '拾知只核对源文件的名称、类型和大小，不会读取代码或保存路径。")'
    )


def select_root() -> str:
    # Keep the chosen path entirely inside the native picker until confirmed.
    # It is data, never interpolated into a script or accepted from HTTP.
    return _pick(
        'set selectedRoot to choose folder with prompt "请选择工作区、项目父目录或独立项目。"\n'
        "set chosenPath to POSIX path of selectedRoot\n"
        'display dialog ("允许拾知检查这个文件夹吗？" & return & chosenPath & return & '
        '"只核对项目、源文件数量和修改时间，不读取代码或文档正文。'
        '位置保存在本机，定时检查需单独开启。") '
        'buttons {"取消", "允许检查"} default button "取消" cancel button "取消"\n'
        "return chosenPath"
    )


def _invalid():
    return AppError("invalid_path", "请选择本机独立项目文件夹或项目父目录，避开链接和宽泛位置。", 422)


def _changed():
    return AppError("project_root_changed", "项目位置已变化，请重新选择并授权。", 409)


def _limit():
    return AppError("project_scan_limit", "核验已达上限，请选择更具体的项目文件夹。", 422)


def _missing():
    return AppError("project_no_source", "未找到项目自己的非空源文件，请重新选择。", 422)


def _identity(info):
    # Directory mtime/ctime change on rename and normal work. APFS birth time
    # survives renames and distinguishes a subsequently reused inode.
    birth = getattr(info, "st_birthtime_ns", None)
    if birth is None:
        birth = getattr(info, "st_birthtime", None)
    return digest("project-directory-v1", info.st_dev, info.st_ino, birth)


def _workspace(name):
    name = normalized(name)
    return name in WORKSPACES or bool(CONTAINER.search(name))


def _candidate(name, *, allow_workspace=False):
    return (
        display_name(name)
        and not excluded_folder(name)
        and (allow_workspace or not _workspace(name))
        and normalized(name) not in NON_PRODUCTS
        and normalized(name) not in BROAD
    )


def valid_project_name(name: str) -> bool:
    return bool(_candidate(name))


def project_hint_path(value: str, data: Path) -> Path | None:
    """Lexical filter only. Neither resolve nor inspect an application's declared path."""
    path, _ = _scope(value, data, workspace=False)
    if path == Path.home() or not valid_project_name(path.name):
        return None
    return path


def _is_tree(name, product):
    # Also recognize product-specific package names and conventional compound
    # directory names. Arbitrary siblings must not supply another project's code.
    label = normalized(name)
    return (
        label in TREES
        or re.search(r"(?:^|[-_. ])(?:src|code|engine|core|runtime|logic|impl)$", label)
        or re.fullmatch(r"(?:src|source|code|engine|runtime|core)[-_. ][\w.-]+", label)
        or label.endswith(("源码", "代码", "引擎"))
        or re.sub(r"[-_. ]", "", label) == re.sub(r"[-_. ]", "", normalized(product))
    )


def _fold(path):
    return Path(normalized(str(path)))


def _scope(value, data, *, workspace):
    if (
        not isinstance(data, Path)
        or not data.is_absolute()
        or not isinstance(value, str)
        or not value.startswith("/")
        or "//" in value
        or len(value) > 4096
        or private_text(value)
        or any(c in value for c in "\n\r\t:\\")
    ):
        raise _invalid()
    path = Path(value)
    parts = [normalized(p) for p in path.parts[1:]]
    if (
        len(parts) < 3
        or len(parts) > 64
        or parts[-1] in BROAD
        or not display_name(path.name)
        or excluded_folder(path.name)
        or (not workspace and _workspace(path.name))
        or any(
            not p
            or p.startswith((".", "~", "$"))
            or p in EXCLUDED
            or p.endswith(".app")
            or "/" in p
            or "\\" in p
            for p in parts
        )
    ):
        raise _invalid()
    home = Path.home()
    restricted = tuple(
        map(
            _fold,
            (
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
            ),
        )
    )
    folded = _fold(path)
    if (
        folded in {Path("/private/var/folders"), Path("/users/shared")}
        or _fold(home).is_relative_to(folded)
        or (folded.is_relative_to("/users") and not folded.is_relative_to(_fold(home)))
        or any(folded.is_relative_to(p) for p in restricted)
    ):
        raise _invalid()
    # If a chosen workspace contains the application or its data, never
    # descend into that subtree, even through a conventional source directory.
    blocked = frozenset(p for p in restricted if p.is_relative_to(folded))
    return path, blocked


@dataclass
class _Budget:
    active: Callable[[], bool]
    deadline: float
    remaining: int

    def check(self):
        try:
            approved = self.active()
        except AppError:
            raise
        except Exception:
            approved = False
        if approved is not True:
            raise AppError("project_scan_revoked", "项目目录授权已停止，本次检查已取消。", 409)
        if time.monotonic() > self.deadline:
            raise _limit()

    def step(self, floor):
        self.remaining -= 1
        if self.remaining < floor:
            raise _limit()
        if not self.remaining % 64:
            self.check()


@dataclass
class _Listing:
    children: dict[str, os.stat_result] = field(default_factory=dict)
    files: list[tuple[str, int, int]] = field(default_factory=list)
    linked_tree: bool = False
    toolkit: bool = False
    examined: int = 0


def _owned(info, device):
    return info.st_dev == device and info.st_uid == os.geteuid()


def _git_pointer(fd):
    # A file (or an untrusted link) here marks a linked worktree or a
    # submodule. Never open it, enter .git or execute a command.
    try:
        marker = os.stat(".git", dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return not stat.S_ISDIR(marker.st_mode)


def _list(fd, path, blocked, budget, floor=0):
    budget.check()
    info = os.fstat(fd)
    if info.st_uid != os.geteuid():
        raise _invalid()
    if _git_pointer(fd):
        return _Listing(linked_tree=True)
    device = info.st_dev
    listing = _Listing()
    with os.scandir(fd) as entries:
        for item in entries:
            budget.step(floor)
            listing.examined += 1
            name = item.name
            if (
                name.startswith((".", "~", "$"))
                or private_text(name)
                or any(c in name for c in "\n\r\t:\\")
                or not name.isprintable()
                or (blocked and _fold(path / name) in blocked)
            ):
                continue
            info = item.stat(follow_symlinks=False)
            if not _owned(info, device):
                continue
            if stat.S_ISREG(info.st_mode):
                if normalized(name) == "kit.sh" or name.casefold().endswith(".code-workspace"):
                    listing.toolkit = True
                if info.st_size > 0 and info.st_nlink == 1 and source_name(name):
                    listing.files.append((name, info.st_size, info.st_mtime_ns // 1_000_000))
            elif stat.S_ISDIR(info.st_mode) and not excluded_folder(name):
                listing.children[name] = info
    return listing


@contextmanager
def _child(fd, name, prior):
    if not stat.S_ISDIR(prior.st_mode) or not _owned(prior, os.fstat(fd).st_dev):
        raise _invalid()
    child = os.open(name, DIRECTORY, dir_fd=fd)
    try:

        def matches(current):
            return (
                stat.S_ISDIR(current.st_mode)
                and _owned(current, prior.st_dev)
                and _identity(current) == _identity(prior)
            )

        if not matches(os.fstat(child)):
            raise _changed()
        yield child
        if not matches(os.stat(name, dir_fd=fd, follow_symlinks=False)):
            raise _changed()
    finally:
        os.close(child)


def _observe(fd, path, blocked, budget, listing):
    if (
        listing.linked_tree
        or listing.toolkit
        or _workspace(path.name)
        or any(normalized(key) == "projects" for key in listing.children)
    ):
        return None
    # A discovered project must fit the same entry budget when inspected in
    # isolation. The batch keeps one additional ceiling across all projects.
    if listing.examined > MAX_ENTRIES:
        raise _limit()
    floor = max(0, budget.remaining + listing.examined - MAX_ENTRIES)
    sources = []

    def visit(current, parent, rows, depth, prefix):
        if rows.linked_tree or rows.toolkit:
            return
        for name, size, mtime in rows.files:
            sources.append((unicodedata.normalize("NFC", prefix + name), size, mtime))
        for name, info in rows.children.items():
            if _workspace(name) or (not depth and not _is_tree(name, path.name)):
                continue
            if depth >= MAX_DEPTH:
                raise _limit()
            with _child(current, name, info) as child:
                child_rows = _list(child, parent / name, blocked, budget, floor)
                visit(child, parent / name, child_rows, depth + 1, prefix + name + "/")

    visit(fd, path, listing, 0, "")
    if not sources:
        return None
    when = now_ms()
    latest = max((stamp for _, _, stamp in sources if 0 < stamp <= when + 300_000), default=None)
    nested = any("/" in name for name, _, _ in sources)
    count = len(sources)
    shape = None
    if count > 1:
        # This weak similarity hint cannot assert ownership or bind a project.
        shape = digest("project-shape-v1", sorted((name, size) for name, size, _ in sources))
    reason = (
        "源码目录含非空源文件"
        if nested
        else "根目录含多份非空源码"
        if count > 1
        else "仅见单个根目录源文件，需本人核对"
    )
    return Observation(
        observed_at=when,
        identity=_identity(os.fstat(fd)),
        strength="strong" if nested or count > 1 else "weak",
        source_count=count,
        signals=("已核对本机文件夹", reason),
        latest_at=latest,
        shape=shape,
    )


@contextmanager
def _root(value, data, expected, budget, *, workspace):
    try:
        path, blocked = _scope(value, data, workspace=workspace)
        budget.check()
        fd = pinned_directory(path)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.geteuid():
                raise _invalid()
            identity = _identity(info)
            if expected is not None and identity != expected:
                raise _changed()
            yield fd, path, blocked, identity
            budget.check()
            # A concurrent rename/replacement cannot publish stale associations.
            check = pinned_directory(path)
            try:
                current = os.fstat(check)
                if current.st_uid != os.geteuid() or _identity(current) != identity:
                    raise _changed()
            finally:
                os.close(check)
        finally:
            os.close(fd)
    except (OSError, ReadIssue, ValueError, TypeError):
        raise _invalid() from None


def _enabled():
    return True


def scan_root(value: str, data: Path, expected: str | None = None, active=_enabled) -> Scan:
    """Scan the root, its children, and projects/ directly or inside one workspace."""
    budget = _Budget(active, time.monotonic() + MAX_SCAN_SECONDS, MAX_SCAN_ENTRIES)
    found = []

    def collect(fd, path, listing, prefix, *, allow_workspace):
        has_collection = False
        for name, info in listing.children.items():
            if name.casefold() == "projects" or not _candidate(name, allow_workspace=allow_workspace):
                continue
            with _child(fd, name, info) as child:
                child_path = path / name
                rows = _list(child, child_path, blocked, budget)
                if rows.linked_tree:
                    continue
                location = prefix + name
                if allow_workspace and collections(child, child_path, rows, location + "/"):
                    has_collection = True
                    continue
                proof = _observe(child, child_path, blocked, budget, rows)
                if proof:
                    if len(found) >= MAX_PROJECTS:
                        raise _limit()
                    found.append(Found(display_name(name), location, proof))
        return has_collection

    def collections(fd, path, listing, prefix):
        present = False
        for name, info in listing.children.items():
            if name.casefold() != "projects":
                continue
            present = True
            with _child(fd, name, info) as child:
                parent = path / name
                rows = _list(child, parent, blocked, budget)
                if not rows.linked_tree:
                    collect(child, parent, rows, prefix + name + "/", allow_workspace=False)
        return present

    with _root(value, data, expected, budget, workspace=True) as (fd, path, blocked, identity):
        rows = _list(fd, path, blocked, budget)
        if rows.linked_tree:
            # An explicitly selected workspace checkout can still be the
            # owner of projects/. Do not enumerate any of its other members.
            try:
                info = os.stat("projects", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                if (
                    stat.S_ISDIR(info.st_mode)
                    and _owned(info, os.fstat(fd).st_dev)
                    and _fold(path / "projects") not in blocked
                ):
                    rows.children["projects"] = info
        direct = collections(fd, path, rows, "")
        if not rows.linked_tree:
            nested = collect(fd, path, rows, "", allow_workspace=path.name.casefold() != "projects")
            if not direct and not nested and _candidate(path.name):
                own = _observe(fd, path, blocked, budget, rows)
                # Prefer a coherent code tree over individual internal modules.
                # A parent with only utility scripts never hides real products.
                primary = any(
                    _is_tree(k, path.name) and normalized(k) != "scripts" for k in rows.children
                )
                if own and (not found or (primary and own.source_count > len(rows.files))):
                    found = [Found(display_name(path.name), ".", own)]
    return Scan(identity, tuple(sorted(found, key=lambda f: (normalized(f.name), f.location))))


def _member_parts(location):
    if location == ".":
        return []
    parts = location.split("/")
    if (
        len(parts) not in (1, 2, 3)
        or (len(parts) >= 2 and parts[-2].casefold() != "projects")
        or (
            len(parts) == 3
            and (parts[0].casefold() == "projects" or not _candidate(parts[0], allow_workspace=True))
        )
        or not _candidate(parts[-1])
    ):
        raise _invalid()
    return parts


def _inspect(value, data, expected, location, *, budget=None, suggest_contents=False):
    budget = budget or _Budget(_enabled, time.monotonic() + MAX_SECONDS, MAX_ENTRIES)
    with _root(value, data, expected, budget, workspace=expected is not None) as (
        fd,
        path,
        blocked,
        identity,
    ):

        def inspect(current, base, parts):
            if not parts:
                listing = _list(current, base, blocked, budget)
                proof = _observe(current, base, blocked, budget, listing)
                if proof or not suggest_contents or current != fd:
                    return proof
                if listing.linked_tree:
                    # Linked checkouts expose only a real, local projects/ collection.
                    try:
                        info = os.stat("projects", dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        return None
                    if (
                        stat.S_ISDIR(info.st_mode)
                        and _owned(info, os.fstat(fd).st_dev)
                        and _fold(base / "projects") not in blocked
                    ):
                        return Container(identity)
                elif any(
                    name.casefold() == "projects" or _candidate(name, allow_workspace=True)
                    for name in listing.children
                ):
                    return Container(identity)
                return None
            if _git_pointer(current) and not (current == fd and len(parts) == 2):
                raise _invalid()
            name = parts[0]
            if _fold(base / name) in blocked:
                raise _invalid()
            info = os.stat(name, dir_fd=current, follow_symlinks=False)
            with _child(current, name, info) as child:
                return inspect(child, base / name, parts[1:])

        parts = _member_parts(location)
        if expected is not None and (
            (not parts and not _candidate(path.name))
            or (len(parts) == 3 and path.name.casefold() == "projects")
        ):
            raise _invalid()
        proof = inspect(fd, path, parts)
        if not proof:
            raise _missing()
        return proof


def inspect_member(value: str, data: Path, expected: str, location: str) -> Observation:
    if not isinstance(expected, str) or not expected or not isinstance(location, str):
        raise _invalid()
    return _inspect(value, data, expected, location)


def inspect_selected(value: str, data: Path) -> Observation:
    return _inspect(value, data, None, ".")


def inspect_offers(locations, data, before_member):
    """Inspect only confirmed application roots (not their parent or its projects).

    Keep the same per-project and whole-batch budgets as manual workspace checks.
    Isolate ordinary folder failures. Authentication or grant failures cancel the batch.
    """
    if not 1 <= len(locations) <= MAX_PROJECTS:
        raise _invalid()
    deadline = time.monotonic() + MAX_SCAN_SECONDS
    remaining = MAX_SCAN_ENTRIES
    results = {}
    for value, expected in locations.items():
        before_member(value)
        start = min(remaining, MAX_ENTRIES)
        budget = _Budget(_enabled, min(deadline, time.monotonic() + MAX_SECONDS), start)
        try:
            if project_hint_path(value, data) is None:
                raise _invalid()
            results[value] = _inspect(
                value, data, expected, ".", budget=budget, suggest_contents=expected is None
            )
        except AppError as exc:
            if exc.code not in (
                "invalid_path",
                "project_no_source",
                "project_root_changed",
                "project_scan_limit",
            ):
                raise
            results[value] = exc.code
        remaining -= start - budget.remaining
    return results


def inspect_members(value, data, expected, locations, active, before_member):
    """Recheck only chosen members under both individual and whole-workspace ceilings."""
    if not expected or not 1 <= len(locations) <= MAX_PROJECTS:
        raise _invalid()
    deadline = time.monotonic() + MAX_SCAN_SECONDS
    remaining = MAX_SCAN_ENTRIES
    results = []
    for location in locations:
        before_member()
        start = min(remaining, MAX_ENTRIES)
        budget = _Budget(active, min(deadline, time.monotonic() + MAX_SECONDS), start)
        results.append(_inspect(value, data, expected, location, budget=budget))
        remaining -= start - budget.remaining
    return results
