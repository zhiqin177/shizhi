"""Short metadata checks on version-pinned grants. Never hold the writer while walking disk."""

import threading
from contextlib import contextmanager

from sqlalchemy import select

from app.core.errors import AppError
from app.models.project_index import ProjectRoot
from app.repositories.owned import owned, snapshot, writing
from app.services import project_index
from app.tools import project_folder
from app.tools.documents import protect_credentials


class Checks:
    def __init__(self, factory, config, clock):
        self.db = factory
        self.config = config
        self.clock = clock
        self.lock = threading.Lock()
        self.running = {}

    @contextmanager
    def reserve(self, owner, key):
        token = (owner, key)
        cancel = threading.Event()
        with self.lock:
            if token in self.running:
                raise AppError("busy", "正在检查这个位置，请稍后刷新。", 409)
            self.running[token] = cancel
        try:
            yield cancel
        finally:
            with self.lock:
                self.running.pop(token, None)

    def cancel(self, owner, key):
        with self.lock:
            event = self.running.get((owner, key))
            if event:
                event.set()

    def refresh(self, owner, key, version, *, session=None, stopped=None):
        def guard(db):
            if session:
                session(db)
            row = owned(db, ProjectRoot, owner, key, version)
            if not session and not row.automatic:
                raise AppError("project_scan_revoked", "已暂停自动检查。", 409)
            return row

        with self.reserve(owner, key) as cancel:
            with snapshot(self.db) as db:
                root = guard(db)
                path, identity = root.location, root.identity

            def active():
                return not cancel.is_set() and not (stopped and stopped.is_set())

            failure = None
            try:
                with protect_credentials(self.config.read()):
                    result = project_folder.scan_root(path, self.config.paths.data, identity, active)
            except AppError as exc:
                if exc.code == "project_scan_revoked":
                    raise
                failure = exc
            with writing(self.db) as db:
                root = guard(db)
                if not active():
                    raise AppError("project_scan_revoked", "本次检查已取消。", 409)
                if failure:
                    project_index.failure(db, root, failure.code, self.clock())
                else:
                    with protect_credentials(self.config.read()):
                        project_index.record(db, root, result, self.clock())
            if failure:
                raise failure

    def due(self, stop):
        # A bounded check per wake-up. A restart uses next_check from the last committed scan.
        with self.db() as db:
            row = db.execute(
                select(ProjectRoot.owner_id, ProjectRoot.id, ProjectRoot.version)
                .where(ProjectRoot.automatic.is_(True), ProjectRoot.next_check <= self.clock())
                .order_by(ProjectRoot.next_check, ProjectRoot.id)
                .limit(1)
            ).first()
        if row and not stop.is_set():
            self.refresh(*row, stopped=stop)
