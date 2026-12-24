"""Strict, bounded local text extraction. A report never runs code or opens a URL."""

import base64
import binascii
import csv
import io
import json
import os
import re
import stat
import subprocess
import sys
import unicodedata
import zipfile
from contextlib import contextmanager
from contextvars import ContextVar
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

from app.core.config import BACKEND, secret_in

MAX_BYTES = 5 * 1024 * 1024
MAX_TEXT = 120000
REPORT_EXTENSIONS = frozenset({".pdf", ".docx", ".md", ".markdown", ".txt", ".csv", ".html", ".htm"})
AI_EXPORTS = frozenset({".json", ".jsonl", ".ndjson"})
AI_EXTENSIONS = AI_EXPORTS | REPORT_EXTENSIONS
PROGRESS_EXTENSIONS = frozenset({".json", ".md", ".txt"})
PRIVATE_EXPORT = re.compile(
    r"(?i)(?:^|[-_. ])(?:accounts?|credentials?|auth|oauth|tokens?|profiles?|api[-_]?keys?|kv|keychain|passwords?|login|keys?|cookies?|secrets?|settings|environment|config|private[-_]?key|sessions?[-_]?keys?)(?:[-_. ]|$)"
    r"|凭据|密码|令牌|私钥|登录信息|密钥"
)
BAD_CREDENTIAL = re.compile(
    r"(?im)(?:^|\s)(?:authorization|api[-_ ]?key|access[-_ ]?token|password|密码|密钥|邀请码)"
    r"\s*[:=：]\s*\S{4,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|bearer\s+[a-z0-9_.\-]{12,}"
)
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]")

MESSAGES = {
    "missing_history": "所选范围未找到可读取的会话。可先在应用中保留本机记录，或添加导出文件。",
    "history_format": "只支持已适配的对话格式，未识别的记录已跳过。可选择兼容的导出文件。",
    "daily_missing": "尚未收到当日 Grok Bot 日报，旧资料仍可查阅。",
    "daily_format": "未识别有效日报，请检查标题、日期和正文。",
    "invalid_path": "请选择本机的单一文件或专用文件夹，不能使用隐藏路径、链接或宽泛目录。",
    "unsafe_file": "文件名称、链接或实际格式不安全，已跳过。",
    "unsupported": "不支持这种文件。可用 PDF、DOCX、Markdown、TXT、网页或 CSV。",
    "too_large": "文件或解压内容超过上限，已跳过。",
    "unreadable": "读不到已授权的位置，请核对文件位置和本机权限。",
    "changed": "读取时文件发生变化，将在下次同步重试。",
    "empty": "未提取到可读文字。扫描 PDF 需先转为可选择的文字。",
    "invalid_text": "无法解析为受支持的 UTF-8 文字或文件结构。",
    "sensitive": "发现疑似凭据，已跳过对应内容。",
    "timeout": "本机解析超时，已保留已有资料。",
    "unavailable": "来源暂不可读。请确认应用可用及本机历史已开启。",
    "incomplete": "本次只覆盖部分资料，已保留可确认的部分。",
    "incompatible": "本机数据格式未能识别，未猜测或导入未知内容。",
    "index_off": "Orca 会话历史索引未开启，请在 Orca 设置中核对。",
    "index_busy": "Orca 索引正在生成，当前内容可能不全。",
    "missing_cache": "没有找到可读的 Grok Bot 本机对话缓存，不会读取云端。",
    "unknown_pair": "回答缺少可靠的对应编号，已保留可识别的问题。",
    "no_fields": "未找到明确的阶段、下一步、截止日或风险，未生成建议。",
    "wrong_project": "进度中的项目名与授权项目不一致，已跳过。",
    "stale": "早于同一来源已核对的时间，未覆盖新进度。",
    "interrupted": "同步被中断，已保留之前的成果。可以重新同步。",
    "paused": "来源或项目已暂停，停止本轮读取。",
    "scan_limit": "本轮已达读取上限。请再次同步以继续，或将文件分批放进专用目录。",
    "failed": "本机同步失败。已有资料保留，可以稍后重新检查。",
}


class ReadIssue(Exception):
    def __init__(self, code):
        self.code = code if code in MESSAGES else "failed"
        super().__init__(self.code)


_credentials = ContextVar("local_credentials", default=())


@contextmanager
def protect_credentials(settings):
    # Match the current local configuration even if a credential uses an unfamiliar format.
    token = _credentials.set((settings.invite, settings.api_key))
    try:
        yield
    finally:
        _credentials.reset(token)


def private_text(value: str) -> bool:
    return bool(
        secret_in(value, *_credentials.get()) or BAD_CREDENTIAL.search(value) or CONTROL.search(value)
    )


