"""Information organizer. Read scoped material, reason once, check each citation, then publish.

No raw prompts from clients. No copies of research text in the queue. Only the existing
ChatGPT subscription transport is reachable, and only after an expiring, exact preview.
"""

import json
import re
import time
from pathlib import Path

import httpx
from sqlalchemy import select, update

from app.core.config import secret_in
from app.core.errors import AppError, conflict
from app.models.insights import Article
from app.models.library import Entry, now_ms, uid
from app.models.organizer import OrganizerItem, OrganizerRun
from app.repositories.audit import log
from app.repositories.owned import owned, writing
from app.schemas.contracts import Fault, Material, State, Usage
from app.schemas.organizer import Note, Notes, RunView, Selection
from app.services import library, news, quality
from app.services.agent import ERRORS, PREVIEW_TTL_MS, unique_keys
from app.services.permissions import UNSAFE, sanitize
from app.services.phones import snapshot
from app.services.research import INJECTION, Message, digest, usable_answer
from app.tools import providers
from app.tools.accounts import probe
from app.tools.documents import private_text, protect_credentials

VERSION = "organizer.v1"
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
}


def stamp(row):
    if isinstance(row, Article):
        return digest(
            "article", row.kind, row.title, row.url, row.excerpt, row.facts, row.topic, row.version
        )
    values = library.effective(row)
    return digest("research", values["title"], values["body"], values["category"], row.published_at)


def article_material(row: Article) -> str:
    """An untyped lead often carries its subject only in the headline.
    Never export the broken trailing clause of a length-limited daily excerpt.
    """
    title, body = row.title.strip(), row.excerpt.strip()
    heading = title + " " if row.kind == "lead" and title not in body else ""
    limit = 400 - len(heading)
    if body.endswith("…") or len(body) > limit:
        ends = [m.end() for m in re.finditer(r"[。！？]|[.!?](?=\s|$)", body[:limit])]
        if not ends:
            raise AppError("partial_item", "这条摘录没有完整句子，暂不发送。", 422)
        body = body[: ends[-1]]
    return (heading + body).strip()


def checked_source(db, owner, pick, position, cfg):
    """Build a reproducible outbound excerpt. No path, URL, thread, project name or account metadata."""
    if pick.source == "article":
        row = owned(db, Article, owner, pick.id, pick.version)
        if not db.scalar(
            select(Article.id).where(
                Article.owner_id == owner, Article.id == row.id, news.active_article(owner)
            )
        ):
            raise conflict()
        category, ref, text = "public", "N", article_material(row)
        title = row.title
    else:
        row = owned(db, Entry, owner, pick.id, pick.version)
        data = library.effective(row)
        title, text = data["title"], data["body"]
        if (
            row.category != "question"
            or data["category"] != "question"
            or (row.missing and not row.edits.get("body"))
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
        or secret_in(text, cfg.invite, cfg.api_key)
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
            or secret_in(body, cfg.api_key, cfg.invite)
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
    for row in rows:
        pick = Selection(
            source="article" if row.article_id else "research",
            id=row.article_id or row.entry_id,
            version=row.source_version,
        )
        material, fingerprint = checked_source(db, run.owner_id, pick, row.position, cfg)
        if row.fingerprint != fingerprint:
            raise conflict()
        materials.append(material)
    return rows, materials


def current_notes(db, owner, records):
    """Resolve in bulk before ranking. An obsolete note must not survive a correction."""
    if not records:
        return {}
    result = {}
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
                OrganizerRun.prompt == VERSION,
                (OrganizerItem.article_id.in_(part) | OrganizerItem.entry_id.in_(part)),
                OrganizerItem.note.is_not(None),
            )
            .order_by(OrganizerRun.finished_at.desc(), OrganizerRun.id)
        )
        for item, model in db.execute(query):
            key = item.article_id or item.entry_id
            if key in result or item.fingerprint != stamp(records[key]):
                continue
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

    def view(self, db, run, cfg):
        code, notes, materials = run.error, None, []
        try:
            rows, materials = rebuild(db, run, cfg)
            if run.state == State.DONE:
                notes = Notes(items=[Note.model_validate(item.note) for item in rows])
        except (AppError, ValueError):
            code = "source_changed"
        if run.state == State.WAITING and (
            now_ms() - run.created_at > PREVIEW_TTL_MS
            or run.config_revision != cfg.public.revision
            or run.prompt != VERSION
        ):
            code = "stale_preview"
        return RunView(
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

    def get(self, owner, key):
        with snapshot(self.db) as db:
            return self.view(db, owned(db, OrganizerRun, owner, key), self.config.read())

    def preview(self, owner, data):
        cfg = self.config.read()
        with snapshot(self.db) as db:
            original = [checked_source(db, owner, item, i, cfg) for i, item in enumerate(data.items, 1)]
            batch = digest(
                VERSION,
                sorted(
                    (p.source, p.id, p.version, f)
                    for p, (_, f) in zip(data.items, original, strict=True)
                ),
            )
            cached = self.cached(db, owner, batch, cfg)
            if cached:
                return cached
        # Account discovery only, never a model invocation. No DeepSeek or API route.
        account = self.agent.accounts.current
        status = account.chatgpt if account else probe("chatgpt")
        model = cfg.public.chatgpt_model or status.model or ""
        ready = status.state == "available" and status.authenticated and bool(model)
        with writing(self.db) as db:
            cached = self.cached(db, owner, batch, cfg)
            if cached:
                return cached
            run = OrganizerRun(
                owner_id=owner,
                batch=batch,
                model=model,
                prompt=VERSION,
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
                if checked_source(db, owner, pick, i, cfg)[1] != fp:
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

    def cached(self, db, owner, batch, cfg):
        run = db.scalar(
            select(OrganizerRun)
            .where(
                OrganizerRun.owner_id == owner,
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

    def confirm(self, owner, key, consent):
        if not self.agent.busy.acquire(blocking=False):
            raise AppError("busy", "已有整理任务进行中，请稍后再确认。", 409)
        try:
            with writing(self.db) as db:
                run = owned(db, OrganizerRun, owner, key)
                cfg = self.config.read()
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
                self.agent.pool.submit(self.run, owner, key)
            except Exception:
                self.finish(owner, key, Usage(), None, "internal")
                raise AppError("unavailable", "整理服务暂不可用，已保留摘录。", 503) from None
            return view
        except Exception:
            self.agent.busy.release()
            raise

    def run(self, owner, key):
        started = time.monotonic()
        usage, notes, code = Usage(), None, ""
        try:
            try:
                cfg = self.config.read()
                with protect_credentials(cfg), writing(self.db) as db:
                    row = owned(db, OrganizerRun, owner, key)
                    if (
                        row.state != State.QUEUED
                        or not row.approved_at
                        or row.config_revision != cfg.public.revision
                        or row.prompt != VERSION
                    ):
                        raise providers.ProviderError("changed")
                    _, materials = rebuild(db, row, cfg)
                    request = providers.SubscriptionBatch(row.model, materials)
                    row.state = State.RUNNING
                reply = providers.chatgpt(request, cfg, usage, instruction=PROMPT, output_schema=OUTPUT)
                usage = Usage.model_validate(reply.usage.model_dump())
                notes = parse_notes(reply.text, materials, cfg)
                usage.structure = "valid"
                if usage.request_id and secret_in(usage.request_id, cfg.api_key, cfg.invite):
                    usage.request_id = None
            except AppError:
                code = "source_changed"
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
