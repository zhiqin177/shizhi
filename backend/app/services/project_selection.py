"""Ephemeral native picker selections. Only a confirmed project is durable."""

import secrets
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

from app.core.errors import AppError
from app.schemas import project_index as spec
from app.tools.project_folder import Observation, inspect_member
from app.tools.project_inventory import display_name

TTL = 180


def expired():
    return AppError("project_selection_stale", "文件夹已变化或本次核对已失效，请重新选择。", 409)


@dataclass(frozen=True, repr=False)
class Selection:
    owner: str
    session: str
    name: str
    location: str
    proof: Observation
    deadline: float
    timer: threading.Timer

    def check(self):
        if time.monotonic() >= self.deadline:
            raise expired()

    def recheck(self, data: Path):
        self.check()
        # Identity is checked before enumeration as well as after it.
        try:
            actual = inspect_member(self.location, data, self.proof.identity, ".")
        except AppError as exc:
            if exc.code in ("project_root_changed", "invalid_path", "project_no_source"):
                raise expired() from None
            raise
        if replace(actual, observed_at=self.proof.observed_at) != self.proof:
            raise expired()
        return actual


class Selections:
    """One pending choice per session. Neither paths nor cookies go into a receipt."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pending: dict[str, Selection] = {}
        self._closed = False

    def add(self, owner, session, name, location, proof):
        folder = display_name(Path(location).name)
        if not folder:
            raise AppError("invalid_path", "请重新选择项目文件夹。", 422)
        key = secrets.token_hex(16)
        receipt = spec.FolderPreview(
            id=key, name=name, folder=folder, source_count=proof.source_count, strength=proof.strength
        )
        timer = threading.Timer(TTL, self.discard, args=(key, owner, session))
        timer.daemon = True
        with self._lock:
            for old, selection in list(self._pending.items()):
                if (selection.owner, selection.session) == (owner, session):
                    self._pending.pop(old).timer.cancel()
            if self._closed or len(self._pending) >= 6:
                raise AppError("project_picker_busy", "请先完成已打开的文件夹核对。", 409)
            self._pending[key] = Selection(
                owner, session, name, location, proof, time.monotonic() + TTL, timer
            )
            try:
                timer.start()
            except RuntimeError:
                self._pending.pop(key)
                raise AppError("project_picker_busy", "请稍后再选择文件夹。", 503) from None
        return receipt

    def discard(self, key, owner, session) -> Selection | None:
        with self._lock:
            item = self._pending.get(key)
            if item and (item.owner, item.session) == (owner, session):
                item.timer.cancel()
                return self._pending.pop(key)
        return None

    def take(self, owner, session, request):
        item = self.discard(request.id, owner, session)
        if not item or item.name != request.name:
            raise expired()
        item.check()
        if item.proof.strength != "strong":
            raise AppError("project_weak", "单个脚本需要先建立候选，再单独核对。", 409)
        return item

    def close(self):
        with self._lock:
            self._closed = True
            for selection in self._pending.values():
                selection.timer.cancel()
            self._pending.clear()