def safe_filename(raw: str, extensions=REPORT_EXTENSIONS) -> str:
    name = unicodedata.normalize("NFC", raw)
    if (
        not name
        or len(name.encode("utf-8")) > 240
        or name != name.strip()
        or name.startswith((".", "~", "$"))
        or re.search(r"[\\/:*?\"<>|\r\n\t]", name)
        or private_text(name)
        or ".." in name
        or "%" in name
    ):
        raise ReadIssue("unsafe_file")
    if Path(name).suffix.lower() not in extensions:
        raise ReadIssue("unsupported")
    if re.search(r"(?i)\.(?:exe|sh|app|js|command|dmg|bat|scpt|env|key|pem)\.", name):
        raise ReadIssue("unsafe_file")
    return name


def installation_boundary(backend: Path) -> Path:
    """Protect the kit when present. An exported Mac app has no projects/ parent."""
    product = backend.parent
    for folder in product.parents:
        if folder.name.casefold() == "projects" and (folder.parent / "kit.sh").is_file():
            return folder.parent
    return product


def require_export_name(name):
    if PRIVATE_EXPORT.search(name):
        raise ReadIssue("unsafe_file")


def authorized_location(value: str, kind: str) -> Path:
    if (
        not value
        or not value.startswith("/")
        or value.startswith("//")
        or private_text(value)
        or "\n" in value
        or "\\" in value
        or ":" in value
    ):
        raise ReadIssue("invalid_path")
    path = Path(value)
    home = Path.home()

    def fold(item):
        # macOS commonly treats different case and Unicode composition as one location.
        return Path(unicodedata.normalize("NFC", str(item)).casefold())

    broad = {
        Path("/"),
        Path("/Users"),
        Path("/Users/Shared"),
        home,
        home / "Documents",
        home / "Downloads",
        home / "Desktop",
        Path("/private/tmp"),
        Path("/private/var"),
        Path("/private/var/folders"),
    }
    restricted = (
        home / "Library",
        home / ".ssh",
        Path("/etc"),
        Path("/dev"),
        Path("/bin"),
        Path("/Applications"),
        Path("/System"),
        Path("/Volumes"),
        Path("/Library"),
        Path("/Network"),
        Path("/usr"),
        Path("/private/etc"),
        installation_boundary(BACKEND),
    )
    folded = fold(path)
    if (
        any(part.startswith(".") for part in path.parts[1:])
        or any(c in value for c in ("\r", "\t"))
        or folded in {fold(p) for p in broad}
        or any(folded.is_relative_to(fold(p)) for p in restricted)
    ):
        raise ReadIssue("invalid_path")
    if len(path.parts) < 3 or any(part.is_symlink() for part in [path, *path.parents]):
        raise ReadIssue("invalid_path")
    if kind in ("ai_file", "ai_folder"):
        require_export_name(path.name)
    if kind in ("reports", "progress_drop", "grok_folder", "ai_folder"):
        if not path.is_dir():
            raise ReadIssue("unreadable")
    else:
        safe_filename(
            path.name,
            AI_EXTENSIONS
            if kind == "ai_file"
            else PROGRESS_EXTENSIONS
            if kind == "progress_file"
            else {".json", ".jsonl", ".txt", ".md"}
            if kind == "grok_file"
            else {".json", ".jsonl"},
        )
        if not path.is_file():
            raise ReadIssue("unreadable")
    return path


def pinned_directory(path: Path) -> int:
    if not path.is_absolute() or ".." in path.parts:
        raise ReadIssue("invalid_path")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_DIRECTORY
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def direct_files(path: Path, max_entries=2000):
    """List this folder only, without traversing subfolders or following symlinks."""
    fd = pinned_directory(path)
    try:
        with os.scandir(fd) as entries:
            for index, item in enumerate(entries):
                if index >= max_entries:
                    raise ReadIssue("scan_limit")
                if item.name.startswith((".", "~")) or item.is_dir(follow_symlinks=False):
                    continue
                yield path / item.name
    finally:
        os.close(fd)


def read_bytes(path: Path, limit=MAX_BYTES) -> bytes:
    """Read through pinned directory descriptors. No parent symlink may redirect an approved scope."""
    if not path.is_absolute() or ".." in path.parts:
        raise ReadIssue("invalid_path")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    parent = None
    try:
        parent = pinned_directory(path.parent)
        fd = os.open(path.name, flags, dir_fd=parent)
        with os.fdopen(fd, "rb") as file:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise ReadIssue("unsafe_file")
            if before.st_size > limit:
                raise ReadIssue("too_large")
            content = file.read(limit + 1)
            after = os.fstat(fd)
            if before.st_size != len(content) or before.st_mtime_ns != after.st_mtime_ns:
                raise ReadIssue("changed")
            if not content:
                raise ReadIssue("empty")
            return content
    except OSError:
        raise ReadIssue("unreadable") from None
    finally:
        if parent is not None:
            os.close(parent)


