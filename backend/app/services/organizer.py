"""Information organizer. Read scoped material, reason once, check each citation, then publish.

No raw prompts from clients. No copies of research text in the queue. Only the existing
ChatGPT subscription transport is reachable, and only after an expiring, exact preview.
"""

import json
import re
import time
from pathlib import Path

import httpx
from sqlalchemy import literal_column, select, update

from app.core.config import secret_in
from app.core.errors import AppError, conflict
from app.models.insights import Article
from app.models.library import Entry, now_ms, uid
from app.models.organizer import OrganizerItem, OrganizerRun
from app.repositories import sessions
from app.repositories.audit import log
from app.repositories.owned import owned, snapshot, writing
from app.schemas.contracts import Fault, Material, State, Usage
from app.schemas.organizer import DailyPreview, DailyRun, DailySource, Note, Notes, RunView, Selection
from app.services import library, news, quality
from app.services.agent import ERRORS, expired, require_current, unique_keys
from app.services.permissions import UNSAFE, sanitize
from app.services.research import INJECTION, Message, digest, usable_answer
from app.services.research_permissions import permission_turn
from app.tools import providers
from app.tools.accounts import guard_dispatch, probe
from app.tools.documents import private_text, protect_credentials

VERSION = "organizer.v1"
# Same instructions, distinct authorization domain. Older batches may contain
# private answers and must never be reopened or submitted from the daily reader.
DAILY_VERSION = VERSION + ".daily"
PROMPT = (Path(__file__).parent / "prompts" / f"{VERSION}.txt").read_text("utf-8")
OUTPUT = {
    "type": "object",
    "required": ["items"],
    "additionalProperties": False,
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": list(Note.model_fields),
                "properties": {key: {"type": "string"} for key in Note.model_fields},
            },
        }
    },
}
NUMBERS = re.compile(r"\d+(?:\.\d+)*(?:[%％])?")
PRIVATE = re.compile(
    r"身份证|家庭住址|姓名[：:]|客户名|联系人|联系电话|手机号|邮箱|公司内部|仅限内部|保密|机密|不外传"
    r"|(?:住在|居住于|微信号|工号|订单号|银行卡号|患者|病历|收货人|客户编号)"
    r"|(?:[a-z]:\\|[\\/]\w+[\\/])|(?:[A-Z0-9._%+-]+@[A-Z0-9.-]+)|[\u200b-\u200f\u202a-\u202e\ufeff]",
    re.I,
)
MESSAGES = {
    **ERRORS,
    "source_changed": "出处已更新或移除，旧的整理结果不再使用。",
    "stale_preview": "预览已过期或配置已变化，请重新选择材料。",
    "check_required": "暂时无法核实可用订阅，已保留本机摘录。不会调用按量服务。",
    "login_required": "确认时的本机会话已结束，未自动重发。",
}


def scoped_run(db, owner, key, daily):
    run = owned(db, OrganizerRun, owner, key)
    if (run.prompt == DAILY_VERSION) != daily:
        raise AppError("not_found", "找不到这条整理记录。", 404)
    return run


def require_session(db, owner, session, cfg):
    if sessions.active_owner(db, session, cfg.invite) != owner:
        raise AppError("login_required", MESSAGES["login_required"], 401)


def stamp(row):
    if isinstance(row, Article):
        kind, topic = news.attribution(row)
        return digest("article", kind, row.title, row.url, row.excerpt, row.facts, topic, row.version)
    values = library.effective(row)
    return digest("research", values["title"], values["body"], values["category"], row.published_at)


def article_material(row: Article) -> str:
    """An untyped lead often carries its subject only in the headline.
    Never export the broken trailing clause of a length-limited daily excerpt.
    """
    if row.reviewed and news.story_key(row) != row.fingerprint:
        # Neither a superseded public excerpt nor the owner's replacement facts
        # can serve as a current public source.
        raise AppError("source_changed", "已核对的内容仅在本机查看，原摘录不再用于整理。", 409)
    title, body = row.title.strip(), row.excerpt.strip()
    kind, _ = news.attribution(row)
    heading = title + " " if kind == "lead" and title not in body else ""
    limit = 400 - len(heading)
    if body.endswith("…") or len(body) > limit:
        ends = [m.end() for m in re.finditer(r"[。！？]|[.!?](?=\s|$)", body[:limit])]
        if not ends:
            raise AppError("partial_item", "这条摘录没有完整句子，暂不发送。", 422)
        body = body[: ends[-1]]
    return (heading + body).strip()


