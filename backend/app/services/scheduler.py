"""Local-only sync. The persisted grant is rechecked at queue, read and commit boundaries."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.library import Project, Source, SyncRun, now_ms
from app.repositories.audit import log
from app.repositories.owned import owned, writing
from app.schemas.collection import parse_plan
from app.schemas.library import Counts
from app.services import briefs, library, projects, sources
from app.services.collection import reserve_slot
from app.services.research import digest, pair
from app.tools import conversations, daily, histories
from app.tools.documents import (
    AI_EXPORTS,
    AI_EXTENSIONS,
    MAX_BYTES,
    MESSAGES,
    PROGRESS_EXTENSIONS,
    REPORT_EXTENSIONS,
    ReadIssue,
    authorized_location,
    direct_files,
    extract,
    protect_credentials,
    read_bytes,
    require_export_name,
    safe_filename,
)
from app.tools.transcripts import export_messages

AUTO_INTERVAL = 300_000
MAX_FILES = 100
MAX_SECONDS = 80


def restore_slot(task, source):
    # An interrupted job may retry its own slot only under the same active grant.
    if (
        task.scheduled_for is not None
        and source.version == task.source_version
        and source.enabled
        and source.automatic
    ):
        source.next_collection_at = task.scheduled_for


def require_active(db, owner, job):
    task = owned(db, SyncRun, owner, job)
    source = owned(db, Source, owner, task.source_id)
    if task.state not in sources.ACTIVE or not source.enabled or source.version != task.source_version:
        raise ReadIssue("paused")
    if source.project_id and owned(db, Project, owner, source.project_id).state != "active":
        raise ReadIssue("paused")
    return task, source


class Collector:
    def __init__(self, factory, owner, key, stopping, config, clock=now_ms):
        self.clock = clock
        self.config = config
        self.db = factory
        self.owner = owner
        self.key = key
        self.stopping = stopping
        self.stats = Counts()
        self.expires = time.monotonic() + MAX_SECONDS
        self.recheck_after = 0
        self.gaps = []
        self.unchanged_export = False

    def active(self, *, force=False):
        if self.stopping.is_set():
            raise ReadIssue("interrupted")
        if time.monotonic() > self.expires:
            raise ReadIssue("scan_limit")
        if force or time.monotonic() >= self.recheck_after:
            with self.db() as db:
                require_active(db, self.owner, self.key)
            self.recheck_after = time.monotonic() + 0.075
        return True

    def issue(self, code):
        if code in ("paused", "interrupted"):
            raise ReadIssue(code)
        if code not in MESSAGES:
            code = "failed"
        if code not in self.stats.issues:
            self.stats.issues.append(code)
        if (
            code in ("unknown_pair", "incomplete", "incompatible", "invalid_text", "history_format")
            and code not in self.gaps
        ):
            self.gaps.append(code)
        if code not in ("unknown_pair", "index_busy", "incomplete", "scan_limit"):
            self.stats.failed += 1

    def checkpoint(self, db, key, sig, changes):
        task, source = require_active(db, self.owner, self.key)
        # Insert the material, update the counters and save the cursor atomically.
        outcomes = changes(db, source)
        gaps = dict(source.checkpoint.get("gaps", {}))
        if self.gaps:
            gaps[key] = self.gaps.copy()
        else:
            gaps.pop(key, None)
        source.checkpoint = {**source.checkpoint, key: sig, "gaps": gaps}
        for code in outcomes:
            setattr(self.stats, code, getattr(self.stats, code) + 1)
        self.stats.checked += 1
        task.stats = self.stats.model_dump()
        db.flush()

    def chats(self, source, path):
        kind = source.kind.split("_")[0]
        batches = (
            histories.batches if source.kind in sources.APP_HISTORY else conversations.chat_batches
        )
        for key, sig, messages in batches(
            source.kind, path, source.checkpoint, self.issue, self.active
        ):
            self.active(force=True)
            found, filtered, unmatched = pair(messages, kind)
            self.stats.filtered += filtered
            self.stats.missing += sum(1 for row in found if row.missing)
            if unmatched:
                self.issue("unknown_pair")
            # Bound a single writer transaction. Older turns in oversized sessions are explicitly flagged.
            if len(found) > 2000:
                self.issue("incomplete")
                found = found[-2000:]

            def collect(db, grant, records=found):
                return [library.put_research(db, self.owner, grant, entry) for entry in records]

            with writing(self.db) as db:
                self.checkpoint(db, key, sig, collect)
            self.gaps.clear()

    def files(self, source, path, project_name):
        ai = source.kind in sources.AI_FILES
        reports = source.kind == "reports" or ai
        files = [path] if source.kind in ("progress_file", "ai_file") else direct_files(path)
        spent = 0
        visits = 0
        for item in files:
            self.active(force=True)
            self.gaps.clear()
            try:
                name = safe_filename(
                    item.name,
                    AI_EXTENSIONS if ai else REPORT_EXTENSIONS if reports else PROGRESS_EXTENSIONS,
                )
                if ai:
                    require_export_name(name)
                    if item.is_symlink():
                        raise ReadIssue("unsafe_file")
                key = digest(name)
                sig, stamp = conversations.signature(item)
                if source.checkpoint.get(key) == sig:
                    # A retained, unchanged export is still a valid part of this selected folder.
                    if ai:
                        self.unchanged_export = True
                    continue
                if visits >= MAX_FILES or spent >= 40 * 1024 * 1024:
                    raise ReadIssue("scan_limit")
                visits += 1
                transcript = ai and item.suffix.lower() in AI_EXPORTS
                data = read_bytes(
                    item, conversations.MAX_CACHE if transcript else MAX_BYTES if reports else 64 * 1024
                )
                spent += len(data)
                if conversations.signature(item)[0] != sig:
                    raise ReadIssue("changed")
                if transcript:
                    messages = export_messages(data, item, key, stamp, self.issue)
                    found, filtered, unmatched = pair(messages, "ai")
                    self.stats.filtered += filtered
                    if unmatched:
                        self.issue("unknown_pair")
                    if len(found) > 2000:
                        self.issue("incomplete")
                        found = found[-2000:]
                    self.stats.missing += sum(1 for row in found if row.missing)

                    def save(db, grant, records=found, filename=name):
                        return [
                            library.put_research(db, self.owner, grant, row, filename=filename)
                            for row in records
                        ]
                elif reports:
                    text = extract(name, data)
                    count = len(data)

                    def save(db, grant, filename=name, body=text, size=count, observed=stamp):
                        return [
                            library.put_report(
                                db, self.owner, filename, body, size, source=grant, stamp=observed
                            )[0]
                        ]
                else:
                    fields, when = projects.parse_progress(name, data, project_name, stamp)

                    def save(db, grant, filename=name, changes=fields, observed=when):
                        project = owned(db, Project, self.owner, grant.project_id)
                        if project.name != project_name:
                            raise ReadIssue("wrong_project")
                        return [projects.receive(db, self.owner, grant, changes, observed, filename)]

                self.active(force=True)
                with writing(self.db) as db:
                    self.checkpoint(db, key, sig, save)
            except ReadIssue as exc:
                if exc.code in ("scan_limit", "paused", "interrupted"):
                    raise
                self.issue(exc.code)
            except OSError:
                self.issue("unreadable")

    def reports(self, source, path):
        now = self.clock()
        start, end = daily.active_window(source, now)
        if source.kind == "grok_daily":
            batches = (
                (key, sig, daily.deliveries(messages))
                for key, sig, messages in conversations.chat_batches(
                    "grok", path, source.checkpoint, self.issue, self.active, require_message_time=True
                )
            )
        else:
            batches = daily.files(source, path, self.issue, self.active)
        for key, sig, docs in batches:
            self.active(force=True)
            pending = []
            future = False
            for doc in docs:
                if daily.day(doc.at) > end or doc.at > now + 300_000:
                    future = True
                elif daily.day(doc.at) < start:
                    self.stats.filtered += 1
                elif not daily.parts(doc.text, doc.at, now):
                    self.issue("daily_format")
                else:
                    pending.append(doc)
            if len(pending) > 100:
                raise ReadIssue("scan_limit")

            def save(db, grant, items=pending):
                outcomes = []
                for item in items:
                    outcomes.append(library.put_daily(db, self.owner, grant, item, now))
                    grant.checkpoint = {
                        **grant.checkpoint,
                        "daily_received": max(
                            grant.checkpoint.get("daily_received", ""), daily.day(item.at)
                        ),
                    }
                return outcomes

            with writing(self.db) as db:
                self.checkpoint(db, key, "" if future else sig, save)
        with self.db() as db:
            _, grant = require_active(db, self.owner, self.key)
            expected = (
                daily.day(now) if grant.collection_schedule is not None else daily.expected_day(now)
            )
            if grant.checkpoint.get("daily_received", "") < expected:
                self.stats.issues.append("daily_missing")

    def collect(self):
        with writing(self.db) as db:
            task, source = require_active(db, self.owner, self.key)
            # Old native daily cursors counted image metadata as a broken conversation
            # and skipped direct deliveries. Re-evaluate files once, keeping the grant window.
            if source.kind == "grok_daily" and "native_daily_version" not in source.checkpoint:
                source.checkpoint = {
                    **{
                        key: value
                        for key, value in source.checkpoint.items()
                        if key.startswith("daily_")
                    },
                    "native_daily_version": 2,
                }
            task.state = "running"
            task.started_at = self.clock()
            project_name = (
                owned(db, Project, self.owner, source.project_id).name if source.project_id else None
            )
        self.active(force=True)
        path = (
            histories.location(source.kind)
            if source.kind in sources.APP_HISTORY
            else conversations.local_location("grok" if source.kind == "grok_daily" else source.kind)
            if source.kind in sources.NATIVE
            else authorized_location(source.location, source.kind)
        )
        if source.kind in daily.KINDS:
            self.reports(source, path)
        elif source.kind in ("reports", "progress_file", "progress_drop", *sources.AI_FILES):
            self.files(source, path, project_name)
        else:
            self.chats(source, path)
        with self.db() as db:
            _, grant = require_active(db, self.owner, self.key)
            for codes in grant.checkpoint.get("gaps", {}).values():
                for code in codes:
                    if code not in self.stats.issues:
                        self.stats.issues.append(code)

    def run(self):
        error = ""
        try:
            with protect_credentials(self.config.read()):
                self.collect()
        except ReadIssue as exc:
            error = exc.code
        except OSError:
            error = "unreadable"
        except Exception:
            error = "failed"
        if error and error not in ("interrupted", "paused"):
            self.issue(error)
        stats = self.stats
        if error in ("interrupted", "paused"):
            status = error
        elif stats.issues:
            status = (
                "failed"
                if stats.failed and not stats.checked and not self.unchanged_export
                else "partial"
            )
        else:
            status = "done"
        with writing(self.db) as db:
            task = owned(db, SyncRun, self.owner, self.key)
            if task.state not in sources.ACTIVE:
                return
            grant = owned(db, Source, self.owner, task.source_id)
            if grant.version != task.source_version or not grant.enabled:
                status = error = "paused"
            task.state = status
            task.finished_at = self.clock()
            task.reason = error or (stats.issues[0] if stats.issues else "")
            task.stats = stats.model_dump()
            if status == "done":
                grant.last_success = task.finished_at
            elif status == "interrupted":
                restore_slot(task, grant)
            log(db, self.owner, "sync", status, task.id)


class Scheduler:
    def __init__(self, factory, config, *, clock=now_ms):
        self.clock = clock
        self.config = config
        self.db = factory
        self.stop = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="local-source")
        with writing(factory) as db:
            for task in db.scalars(select(SyncRun).where(SyncRun.state.in_(sources.ACTIVE))):
                row = owned(db, Source, task.owner_id, task.source_id)
                restore_slot(task, row)
                if row.kind in daily.KINDS and row.collection_schedule is None:
                    row.last_attempt = None
                task.state = task.reason = "interrupted"
                task.finished_at = self.clock()
                log(db, task.owner_id, "sync", "interrupted", task.id)
        self.publish()
        self.thread = threading.Thread(target=self.loop, name="source-check", daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join()
        self.pool.shutdown(wait=True)

    def queue(self, owner, key, version, *, automatic=False):
        with writing(self.db) as db:
            result = self.prepare(db, owner, key, version, automatic=automatic)
            kind = owned(db, Source, owner, key).kind
        if result:
            self.dispatch(owner, result, kind)
        return result

    def prepare(self, db, owner, key, version, *, automatic=False):
        """Reserve the job inside the transaction that granted access."""
        source = owned(db, Source, owner, key, version)
        if not source.enabled or (automatic and not source.automatic):
            raise AppError("paused", MESSAGES["paused"], 409)
        sources.check_project(db, owner, source.project_id)
        if db.scalar(
            select(SyncRun.id).where(
                SyncRun.owner_id == owner,
                SyncRun.source_id == key,
                SyncRun.state.in_(sources.ACTIVE),
            )
        ):
            raise AppError("already_syncing", "来源正在同步，请稍后查看。", 409)
        scheduled_for = None
        custom = source.collection_schedule is not None
        now = self.clock() if custom or source.kind in daily.KINDS else now_ms()
        if automatic:
            if custom:
                try:
                    plan = parse_plan(source.collection_schedule)
                except ValidationError:
                    raise AppError(
                        "invalid_schedule", "该来源收集频率异常，请重新设置。", 409
                    ) from None
                scheduled_for, source.next_collection_at = reserve_slot(
                    plan, source.next_collection_at, now
                )
                if scheduled_for is None:
                    return None
            elif source.kind in daily.KINDS:
                if not daily.due(source, now):
                    return None
            elif source.last_attempt and source.last_attempt > now - AUTO_INTERVAL:
                return None
        if (
            self.stop.is_set()
            or db.scalar(
                select(func.count()).select_from(SyncRun).where(SyncRun.state.in_(sources.ACTIVE))
            )
            >= 32
        ):
            raise AppError("busy", "当前同步较多，请稍后再试。", 503)
        source.last_attempt = now
        task = SyncRun(
            owner_id=owner,
            source_id=key,
            source_version=source.version,
            created_at=now,
            scheduled_for=scheduled_for,
        )
        db.add(task)
        db.flush()
        result = sources.run_view(task)
        log(db, owner, "sync", "automatic" if automatic else "manual", task.id)
        return result

    def dispatch(self, owner, result, kind):
        self.pool.submit(
            Collector(
                self.db,
                owner,
                result.id,
                self.stop,
                self.config,
                self.clock,
            ).run
        )

    def check_due(self):
        with self.db() as db:
            now = self.clock()
            due = db.execute(
                select(Source.owner_id, Source.id, Source.version)
                .where(
                    Source.enabled.is_(True),
                    Source.automatic.is_(True),
                    Source.collection_schedule.is_not(None),
                    Source.next_collection_at <= now,
                )
                .order_by(Source.next_collection_at, Source.id)
                .limit(32)
            ).all()
            due.extend(
                db.execute(
                    select(Source.owner_id, Source.id, Source.version)
                    .where(
                        Source.enabled.is_(True),
                        Source.automatic.is_(True),
                        Source.collection_schedule.is_(None),
                        Source.kind.not_in(daily.KINDS),
                        (Source.last_attempt.is_(None))
                        | (Source.last_attempt <= now_ms() - AUTO_INTERVAL),
                    )
                    .order_by(Source.last_attempt)
                    .limit(32)
                ).all()
            )
            due.extend(
                (s.owner_id, s.id, s.version)
                for s in db.scalars(
                    select(Source).where(
                        Source.enabled.is_(True),
                        Source.automatic.is_(True),
                        Source.collection_schedule.is_(None),
                        Source.kind.in_(daily.KINDS),
                    )
                )
                if daily.due(s, now)
            )
        for owner, key, version in due:
            if self.stop.is_set():
                break
            try:
                self.queue(owner, key, version, automatic=True)
            except AppError:
                continue

    def publish(self):
        return briefs.publish_due(self.db, OWNER, self.clock())

    def loop(self):
        while not self.stop.wait(15):
            try:
                self.publish()
            except Exception:
                # A failed transaction leaves its durable due time visible for retry.
                pass
            try:
                self.check_due()
            except Exception:
                # A transient local database error must not kill future checks or leak document text.
                continue
