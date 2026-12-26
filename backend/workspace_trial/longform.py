"""Immutable, owner-scoped, pasted blog editions in the isolated trial database."""

import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query, Request
from pydantic import ConfigDict, Field
from sqlalchemy import JSON, Index, String, Text, UniqueConstraint, func, literal, or_, select, update
from sqlalchemy.orm import Mapped, mapped_column

from app.api.workspace import owner, protect_local_values
from app.core.errors import AppError
from app.models.library import Owned
from app.models.workspace import CaptureBase
from app.repositories.owned import writing
from app.schemas.contracts import Model
from app.schemas.library import Consent
from app.services.research import digest
from app.tools.daily import public_link
from app.tools.documents import MAX_TEXT, private_text

if TYPE_CHECKING:
    from workspace_trial.desk import Head, Paper


router = APIRouter(prefix="/api/v1/workspace/desk", dependencies=[Depends(protect_local_values)])
PREFIX = "blog-"
PAGE_LIMIT = 2200
BREAK = re.compile(r"[\r\n]+")
SENTENCE = re.compile(r"[。？！!?]|[.](?=\s|$)")


class Blog(Owned, CaptureBase):
    __tablename__ = "desk_blog_v1"
    __table_args__ = (
        UniqueConstraint("owner_id", "fingerprint"),
        Index("ix_desk_blog_shelf", "owner_id", "created_at", "id"),
    )
    fingerprint: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str] = mapped_column(String(400))
    lead: Mapped[str] = mapped_column(String(240))
    text: Mapped[str] = mapped_column(Text)
    # Freeze the original offsets so reader positions survive changes to pagination.
    ends: Mapped[list[int]] = mapped_column(JSON)
    place: Mapped[int | None] = mapped_column(default=None)


class Paste(Consent):
    model_config = ConfigDict(str_strip_whitespace=False)

    title: str = Field(min_length=1, max_length=300)
    url: str = Field(default="", max_length=400)
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class Saved(Model):
    id: str
    duplicate: bool


class Page(Model):
    model_config = ConfigDict(str_strip_whitespace=False)

    id: str
    title: str
    url: str
    source: str
    body: str
    page: int
    pages: int
    chars: int


class SetPlace(Consent):
    page: int = Field(ge=0, strict=True)


class Place(Model):
    page: int