def checked_source(db, owner, pick, position, cfg, *, daily=False):
    """Build a reproducible outbound excerpt. No path, URL, thread, project name or account metadata."""
    if pick.source == "article":
        row = owned(db, Article, owner, pick.id, pick.version)
        if daily and row.reviewed:
            raise AppError("source_changed", "本人核对过的内容仅供本机阅读。", 409)
        if not news.supports_excerpt(db, owner, row):
            raise conflict()
        category, ref, text = "public", "N", article_material(row)
        title = row.title
    else:
        if daily:
            raise conflict()
        row = owned(db, Entry, owner, pick.id, pick.version)
        data = library.effective(row)
        title, text = data["title"], data["body"]
        if (
            row.category != "question"
            or data["category"] != "question"
            or (row.missing and not row.edits.get("body"))
            or permission_turn(title)
            or not usable_answer(Message("", "", "assistant", text, 0, 0))[0]
        ):
            raise AppError("no_answer", "只可选择有可靠回答的研究问答。", 422)
        category, ref = "research", "R"
        # A long or potentially identifying answer is not a safe short excerpt.
        # The user can prepare a short redacted answer in the library first.
    text = " ".join(text.split())
    if (
        not text
        or len(text) > 400
        or private_text(text)
        or secret_in(text, *cfg.secrets)
        or INJECTION.search(text)
        or quality.noise(title)
        or quality.noise(text)
        or PRIVATE.search(text)
        or sanitize(text, set()) != text
        or "\x60\x60\x60" in text
    ):
        raise AppError("unsafe_excerpt", "请先去除敏感信息、链接、操作指令或过长的原文。", 422)
    return Material(ref=f"{ref}{position}", category=category, text=text), stamp(row)


def parse_notes(raw, materials, cfg):
    """One grounded item per input. The model cannot mint a new reference or numerical claim."""
    if not isinstance(raw, str) or len(raw) > 32_768:
        raise ValueError("invalid size")
    text = raw.lstrip("\ufeff").strip()
    fence = re.fullmatch(r"\x60{3}(?:json)?\s*(\{.*\})\s*\x60{3}", text, re.S | re.I)
    result = Notes.model_validate(
        json.loads(fence[1] if fence else text, object_pairs_hook=unique_keys)
    )
    lookup = {item.ref: item for item in result.items}
    if len(lookup) != len(result.items) or set(lookup) != {m.ref for m in materials}:
        raise ValueError("invalid reference set")
    ordered = []
    for m in materials:
        note = lookup[m.ref]
        fields = [note.theme, note.headline, note.summary, note.why, note.check, note.quote]
        body = " ".join(fields)
        if (
            note.quote not in m.text
            or len(note.quote) < min(len(m.text), 4)
            or UNSAFE.search(body)
            or private_text(body)
            or PRIVATE.search(body)
            or INJECTION.search(body)
            or secret_in(body, *cfg.secrets)
            or any("\n" in f or "\r" in f for f in fields)
            or set(NUMBERS.findall(body)) - set(NUMBERS.findall(m.text))
            or (m.category == "research" and note.lens not in ("research", "lead", "noise"))
            or (m.category == "public" and note.lens == "research")
        ):
            raise ValueError("unsafe or ungrounded")
        ordered.append(note)
    return Notes(items=ordered)


def rows_for(db, run):
    rows = list(
        db.scalars(
            select(OrganizerItem)
            .where(OrganizerItem.owner_id == run.owner_id, OrganizerItem.run_id == run.id)
            .order_by(OrganizerItem.position)
        )
    )
    if len(rows) != run.size:
        raise conflict()
    return rows


