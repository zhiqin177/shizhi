"""Session-only attachment handling. No imports, paths, original bytes or browser caches."""

import re
import threading
import time
from dataclasses import dataclass

from app.core.errors import AppError
from app.models.library import now_ms, uid
from app.schemas.composer import ComposerFile
from app.tools import documents

TTL = 20 * 60
EXTENSIONS = frozenset({".txt", ".md", ".markdown", ".pdf", ".docx"})


@dataclass(repr=False)
class File:
    session: str
    card: ComposerFile
    text: str
    deadline: float
    timer: threading.Timer


def extract(data):
    name = documents.safe_filename(data.filename, EXTENSIONS)
    raw = documents.decode_upload(data.content)
    text = documents.extract(name, raw)
    return name, str(text)


class Attachments:
    def __init__(self):
        self.lock = threading.RLock()
        self.open: dict[str, File] = {}
        self.closed = False

    def add(self, session, name, text):
        with self.lock:
            if self.closed or len(self.open) >= 16:
                raise AppError("file_busy", "临时文件过多，请先移除不用的附件。", 429)
            key = uid()
            card = ComposerFile(id=key, filename=name, size=len(text), expires_at=now_ms() + TTL * 1000)
            timer = threading.Timer(TTL, self.remove, args=(session, key))
            timer.daemon = True
            self.open[key] = File(session, card, text, time.monotonic() + TTL, timer)
            timer.start()
            return card

    def read(self, session, key):
        with self.lock:
            item = self.open.get(key)
            if not item or item.session != session or time.monotonic() >= item.deadline:
                raise AppError("attachment_expired", "附件已移除或过期，请重新选择。", 409)
            return item.text

    def remove(self, session, key):
        with self.lock:
            item = self.open.get(key)
            if item and item.session == session:
                del self.open[key]
                item.timer.cancel()

    def close(self):
        with self.lock:
            self.closed = True
            for key, item in list(self.open.items()):
                self.remove(item.session, key)


def _terms(text):
    tokens = set()
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9.+_-]+", text.casefold()):
        if word.isascii():
            if len(word) > 1 or word.isdigit():
                tokens.add(word)
        else:
            tokens.update(word[i : i + 2] for i in range(len(word) - 1))
    return tokens - {
        "这个",
        "什么",
        "多少",
        "文件",
        "一下",
        "怎么",
        "哪些",
        "内容",
        "有什",
        "请问",
        "如何",
    }


def excerpts(text, question, limit):
    """Bound the request, not the local search. Rank through the very last line."""
    query = _terms(question)
    matches = []
    complete = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        for start in range(0, len(line), 320):
            value = line[start : start + 320]
            if not value.strip():
                continue
            score = len(query & _terms(value))
            matches.append((-score, complete, value))
            complete += 1
    ranked = sorted(matches)[:limit]
    return [v for _, _, v in sorted(ranked, key=lambda x: x[1])], complete > limit
