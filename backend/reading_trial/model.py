"""Explicit, one-time dispatch. There is deliberately no outbound free-text parameter."""

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import httpx
from pydantic import Field
from sqlalchemy import select, update

from app.core.config import secret_in
from app.core.errors import AppError, conflict
from app.models.library import now_ms
from app.repositories.owned import owned, writing
from app.schemas.contracts import Confirmation, Material, Model, Provider, State, Usage
from app.services.agent import ERRORS, PREVIEW_TTL_MS, unique_keys
from app.services.organizer import NUMBERS, PRIVATE
from app.services.permissions import UNSAFE
from app.services.research import INJECTION, digest
from app.tools import providers
from app.tools.accounts import probe
from app.tools.documents import private_text

from .materials import by_key
from .storage import Profile, Run

PROMPT = Path(__file__).with_name("reading.v1.txt").read_text(encoding="utf-8")
OUTPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["answer", "ref", "quote"],
    "properties": {k: {"type": "string"} for k in ("answer", "ref", "quote")},
}
MESSAGES = {
    **ERRORS,
    "disabled": "本次试读未开启订阅调用。",
    "changed": "文章或试读配置已变化，请重新核对。",
}
FIXED = "只发送下列虚构材料。自由输入、个人资料和其他页面均不会发送。"


class Answer(Model):
    answer: str = Field(min_length=2, max_length=320, pattern=r"^[^\x00-\x1f]+$")
    ref: str = Field(pattern=r"^P[1-9][0-9]?$")
    quote: str = Field(min_length=6, max_length=100, pattern=r"^[^\x00-\x1f]+$")


class Example(Model):
    article: str = Field(min_length=1, max_length=24)
    choice: int = Field(ge=0, le=12, strict=True)


class Consent(Confirmation):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")


class TrialView(Model):
    id: str
    state: State
    article: str
    choice: int
    revision: str
    target: Literal["ChatGPT · Codex"] = "ChatGPT · Codex"
    provider: Provider = Provider.CHATGPT
    model: str
    materials: list[Material]
    question: str
    summary: Answer | None
    usage: Usage
    error: str
    notice: str = FIXED
    can_confirm: bool


def checked_article(db, owner, slug):
    paper = by_key(slug)
    row = db.get(Profile, owner)
    if row is None or (paper.extra and row.sources.get(paper.extra) != "active"):
        raise AppError("not_visible", "这篇试读文章的来源已停用。", 404)
    return paper


def question(paper, choice):
    if 0 <= choice < len(paper.questions):
        return paper.questions[choice]
    if 0 <= choice - 3 < len(paper.paragraphs):
        return f"第 {choice - 2} 段是什么意思？请用通俗的话解释。"
    raise AppError("unknown_sample", "没有这组固定示例。", 422)


def canonical(slug, choice):
    paper = by_key(slug)
    lines = [("A0", paper.title), *((f"P{n}", t) for n, t in enumerate(paper.paragraphs, 1))]
    if choice == 2:
        lines.append(("H1", paper.question))
    lines.append(("Q1", question(paper, choice)))
    return [Material(ref=ref, category="public", text=text) for ref, text in lines]


def version(slug, choice):
    return digest(PROMPT, by_key(slug).version, [(m.ref, m.text) for m in canonical(slug, choice)])


def safe(value, cfg):
    return not (
        secret_in(value, cfg.api_key, cfg.invite)
        or private_text(value)
        or INJECTION.search(value)
        or UNSAFE.search(value)
        or PRIVATE.search(value)
        or re.search(r"https?://|<[^>]+>|[\x00-\x1f]|" + chr(96) * 3, value, re.I)
    )


def parse_answer(raw, slug, choice, cfg):
    if not isinstance(raw, str) or len(raw) > 4096:
        raise ValueError("invalid response size")
    result = Answer.model_validate(
        json.loads(raw.lstrip("\ufeff").strip(), object_pairs_hook=unique_keys)
    )
    paper = by_key(slug)
    refs = {f"P{i}": p for i, p in enumerate(paper.paragraphs, 1)}
    if (
        result.ref not in refs
        or result.quote not in refs[result.ref]
        or (choice >= 3 and result.ref != f"P{choice - 2}")
        or not safe(result.answer, cfg)
        or not safe(result.quote, cfg)
        or set(NUMBERS.findall(result.answer)) - set(NUMBERS.findall(" ".join(paper.paragraphs)))
    ):
        raise ValueError("unverified answer")
    return result


def projection(db, owner, article, choice):
    """Demonstration text is shareable only after an isolated smoke verifies the public fixture."""
    return db.scalar(
        select(Run)
        .where(
            Run.article == article,
            Run.choice == choice,
            Run.version == version(article, choice),
            Run.state == State.DONE,
            (Run.owner_id == owner) | (Run.showcase.is_(True)),
        )
        .order_by(Run.ended_at.desc())
    )


def clean_config(cfg):
    return not (cfg.api_key or cfg.public.enabled or cfg.public.has_key or cfg.public.metered_allowed)