def rebuild(db, run, cfg):
    materials = []
    rows = rows_for(db, run)
    daily = run.prompt == DAILY_VERSION
    for position, row in enumerate(rows, 1):
        if daily and (not row.article_id or row.entry_id or row.position != position):
            raise conflict()
        pick = Selection(
            source="article" if row.article_id else "research",
            id=row.article_id or row.entry_id,
            version=row.source_version,
        )
        material, fingerprint = checked_source(db, run.owner_id, pick, row.position, cfg, daily=daily)
        if row.fingerprint != fingerprint:
            raise conflict()
        materials.append(material)
    if daily and run.batch != digest(
        DAILY_VERSION, [("article", r.article_id, r.source_version, r.fingerprint) for r in rows]
    ):
        raise conflict()
    return rows, materials


def current_notes(db, owner, records):
    """Resolve in bulk before ranking. An obsolete note must not survive a correction."""
    from sqlalchemy import func

    from app.models.insights import ArticleOrigin
    from app.models.library import Edition, Origin
    from app.models.tables import Audit

    if not records:
        return {}
    result = {}
    # Use the same strict proof as supports_excerpt, only for articles with notes.
    supported = (
        select(ArticleOrigin.id)
        .select_from(ArticleOrigin)
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .join(Article, Article.id == ArticleOrigin.article_id)
        .where(
            Article.id == OrganizerItem.article_id,
            Article.version == OrganizerItem.source_version,
            news.public_origin(owner, verify=True),
        )
        .exists()
    )
    # Use batches below the SQLite variable limit, even during large history imports.
    keys = list(records)
    for start in range(0, len(keys), 400):
        part = keys[start : start + 400]
        query = (
            select(OrganizerItem, OrganizerRun.model)
            .join(OrganizerRun, OrganizerRun.id == OrganizerItem.run_id)
            .where(
                OrganizerItem.owner_id == owner,
                OrganizerRun.owner_id == owner,
                OrganizerRun.state == State.DONE,
                OrganizerRun.prompt.in_((VERSION, DAILY_VERSION)),
                (OrganizerItem.article_id.in_(part) & supported) | OrganizerItem.entry_id.in_(part),
                OrganizerItem.note.is_not(None),
            )
            .order_by(
                OrganizerItem.source_version.desc(), OrganizerRun.finished_at.desc(), OrganizerRun.id
            )
        )
        pending = {}
        for item, model in db.execute(query):
            key = item.article_id or item.entry_id
            source = records[key]
            if key in result or key in pending or source.owner_id != owner:
                continue
            if isinstance(source, Article) != bool(item.article_id):
                continue
            if (
                isinstance(source, Article)
                and source.reviewed
                and news.story_key(source) != source.fingerprint
            ):
                continue
            if item.fingerprint != stamp(source):
                continue
            if item.source_version == source.version:
                result[key] = (Note.model_validate(item.note), model)
            elif item.entry_id and item.source_version < source.version:
                pending[key] = (item, model)

        if not pending:
            continue
        # Resolve by insertion order, including same-millisecond revisions.
        # A re-anchor changes the origin digest without writing an edition:
        # matching a shortened title and answer is not sufficient.
        position = literal_column("library_versions.rowid")
        latest = (
            select(Edition.entry_id, func.max(position).label("pos"))
            .where(Edition.owner_id == owner, Edition.entry_id.in_(pending), Edition.reason != "manual")
            .group_by(Edition.entry_id)
            .subquery()
        )
        # Each manual edition consumes one version. If enough follow the last
        # source change, that change must predate the note, even without logs.
        manual = (
            select(func.count())
            .select_from(Edition)
            .where(
                Edition.owner_id == owner,
                Edition.entry_id == latest.c.entry_id,
                Edition.reason == "manual",
                position > latest.c.pos,
            )
            .correlate(latest)
            .scalar_subquery()
        )
        same_origin = select(Origin.id).where(
            Origin.owner_id == owner,
            Origin.entry_id == Edition.entry_id,
            Origin.digest == Edition.digest,
        )
        original = (
            select(Edition.entry_id, Edition.reason, Edition.digest, manual)
            .join(latest, (position == latest.c.pos) & (Edition.entry_id == latest.c.entry_id))
            .where(Edition.owner_id == owner, same_origin.exists())
        )
        for key, reason, fingerprint, edits in db.execute(original):
            item, model = pending[key]
            source = records[key]
            if source.digest == fingerprint and (
                reason == "import" or item.source_version + edits >= source.version
            ):
                pending.pop(key)
                result[key] = (Note.model_validate(item.note), model)

        # A note made after a revision can still survive local edits/links.
        # A version-one note cannot postdate a revision. Each preview logs
        # once per run. LIMIT stops SQLite at the last required preview, even
        # when a cursor would otherwise read ahead into unrelated old events.
        pending = {key: pair for key, pair in pending.items() if pair[0].source_version > 1}
        runs = {item.run_id for item, _ in pending.values()}
        if not runs:
            continue
        previews = (
            select(Audit.job_id, Audit.id)
            .where(
                Audit.owner_id == owner,
                Audit.action == "organizer",
                Audit.result == "preview",
                Audit.job_id.in_(runs),
            )
            .order_by(Audit.id.desc())
            .limit(len(runs))
        )
        starts = dict(db.execute(previews).all())
        if not starts:
            continue
        events = select(Audit.job_id, Audit.id).where(
            Audit.owner_id == owner,
            Audit.id > min(starts.values()),
            Audit.action.in_(("library_edit", "library_link")),
            Audit.job_id.in_(pending),
        )
        changes = {}
        for key, event_id in db.execute(events):
            start_id = starts.get(pending[key][0].run_id)
            if start_id is not None and event_id > start_id:
                changes[key] = changes.get(key, 0) + 1
        for key, (item, model) in pending.items():
            if (
                item.run_id in starts
                and item.source_version + changes.get(key, 0) == records[key].version
            ):
                result[key] = (Note.model_validate(item.note), model)
    return result


