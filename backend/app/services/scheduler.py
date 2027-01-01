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
from app.services import app_profiles, briefs, intake, library, projects, sources
from app.services.collection import reserve_slot
from app.services.ingest_resume import FolderRetries
from app.services.research import digest, pair, select_records
from app.tools import conversations, daily, daily_progress, histories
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
REPORT_PAGE = 100
RESEARCH_PAGE = 2000
# "next" counts accepted questions, not raw rows. Bump this when filtering
# or ordering changes. Finished signatures are deliberately independent.
# v3 preserves literal Unicode separators in JSONL and rejects unfinished text blocks.
# v4 groups conflicting prompts in one request, changing subsequent question offsets.
# v5 groups message IDs without a request. Conflicts can shrink a group and dated revisions grow it.
# v6 skips coordination and agent mail. v7 recognizes technical questions
# beginning with an operation and substantive answers after receipts.
# v8 distinguishes approval dialogs from questions and competing answers.
# v9 excludes approval assessment envelopes before resolving turns.
# Retry unfinished v5–v8 offsets with the parser that originally counted them.
RESEARCH_CURSOR_VERSION = 9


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
    if (
        task.state not in sources.ACTIVE
        or not source.enabled
        or source.version != task.source_version
        or not app_profiles.current_grant(db, source)
    ):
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
        self.retries = None
        self.selection = None

    @property
    def window(self):
        return self.selection.window if self.selection is not None else None

    def scope(self, db):
        task, source = require_active(db, self.owner, self.key)
        return task, intake.scoped(db, task, source)

    def failed_file(self):
        # Keep the issue on the run, not on an unrelated sibling's successful checkpoint.
        self.gaps.clear()
        # Make progress durable even if the process dies before the next successful read.
        with writing(self.db) as db:
            task, grant = self.scope(db)
            self.retries.defer(grant)
            intake.persist(task, grant, self.window)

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

    def commit_page(self, key, sig, changes, *, final=True):
        # run() writes the in-memory counters again when closing the job. Preserve the
        # last counts if either the flush or the transaction commit is interrupted.
        before = self.stats.model_copy(deep=True)
        window = self.window.model_copy() if self.window is not None else None
        try:
            with writing(self.db) as db:
                self.checkpoint(db, key, sig, changes, final=final)
        except Exception:
            self.stats = before
            if window is not None:
                self.selection.window = window
            raise

    def checkpoint(self, db, key, sig, changes, *, final=True):
        task, source = self.scope(db)
        # Insert the material, update the counters and save the cursor atomically.
        outcomes = changes(db, source)
        gaps = dict(source.checkpoint.get("gaps", {}))
        if self.gaps:
            gaps[key] = self.gaps.copy()
        else:
            gaps.pop(key, None)
        # Paged readers know their earliest uncommitted offset only after saving.
        mark = sig() if callable(sig) else sig
        source.checkpoint = {**source.checkpoint, key: mark, "gaps": gaps}
        for code in outcomes:
            setattr(self.stats, code, getattr(self.stats, code) + 1)
        if final:
            self.stats.checked += 1
        task.stats = self.stats.model_dump()
        intake.persist(task, source, self.window)
        db.flush()

    @staticmethod
    def research_checkpoint(source):
        # Older collectors saved a full signature even when truncating the
        # source. Retry only those gaps once, leaving unrelated grants alone.
        marks = dict(source.checkpoint)
        basis = {}
        for key, mark in list(marks.items()):
            if isinstance(mark, dict) and "basis" in mark:
                basis[key] = mark["basis"]
                if "reviewed" in mark:
                    marks[key] = mark["reviewed"]
        for key, reasons in marks.get("gaps", {}).items():
            if "incomplete" not in reasons:
                continue
            mark = source.checkpoint.get(key)
            if isinstance(mark, str):
                marks.pop(key)
                basis[key] = mark
            elif isinstance(mark, dict) and "reviewed" in mark:
                marks[key] = mark["reviewed"]
        marks["qa_basis"] = basis
        return marks

    def research_pages(self, source, key, sig, messages, kind, filename=""):
        cursor = source.checkpoint.get(key)
        resume = 0
        parser_version = RESEARCH_CURSOR_VERSION
        if (
            isinstance(cursor, dict)
            and cursor.get("qa") in (5, 6, 7, 8, RESEARCH_CURSOR_VERSION)
            and cursor.get("signature") == sig
            and cursor.get("grant") == source.version
        ):
            resume = cursor["next"]
            parser_version = cursor["qa"]
            if resume and "unknown_pair" in source.checkpoint.get("gaps", {}).get(key, ()):
                self.issue("unknown_pair")

        def ambiguous(entry):
            # A conflict with an earlier batch cannot be detected by pair()
            # alone. Count the question once and persist the same gap.
            self.issue("unknown_pair")
            if not entry.missing:
                self.stats.missing += 1

        # Rebuild pairing context from the same snapshot on retry. Only the
        # committed offset is persisted, never a transcript or a pending text.
        context = {}
        position = 0
        stream = isinstance(messages, conversations.ResearchPages)
        basis = messages.basis if stream else 0
        for rows in messages.pages if stream else (messages,):
            self.active(force=True)
            found, filtered, unmatched = pair(
                rows,
                kind,
                state=context,
                issue=self.issue,
                legacy_cursor=parser_version == 5,
                previous_intent=parser_version < 7,
                legacy_approvals=parser_version < 8,
                legacy_assessments=parser_version < 9,
                cursor_rows=True,
            )
            self.stats.filtered += filtered
            if unmatched:
                self.issue("unknown_pair")
            start = max(0, resume - position)
            for i in range(start, len(found), RESEARCH_PAGE):
                self.active(force=True)
                page = found[i : i + RESEARCH_PAGE]
                mark = {
                    "qa": parser_version,
                    "signature": sig,
                    "grant": source.version,
                    "next": position + i + len(page),
                }

                if basis:
                    mark["basis"] = basis

                def collect(db, grant, slots=page):
                    # Checkpoints count original parser slots, including hidden
                    # ones. Only the selected records may reach the library.
                    records = self.selection.questions(select_records(slots))
                    self.stats.filtered += len(slots) - len(records)
                    self.stats.missing += sum(1 for row in records if row.missing)
                    return [
                        library.put_research(
                            db, self.owner, grant, entry, filename=filename, on_ambiguous=ambiguous
                        )
                        for entry in records
                    ]

                self.commit_page(key, mark, collect, final=False)
            position += len(found)
        if position < resume:
            raise ReadIssue("changed")
        self.active(force=True)
        final = {"reviewed": sig} if "incomplete" in self.gaps else sig
        if basis:
            final = {"reviewed": sig, "basis": basis}

        def finish(db, grant):
            if (
                not self.window
                and stream
                and messages.folders
                and grant.kind in ("orca_export", "grok_export")
            ):
                projects.inventory_candidates(db, grant, messages.folders)
            return []

        self.commit_page(key, final, finish)
        self.gaps.clear()

    def chats(self, source, path):
        kind = source.kind.split("_")[0]
        batches = (
            histories.batches if source.kind in sources.APP_HISTORY else conversations.chat_batches
        )
        for key, sig, messages in batches(
            source.kind, path, self.research_checkpoint(source), self.issue, self.active
        ):
            self.research_pages(source, key, sig, messages, kind)

    def files(self, source, path, project_name):
        ai = source.kind in sources.AI_FILES
        reports = source.kind == "reports" or ai
        marks = self.research_checkpoint(source) if ai else source.checkpoint
        files = [path] if source.kind in ("progress_file", "ai_file") else direct_files(path)
        if self.retries:
            files = self.retries.paths(files, self.active)
        spent = 0
        visits = 0
        for item in files:
            self.active(force=True)
            self.gaps.clear()
            attempted = False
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
                if marks.get(key) == sig:
                    # A retained, unchanged export is still a valid part of this selected folder.
                    if ai:
                        self.unchanged_export = True
                    continue
                if visits >= MAX_FILES or spent >= 40 * 1024 * 1024:
                    raise ReadIssue("scan_limit")
                visits += 1
                attempted = True
                transcript = ai and item.suffix.lower() in AI_EXPORTS
                if not transcript and reports and not self.selection.contains(stamp):
                    self.commit_page(key, sig, lambda db, grant: ["filtered"])
                    continue
                data = read_bytes(
                    item, conversations.MAX_CACHE if transcript else MAX_BYTES if reports else 64 * 1024
                )
                spent += len(data)
                if conversations.signature(item)[0] != sig:
                    raise ReadIssue("changed")
                if transcript:
                    try:
                        messages = export_messages(
                            data, item, key, stamp, self.issue, active=self.active
                        )
                    except ReadIssue as exc:
                        if exc.code != "scan_limit" or not self.retries:
                            raise
                        # The parser also calls active(). A real deadline still ends this job.
                        self.active(force=True)
                        raise ReadIssue("too_large") from None
                    self.research_pages(source, key, sig, messages, "ai", name)
                    continue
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
                self.commit_page(key, sig, save)
            except ReadIssue as exc:
                if exc.code == "scan_limit" and attempted and self.retries:
                    self.retries.defer()
                if exc.code in ("scan_limit", "paused", "interrupted"):
                    raise
                self.issue(exc.code)
            except OSError:
                self.issue("unreadable")
            else:
                continue
            if attempted and self.retries:
                self.failed_file()

    def report_pages(self, source, key, sig, docs, now):
        start, end = daily.active_window(source, now)
        since = source.checkpoint.get("daily_since", daily.day(source.created_at))
        previous = source.checkpoint.get("daily_received", "")
        cursor = source.checkpoint.get(key)
        next_new = 0
        future = False
        retry = 0
        # An unfinished file has a cursor rather than the signature string checked by
        # the source adapter. A changed file or grant invalidates the saved position.
        if (
            isinstance(cursor, dict)
            and cursor.get("signature") == sig
            and cursor.get("grant") == source.version
        ):
            next_new = cursor["next"]
            retry = int(cursor.get("retry", "0"), 16)
            future = cursor["future"]
            start, previous = cursor["start"], cursor["previous"]
        # A full receipt table can block isolated items while later deliveries
        # release space. Revisit only those holes, not already committed pages.
        positions = [i for i in range(retry.bit_length()) if retry & (1 << i)]
        positions.extend(range(next_new, len(docs)))
        offset = 0

        def mark():
            if next_new == len(docs) and not retry:
                return "" if future else sig
            return {
                "signature": sig,
                "grant": source.version,
                "next": next_new,
                "retry": format(retry, "x"),
                "future": future,
                "start": start,
                "previous": previous,
            }

        while True:
            self.active(force=True)
            stop = min(offset + REPORT_PAGE, len(positions))
            final = stop == len(positions)
            page = []
            for pos in positions[offset:stop]:
                if retry:
                    retry &= ~(1 << pos)
                next_new = max(next_new, pos + 1)
                doc = docs[pos]
                date = daily.day(doc.at)
                if not self.selection.contains(doc.at):
                    self.stats.filtered += 1
                elif date > end or doc.at > now + 300_000:
                    future = True
                elif not self.window and date < since:
                    self.stats.filtered += 1
                elif not daily.parts(doc.text, doc.at, now):
                    self.issue("daily_format")
                else:
                    late = not self.window and (date < start or (date < end and date <= previous))
                    page.append((doc, date, late, pos))

            def save(db, grant, items=page, last=final, has_future=future):
                nonlocal retry
                outcomes = []
                checkpoint = grant.checkpoint
                groups = checkpoint.get("daily_progress", {})
                # Give outstanding deliveries a chance to finish before opening new
                # groups. A stable sort retains the order of corrections in each group.
                if len(groups) + len(items) > daily_progress.MAX_GROUPS:
                    items = sorted(items, key=lambda row: row[0].group not in groups)
                for item, date, late, pos in items:
                    if late and not daily_progress.allows_late(checkpoint, item, date):
                        outcomes.append("filtered")
                        continue
                    try:
                        received = daily_progress.record(checkpoint, item, date)
                    except ReadIssue as exc:
                        if exc.code != "scan_limit":
                            raise
                        # Keep the page replayable without rolling back valid siblings
                        # or blocking completions which arrive on later pages.
                        retry |= 1 << pos
                        self.issue(exc.code)
                        continue
                    try:
                        outcome = library.put_daily(db, self.owner, grant, item, now)
                    except ReadIssue as exc:
                        if exc.code != "ambiguous_report":
                            raise
                        # Matching fails before any writes. Keep just this slot open.
                        # Do not mark it received or skip valid siblings in this export.
                        retry |= 1 << pos
                        self.issue(exc.code)
                        continue
                    outcomes.append(outcome)
                    if outcome in ("added", "updated", "duplicates"):
                        checkpoint = received
                    checkpoint = {
                        **checkpoint,
                        "daily_received": max(checkpoint.get("daily_received", ""), date),
                    }
                grant.checkpoint = checkpoint
                if last and self.retries and (has_future or retry):
                    self.retries.defer(grant)
                return outcomes

            self.commit_page(key, mark, save, final=final)
            if final:
                self.gaps.clear()
                return
            offset = stop

    def reports(self, source, path):
        now = self.window.as_of if self.window else self.clock()
        if source.kind == "grok_daily":
            batches = (
                (key, sig, daily.deliveries(messages, self.issue, as_of=now if self.window else None))
                for key, sig, messages in conversations.chat_batches(
                    "grok", path, source.checkpoint, self.issue, self.active, require_message_time=True
                )
            )
        else:
            batches = daily.files(source, path, self.issue, self.active, retries=self.retries)
        for key, sig, docs in batches:
            try:
                self.report_pages(source, key, sig, docs, now)
            except ReadIssue as exc:
                if exc.code == "scan_limit" and self.retries:
                    self.retries.defer()
                raise
        with self.db() as db:
            _, grant = self.scope(db)
            if daily_progress.pending(grant.checkpoint, daily.day(now)):
                self.stats.missing = daily_progress.missing_count(grant.checkpoint, daily.day(now))
                if "incomplete" not in self.stats.issues:
                    self.stats.issues.append("incomplete")
            if self.window:
                return
            expected = (
                daily.day(now) if grant.collection_schedule is not None else daily.expected_day(now)
            )
            if grant.checkpoint.get("daily_received", "") < expected:
                self.stats.issues.append("daily_missing")

    def collect(self):
        with writing(self.db) as db:
            task, source = require_active(db, self.owner, self.key)
            self.selection = intake.Selection(task, source)
            source = intake.scoped(db, task, source)
            # Old native daily cursors counted image metadata as a broken conversation
            # and skipped direct deliveries. Re-evaluate files once, keeping the grant window.
            if (
                not self.window
                and source.kind == "grok_daily"
                and "native_daily_version" not in source.checkpoint
            ):
                source.checkpoint = {
                    **{
                        key: value
                        for key, value in source.checkpoint.items()
                        if key.startswith("daily_") or key == intake.AFTER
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
        if source.kind in ("reports", "ai_folder", "grok_folder"):
            self.retries = FolderRetries(source, self.failed_file)
        if source.kind in daily.KINDS:
            self.reports(source, path)
        elif source.kind in ("reports", "progress_file", "progress_drop", *sources.AI_FILES):
            self.files(source, path, project_name)
        else:
            self.chats(source, path)
        with self.db() as db:
            _, grant = self.scope(db)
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
            elif self.retries and status != "paused":
                grant = intake.scoped(db, task, grant)
                self.retries.store(grant)
                intake.persist(task, grant, self.window)
            task.state = status
            task.finished_at = self.clock()
            task.reason = error or (stats.issues[0] if stats.issues else "")
            task.stats = stats.model_dump()
            if task.intake_window is not None:
                if status in ("done", "paused"):
                    task.intake_cursor = None
                if self.window is not None:
                    task.intake_window = self.window.model_dump(mode="json")
            elif status == "done":
                grant.last_success = task.finished_at
            elif status == "interrupted":
                restore_slot(task, grant)
            log(db, self.owner, "sync", status, task.id)


class Scheduler:
    def __init__(self, factory, config, *, clock=now_ms, projects_due=None):
        self.projects_due = projects_due
        self.clock = clock
        self.config = config
        self.db = factory
        self.stop = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="local-source")
        with writing(factory) as db:
            for task in db.scalars(select(SyncRun).where(SyncRun.state.in_(sources.ACTIVE))):
                row = owned(db, Source, task.owner_id, task.source_id)
                restore_slot(task, row)
                if (
                    task.intake_window is None
                    and row.kind in daily.KINDS
                    and row.collection_schedule is None
                ):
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

    def queue(self, owner, key, version, *, automatic=False, window=None):
        with writing(self.db) as db:
            result = self.prepare(db, owner, key, version, automatic=automatic, window=window)
            kind = owned(db, Source, owner, key).kind
        if result:
            self.dispatch(owner, result, kind)
        return result

    def prepare(
        self, db, owner, key, version, *, automatic=False, window=None, as_of=None, first=False
    ):
        """Reserve the job inside the transaction that granted access."""
        source = owned(db, Source, owner, key, version)
        if (
            not source.enabled
            or (automatic and not source.automatic)
            or not app_profiles.current_grant(db, source)
        ):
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
        if window is not None and automatic:
            raise AppError("invalid_schedule", "按日期收录须由本人单次确认。", 422)
        if window is not None:
            now = self.clock() if as_of is None else as_of
        else:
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
        receipt = cursor = None
        if window is not None:
            receipt, cursor = intake.reserve(db, source, window, now, first=first)
        else:
            source.last_attempt = now
        task = SyncRun(
            intake_window=receipt.model_dump(mode="json") if receipt else None,
            intake_cursor=cursor,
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
            if self.projects_due:
                try:
                    self.projects_due(self.stop)
                except Exception:
                    # A concurrent revoke, stale version or disk error must not stop source checks.
                    pass
            try:
                self.check_due()
            except Exception:
                # A transient local database error must not kill future checks or leak document text.
                continue