class ReadingAgent:
    def __init__(self, db, config, *, live=False):
        self.db, self.config, self.live = db, config, live
        self.busy = threading.BoundedSemaphore(1)
        self.pool = ThreadPoolExecutor(max_workers=1)
        with writing(db) as session:
            session.execute(
                update(Run)
                .where(Run.state.in_([State.QUEUED, State.RUNNING]))
                .values(state=State.FALLBACK, code="interrupted", ended_at=now_ms())
            )

    def close(self):
        self.pool.shutdown(wait=True)

    def view(self, row):
        cfg = self.config.read()
        wrong = row.version != version(row.article, row.choice) or cfg.public.revision != row.config
        code = "changed" if wrong else row.code
        if row.state == State.WAITING and now_ms() - row.created_at > PREVIEW_TTL_MS:
            code = "changed"
        return TrialView(
            id=row.id,
            state=State.FALLBACK if code else row.state,
            article=row.article,
            choice=row.choice,
            revision=row.revision,
            model=row.model,
            materials=canonical(row.article, row.choice),
            question=question(by_key(row.article), row.choice),
            summary=Answer.model_validate(row.answer) if not code and row.state == State.DONE else None,
            usage=Usage.model_validate(row.usage),
            error=MESSAGES.get(code, "" if not code else ERRORS["internal"]),
            can_confirm=row.state == State.WAITING and not code and self.live and clean_config(cfg),
        )

    def lookup(self, owner, uid):
        with self.db() as db:
            row = owned(db, Run, owner, uid)
            checked_article(db, owner, row.article)
            return self.view(row)

    def preview(self, owner, sample):
        slug, n = sample.article, sample.choice
        with writing(self.db) as db:
            checked_article(db, owner, slug)
            key = version(slug, n)
            run = db.scalar(
                select(Run)
                .where(
                    Run.owner_id == owner,
                    Run.article == slug,
                    Run.version == key,
                    Run.state.in_([State.QUEUED, State.RUNNING, State.DONE, State.WAITING]),
                )
                .order_by(Run.created_at.desc())
            )
            if run and not self.view(run).error:
                return self.view(run)
            cfg = self.config.read()
            if not clean_config(cfg) or not all(safe(m.text, cfg) for m in canonical(slug, n)):
                raise AppError("unsafe_example", "示例材料或配置需要核对，未发送。", 422)
            run = Run(
                owner_id=owner,
                article=slug,
                choice=n,
                version=key,
                config=cfg.public.revision,
                state=State.WAITING if self.live else State.FALLBACK,
                code="" if self.live else "disabled",
            )
            db.add(run)
            db.flush()
            return self.view(run)

    def confirm(self, owner, consent):
        if not self.live:
            raise AppError("disabled", MESSAGES["disabled"], 403)
        if not self.busy.acquire(blocking=False):
            raise AppError("busy", "已有示例在回答，稍后再试。", 409)
        try:
            with writing(self.db) as db:
                row = owned(db, Run, owner, consent.id)
                checked_article(db, owner, row.article)
                if row.revision != consent.revision or not self.view(row).can_confirm:
                    raise conflict()
                row.state = State.QUEUED
                row.confirmed_at = now_ms()
                view = self.view(row)
            try:
                self.pool.submit(self.run, owner, consent.id)
            except Exception:
                self.finish(owner, consent.id, "", None, Usage(), "internal")
                raise AppError("internal", "暂时无法启动试问。", 503) from None
            return view
        except Exception:
            self.busy.release()
            raise

    def run(self, owner, uid):
        stats, answer, code, model = Usage(), None, "", ""
        started = time.monotonic()
        try:
            try:
                # A failed account lookup can be retried once. A possibly delivered prompt never is.
                account = probe("chatgpt")
                if account.state == "unknown":
                    account = probe("chatgpt")
                if not account.authenticated or account.state != "available" or not account.model:
                    raise providers.ProviderError(
                        "limit" if account.state == "exhausted" else "unverified"
                    )
                with writing(self.db) as db:
                    row = owned(db, Run, owner, uid)
                    paper = checked_article(db, owner, row.article)
                    cfg = self.config.read()
                    materials = canonical(paper.key, row.choice)
                    if (
                        not self.live
                        or not clean_config(cfg)
                        or cfg.public.revision != row.config
                        or not row.confirmed_at
                        or row.state != State.QUEUED
                        or row.version != version(row.article, row.choice)
                        or not all(safe(x.text, cfg) and x.category == "public" for x in materials)
                    ):
                        raise providers.ProviderError("changed")
                    choice = row.choice
                    model = cfg.public.chatgpt_model or account.model
                    row.state, row.model = State.RUNNING, model
                result = providers.chatgpt(
                    providers.SubscriptionBatch(model, materials),
                    cfg,
                    stats,
                    instruction=PROMPT,
                    output_schema=OUTPUT,
                )
                stats = Usage.model_validate(result.usage.model_dump())
                if stats.request_id and secret_in(stats.request_id, cfg.invite, cfg.api_key):
                    stats.request_id = None
                answer = parse_answer(result.text, paper.key, choice, cfg)
                stats.structure = "valid"
            except providers.ProviderError as exc:
                code = exc.args[0] if exc.args and exc.args[0] in MESSAGES else "internal"
            except (TimeoutError, httpx.TimeoutException):
                code = "timeout"
            except AppError:
                code = "changed"
            except (ValueError, TypeError, IndexError, KeyError):
                stats.structure, code = "invalid", "invalid_response"
            except Exception:
                code = "internal"
            stats.elapsed_ms = round((time.monotonic() - started) * 1000)
            self.finish(owner, uid, model, answer, stats, code)
        finally:
            self.busy.release()

    def finish(self, owner, uid, model, answer, stats, code):
        with writing(self.db) as db:
            row = owned(db, Run, owner, uid)
            if not code and answer:
                try:
                    checked_article(db, owner, row.article)
                    if row.config != self.config.read().public.revision or row.version != version(
                        row.article, row.choice
                    ):
                        code = "changed"
                except Exception:
                    code = "changed"
            row.state = State.DONE if answer and not code else State.FALLBACK
            row.model = model
            row.answer = answer.model_dump() if answer and not code else None
            row.usage = stats.model_dump()
            row.code = code
            row.ended_at = now_ms()