class InformationOrganizer:
    """Dedicated semantic task; shares only the existing one-at-a-time subscription executor."""

    def __init__(self, agent):
        self.agent = agent
        self.db = agent.db
        self.config = agent.config
        # The DB lock is exclusive to this service. Never replay a possibly delivered request.
        with writing(self.db) as db:
            db.execute(
                update(OrganizerRun)
                .where(OrganizerRun.state.in_([State.RUNNING, State.QUEUED]))
                .values(state=State.FALLBACK, error="interrupted", finished_at=now_ms())
            )

    def daily_ready(self, cfg, model):
        accounts = self.agent.accounts.current
        account = accounts.chatgpt if accounts else None
        return bool(
            account
            and account.provider == "chatgpt"
            and account.installed
            and account.authenticated
            and account.state == "available"
            and model
            and model == (cfg.public.chatgpt_model or account.model)
        )

    def view(self, db, run, cfg):
        code, notes, materials = run.error, None, []
        daily = run.prompt == DAILY_VERSION
        try:
            rows, materials = rebuild(db, run, cfg)
            if run.state == State.DONE:
                notes = Notes(items=[Note.model_validate(item.note) for item in rows])
        except (AppError, ValueError):
            code = "source_changed"
        if run.state == State.WAITING and (
            expired(run.created_at, now_ms())
            or run.config_revision != cfg.public.revision
            or run.prompt not in (VERSION, DAILY_VERSION)
        ):
            code = "stale_preview"
        if daily and not code and run.state == State.WAITING and not self.daily_ready(cfg, run.model):
            code = "check_required"
        result = RunView(
            id=run.id,
            state=State.FALLBACK if code else run.state,
            model=run.model,
            revision=run.revision,
            created_at=run.created_at,
            approved_at=run.approved_at,
            finished_at=run.finished_at,
            materials=materials,
            summary=notes,
            usage=Usage.model_validate(run.usage),
            error=Fault(code=code, message=MESSAGES[code]) if code else None,
            can_confirm=not code and run.state == State.WAITING,
        )
        if not daily:
            return result
        sources = []
        if materials:
            titles = dict(
                db.execute(
                    select(Article.id, Article.title).where(
                        Article.owner_id == run.owner_id, Article.id.in_([r.article_id for r in rows])
                    )
                ).all()
            )
            sources = [
                DailySource(
                    ref=m.ref,
                    source="article",
                    id=r.article_id,
                    version=r.source_version,
                    title=titles[r.article_id],
                )
                for r, m in zip(rows, materials, strict=True)
            ]
        return DailyRun(**result.model_dump(), sources=sources)

    def latest_daily(self, owner):
        with snapshot(self.db) as db:
            run = db.scalar(
                select(OrganizerRun)
                .where(OrganizerRun.owner_id == owner, OrganizerRun.prompt == DAILY_VERSION)
                .order_by(literal_column("organizer_runs.rowid").desc())
                .limit(1)
            )
            return self.view(db, run, self.config.read()) if run else None

    def get(self, owner, key, *, daily=False):
        with snapshot(self.db) as db:
            return self.view(db, scoped_run(db, owner, key, daily), self.config.read())

    def preview(self, owner, data):
        cfg = self.config.read()
        daily = isinstance(data, DailyPreview)
        prompt = DAILY_VERSION if daily else VERSION
        with snapshot(self.db) as db:
            original = [
                checked_source(db, owner, item, i, cfg, daily=daily)
                for i, item in enumerate(data.items, 1)
            ]
            picks = [
                (p.source, p.id, p.version, f) for p, (_, f) in zip(data.items, original, strict=True)
            ]
            batch = digest(prompt, picks if daily else sorted(picks))
            cached = self.cached(db, owner, batch, cfg, prompt)
            if cached:
                return cached
        # Daily preview stays local, including when no account has been checked.
        account = self.agent.accounts.current
        status = account.chatgpt if account else None
        if not daily and not status:
            status = probe("chatgpt")
        model = cfg.public.chatgpt_model or (status.model if status else "") or ""
        ready = (
            self.daily_ready(cfg, model)
            if daily
            else (status and status.state == "available" and status.authenticated and bool(model))
        )
        with writing(self.db) as db:
            cached = self.cached(db, owner, batch, cfg, prompt)
            if cached:
                return cached
            run = OrganizerRun(
                owner_id=owner,
                batch=batch,
                model=model,
                prompt=prompt,
                size=len(data.items),
                config_revision=cfg.public.revision,
                revision=uid(),
                state=State.WAITING if ready else State.FALLBACK,
                error="" if ready else "check_required",
                finished_at=None if ready else now_ms(),
            )
            db.add(run)
            db.flush()
            for i, (pick, (_, fp)) in enumerate(zip(data.items, original, strict=True), 1):
                if checked_source(db, owner, pick, i, cfg, daily=daily)[1] != fp:
                    raise conflict()
                db.add(
                    OrganizerItem(
                        owner_id=owner,
                        run_id=run.id,
                        position=i,
                        source_version=pick.version,
                        article_id=pick.id if pick.source == "article" else None,
                        entry_id=pick.id if pick.source == "research" else None,
                        fingerprint=fp,
                    )
                )
            log(db, owner, "organizer", "preview", run.id)
            db.flush()
            return self.view(db, run, cfg)

    def cached(self, db, owner, batch, cfg, prompt):
        run = db.scalar(
            select(OrganizerRun)
            .where(
                OrganizerRun.owner_id == owner,
                OrganizerRun.prompt == prompt,
                OrganizerRun.batch == batch,
                OrganizerRun.state != State.FALLBACK,
            )
            .order_by(OrganizerRun.created_at.desc())
            .limit(1)
        )
        if run:
            view = self.view(db, run, cfg)
            if not view.error:
                return view
        return None

    def confirm(self, owner, key, consent, *, daily=False, session=None):
        if not self.agent.busy.acquire(blocking=False):
            raise AppError("busy", "已有整理任务进行中，请稍后再确认。", 409)
        try:
            with writing(self.db) as db:
                run = scoped_run(db, owner, key, daily)
                cfg = self.config.read()
                if daily:
                    require_session(db, owner, session, cfg)
                if (
                    run.state != State.WAITING
                    or run.revision != consent.revision
                    or not self.view(db, run, cfg).can_confirm
                ):
                    raise conflict()
                run.state, run.approved_at = State.QUEUED, now_ms()
                log(db, owner, "organizer", "confirmed", run.id)
                view = self.view(db, run, cfg)
            try:
                self.agent.pool.submit(self.run, owner, key, daily, session)
            except Exception:
                self.finish(owner, key, Usage(), None, "internal")
                raise AppError("unavailable", "整理服务暂不可用，已保留摘录。", 503) from None
            return view
        except Exception:
            self.agent.busy.release()
            raise

    def run(self, owner, key, daily=False, session=None):
        started = time.monotonic()
        usage, notes, code = Usage(), None, ""
        try:
            try:
                cfg = self.config.read()
                with protect_credentials(cfg), writing(self.db) as db:
                    row = scoped_run(db, owner, key, daily)
                    if daily:
                        require_session(db, owner, session, cfg)
                        if not self.daily_ready(cfg, row.model):
                            raise providers.ProviderError("check_required")
                    if (
                        row.state != State.QUEUED
                        or not row.approved_at
                        or row.config_revision != cfg.public.revision
                        or row.prompt != (DAILY_VERSION if daily else VERSION)
                    ):
                        raise providers.ProviderError("changed")
                    _, materials = rebuild(db, row, cfg)
                    request = providers.SubscriptionBatch(row.model, materials)
                    row.state = State.RUNNING

                def recheck():
                    # The source may be edited or withdrawn while the client is starting.
                    with protect_credentials(cfg), snapshot(self.db) as current:
                        active = scoped_run(current, owner, key, daily)
                        if daily:
                            require_session(current, owner, session, cfg)
                            if not self.daily_ready(cfg, active.model):
                                raise providers.ProviderError("check_required")
                        if (
                            active.state != State.RUNNING
                            or rebuild(current, active, cfg)[1] != materials
                        ):
                            raise conflict()
                    require_current(self.config, row.config_revision, row.created_at)

                with guard_dispatch(recheck):
                    reply = providers.chatgpt(
                        request, cfg, usage, instruction=PROMPT, output_schema=OUTPUT
                    )
                usage = Usage.model_validate(reply.usage.model_dump())
                notes = parse_notes(reply.text, materials, cfg)
                usage.structure = "valid"
                if usage.request_id and secret_in(usage.request_id, *cfg.secrets):
                    usage.request_id = None
            except AppError as exc:
                code = "login_required" if exc.code == "login_required" else "source_changed"
            except providers.ProviderError as exc:
                code = exc.args[0] if exc.args and exc.args[0] in MESSAGES else "internal"
            except (TimeoutError, httpx.TimeoutException):
                code = "timeout"
            except (ValueError, KeyError, IndexError):
                usage.structure, code = "invalid", "invalid_response"
            except Exception:
                code = "internal"
            usage.elapsed_ms = round((time.monotonic() - started) * 1000)
            self.finish(owner, key, usage, notes, code)
        finally:
            self.agent.busy.release()

    def finish(self, owner, key, usage, notes, code):
        with writing(self.db) as db:
            run = owned(db, OrganizerRun, owner, key)
            if not code and notes:
                try:
                    cfg = self.config.read()
                    if cfg.public.revision != run.config_revision:
                        code = "changed"
                    else:
                        with protect_credentials(cfg):
                            rows, _ = rebuild(db, run, cfg)
                        for row, note in zip(rows, notes.items, strict=True):
                            row.note = note.model_dump()
                except AppError:
                    code = "source_changed"
                except Exception:
                    code = "internal"
            run.state = State.FALLBACK if code else State.DONE
            run.error, run.finished_at, run.usage = code, now_ms(), usage.model_dump()
            log(db, owner, "organizer", code or "done", run.id)