def decode_upload(data: str) -> bytes:
    try:
        value = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ReadIssue("invalid_text") from None
    if len(value) > MAX_BYTES:
        raise ReadIssue("too_large")
    return value


class VisibleText(HTMLParser):
    invisible = {"script", "style", "noscript", "template", "svg", "iframe", "object", "head"}

    def __init__(self):
        super().__init__()
        self.lines = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.invisible:
            self.hidden += 1
        elif tag in ("br", "p", "div", "h1", "h2", "h3", "li", "tr"):
            self.lines.append("\n")

    def handle_endtag(self, tag):
        if tag in self.invisible:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.lines.append(data)


def clean_text(value: str) -> str:
    text = "\n".join(line.rstrip() for line in value.splitlines() if line.strip()).strip()
    if len(text) > MAX_TEXT:
        raise ReadIssue("too_large")
    if not text:
        raise ReadIssue("empty")
    if private_text(text):
        raise ReadIssue("sensitive")
    return text


def text_bytes(data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise ReadIssue("invalid_text") from None
    if CONTROL.search(text) or data.startswith(
        (b"%PDF-", b"PK\x03\x04", b"MZ", b"\x7fELF", b"GIF8", b"SQLite format")
    ):
        raise ReadIssue("unsafe_file")
    return text


def extract(name: str, data: bytes) -> str:
    suffix = Path(safe_filename(name)).suffix.lower()
    if not data:
        raise ReadIssue("empty")
    if len(data) > MAX_BYTES:
        raise ReadIssue("too_large")
    if suffix in (".pdf", ".docx"):
        if not data.startswith(b"%PDF-" if suffix == ".pdf" else b"PK\x03\x04"):
            raise ReadIssue("unsafe_file")
        # Document libraries run in a short-lived worker. Do not expose parser diagnostics.
        try:
            out = subprocess.run(
                [sys.executable, "-m", "app.tools.document_worker", suffix],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=BACKEND,
                env={"LANG": "en_US.UTF-8", "PYTHONUTF8": "1"},
                timeout=10,
                check=False,
            )
            result = json.loads(out.stdout)
        except subprocess.TimeoutExpired:
            raise ReadIssue("timeout") from None
        except (OSError, ValueError):
            raise ReadIssue("unsafe_file") from None
        if result.get("error"):
            raise ReadIssue(result["error"])
        return clean_text(result["text"])
    text = text_bytes(data)
    looks_html = bool(
        re.search(
            r"<(?:!doctype\s+html|html|head|body|h[1-6]|div|p|table|article|script|section|ul)\b",
            text,
            re.I,
        )
    )
    if suffix in (".html", ".htm"):
        if not looks_html:
            raise ReadIssue("invalid_text")
        parser = VisibleText()
        parser.feed(text)
        parser.close()
        text = "".join(parser.lines)
    elif looks_html:
        raise ReadIssue("unsafe_file")
    elif suffix == ".csv":
        try:
            rows = csv.reader(io.StringIO(text), strict=True)
            values = []
            width = None
            for row in rows:
                if not row:
                    continue
                width = width or len(row)
                if width < 2 or len(row) != width or width > 100 or len(values) >= 10000:
                    raise ReadIssue("invalid_text")
                values.append(" | ".join(row))
            text = "\n".join(values)
        except csv.Error:
            raise ReadIssue("invalid_text") from None
    return clean_text(text)


def check_docx(data: bytes):
    from defusedxml import ElementTree

    with zipfile.ZipFile(io.BytesIO(data)) as package:
        members = package.infolist()
        names = set(package.namelist())
        if not {"word/document.xml", "[Content_Types].xml", "_rels/.rels"} <= names or len(
            members
        ) != len(names):
            raise ReadIssue("unsafe_file")
        if len(names) > 500 or sum(v.file_size for v in members) > 20 * 1024 * 1024:
            raise ReadIssue("too_large")
        for entry in members:
            name = entry.filename
            if (
                name.startswith("/")
                or "\\" in name
                or ".." in PurePosixPath(name).parts
                or entry.flag_bits & 1
                or stat.S_ISLNK(entry.external_attr >> 16)
                or re.search("(?i)vbaproject|embeddings/|activex|\\.bin$", name)
            ):
                raise ReadIssue("unsafe_file")
            if entry.file_size > max(100000, entry.compress_size * 250):
                raise ReadIssue("too_large")
            if name.endswith((".xml", ".rels")):
                xml = package.read(entry)
                ElementTree.fromstring(xml, forbid_dtd=True)
                if re.search(rb"(?i)macroEnabled|TargetMode\s*=\s*['\"]External['\"]", xml):
                    raise ReadIssue("unsafe_file")