def page_ends(text):
    """Prefer paragraphs, then sentences. Keep CRLF pairs and every source character."""
    ends = []
    start = 0
    while len(text) - start > PAGE_LIMIT:
        stop = start + PAGE_LIMIT
        target = start + min(1800, (len(text) - start) // 2)
        cut = None
        for pattern in (BREAK, SENTENCE):
            options = (
                m.end()
                for m in pattern.finditer(text, start, stop)
                if m.end() >= start + 1000 and len(text) - m.end() >= 400
            )
            cut = min(options, key=lambda pos: abs(pos - target), default=None)
            if cut is not None:
                break
        end = cut or target
        if text[end - 1 : end + 1] == "\r\n":
            end -= 1
        ends.append(end)
        start = end
    return [*ends, len(text)]


def _identity(key):
    if not re.fullmatch(r"blog-[a-f0-9]{32}", key):
        raise AppError("not_found", "找不到这篇文章。", 404)
    return key[len(PREFIX) :]


def _meta(person):
    # Never materialize full articles for a feed, note, bookmark or reader position.
    return select(Blog.id, Blog.title, Blog.url, Blog.lead, Blog.ends, Blog.place).where(
        Blog.owner_id == person
    )


def _one(db, person, key):
    row = db.execute(_meta(person).where(Blog.id == _identity(key))).one_or_none()
    if row is None:
        raise AppError("not_found", "找不到这篇文章。", 404)
    return row


def _source(row):
    return urlsplit(row.url).hostname if row.url else "本机粘贴"


def _head(row):
    from workspace_trial.desk import Head

    first = SENTENCE.search(row.lead)
    scan = row.lead[: first.end()] if first else row.lead
    if len(scan) > 150:
        scan = scan[:150] + "…"
    quality = f"{row.ends[-1]} 字 · {len(row.ends)} 页"
    if row.place is not None:
        quality += f" · 读到第 {row.place + 1} 页"
    return Head(
        id=PREFIX + row.id,
        title=row.title,
        source=_source(row),
        category="博客文章",
        date="本机收录",
        tags=["博客文章"],
        lead=row.lead,
        scan=scan,
        quality=quality,
    )


def shelf(db, person, q: str, offset: int, limit: int, allowed=None) -> tuple[int, list["Head"]]:
    from workspace_trial.desk import ReadingMark

    query = _meta(person)
    subject = literal(PREFIX) + Blog.id
    if allowed is not None:
        query = query.where(subject.in_(allowed))
    if term := q.strip():
        noted = select(ReadingMark.subject).where(
            ReadingMark.owner_id == person, ReadingMark.note.icontains(term, autoescape=True)
        )
        query = query.where(
            or_(
                Blog.title.icontains(term, autoescape=True),
                Blog.url.icontains(term, autoescape=True),
                Blog.text.icontains(term, autoescape=True),
                subject.in_(noted),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    if offset >= total or limit <= 0:
        return total, []
    page = query.order_by(Blog.created_at.desc(), Blog.id.desc()).offset(offset).limit(limit)
    return total, [_head(row) for row in db.execute(page)]


def find(db, person, key) -> "Paper":
    from workspace_trial.desk import Paper

    row = _one(db, person, key)
    return Paper(**_head(row).model_dump(), url=row.url, evidence=row.lead, limit="", action="")


def excerpt(text, title):
    # A copied headline or a short first line should not swallow the whole preview.
    lines = text.lstrip().splitlines()
    if len(lines) > 1 and lines[0].strip().lstrip("# ").strip() == title:
        lines = lines[1:]
    return " ".join(" ".join(lines).split())[:240]


@router.post("/blog")
def collect(request: Request, body: Paste, person: str = Depends(owner)) -> Saved:
    title = body.title.strip()
    url = body.url.strip()
    if not title or "\n" in title or "\r" in title or not body.text.strip():
        raise AppError("empty", "请填写文章标题并粘贴正文。", 422)
    if any(private_text(value) for value in (body.title, body.url, body.text)):
        raise AppError("private", "请移除敏感信息后再收录。", 422)
    if url and not public_link(url):
        raise AppError("invalid_url", "请填写公开 HTTPS 原文直链，或留空。", 422)
    fingerprint = digest("desk-blog-v1", body.text)
    with writing(request.app.state.db) as db:
        previous = db.scalar(
            select(Blog.id).where(Blog.owner_id == person, Blog.fingerprint == fingerprint)
        )
        if previous:
            return Saved(id=PREFIX + previous, duplicate=True)
        row = Blog(
            owner_id=person,
            fingerprint=fingerprint,
            title=title,
            url=url,
            text=body.text,
            ends=page_ends(body.text),
            lead=excerpt(body.text, title),
        )
        db.add(row)
        db.flush()
        return Saved(id=PREFIX + row.id, duplicate=False)


def _check_page(page, ends):
    if page >= len(ends):
        raise AppError("invalid_page", "页码超出文章范围。", 422)


@router.get("/blog/{key}")
def read(
    request: Request,
    key: str,
    page: int | None = Query(None, ge=0),
    person: str = Depends(owner),
) -> Page:
    with request.app.state.db() as db:
        row = _one(db, person, key)
        index = page if page is not None else (row.place or 0)
        _check_page(index, row.ends)
        start = row.ends[index - 1] if index else 0
        text = db.scalar(
            select(func.substr(Blog.text, start + 1, row.ends[index] - start)).where(
                Blog.owner_id == person, Blog.id == row.id
            )
        )
        return Page(
            id=key,
            title=row.title,
            source=_source(row),
            url=row.url,
            body=text,
            page=index,
            pages=len(row.ends),
            chars=row.ends[-1],
        )


@router.post("/blog/{key}/place")
def save_place(request: Request, key: str, body: SetPlace, person: str = Depends(owner)) -> Place:
    with writing(request.app.state.db) as db:
        row = _one(db, person, key)
        _check_page(body.page, row.ends)
        db.execute(
            update(Blog).where(Blog.owner_id == person, Blog.id == row.id).values(place=body.page)
        )
        return Place(page=body.page)
