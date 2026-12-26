"""Local project reading desk. No external clients, clipboard access, private libraries or model calls."""

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, StrictBool
from sqlalchemy import JSON, String, Text, UniqueConstraint, func, or_, select
from sqlalchemy.orm import Mapped, mapped_column

from app.api.workspace import owner, protect_local_values
from app.core.errors import AppError, conflict
from app.models.insights import Article, ArticleOrigin
from app.models.library import Entry, Mutable, Origin, Owned, now_ms
from app.models.workspace import CaptureBase
from app.repositories.owned import writing
from app.schemas.contracts import Model
from app.schemas.library import Consent
from app.services import library, news
from app.services.research import Message, digest
from app.tools import daily, daily_progress
from app.tools.documents import ReadIssue, private_text

ROOT = Path(__file__).resolve().parent
router = APIRouter(prefix="/api/v1/workspace/desk", dependencies=[Depends(protect_local_values)])
PAGE = 8
Channel = Literal["模型能力", "产品动态", "开源技术", "产品方法", "公开回报", "博客文章"]
Area = Literal[
    "全部",
    "模型能力",
    "产品动态",
    "开源技术",
    "产品方法",
    "公开回报",
    "已收藏",
    "项目相关",
    "博客文章",
    "热议",
    "待验证",
    "已验证",
    "有摘记",
]
Progress = Literal["", "待验证", "已验证", "暂缓"]


class ReadingMark(Owned, Mutable, CaptureBase):
    __tablename__ = "desk_marks_v1"
    __table_args__ = (UniqueConstraint("owner_id", "subject"),)
    subject: Mapped[str] = mapped_column(String(80))
    saved: Mapped[bool] = mapped_column(default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    decision: Mapped[str] = mapped_column(String(16), default="")


class Settings(CaptureBase):
    __tablename__ = "desk_settings_v1"
    owner_id: Mapped[str] = mapped_column(String(48), primary_key=True)
    switches: Mapped[dict] = mapped_column(JSON, default=dict)
    revision: Mapped[int] = mapped_column(default=0)
    receipts: Mapped[dict] = mapped_column(JSON, default=dict)


class Mark(Model):
    version: int = 0
    saved: StrictBool = False
    note: str = Field(default="", max_length=800)
    decision: Progress = ""


class Update(Mark, Consent):
    id: str = Field(pattern=r"^[a-z0-9-]{1,80}$")


class Head(Model):
    id: str
    title: str
    category: Channel
    source: str
    date: str
    lead: str
    scan: str = ""
    quality: str = ""
    reported_by: str = ""
    attention: str = ""
    tags: list[str]
    mark: Mark = Field(default_factory=Mark)


class RelatedReport(Model):
    id: str
    title: str
    quality: str
    date: str


class Paper(Head):
    cautions: list[RelatedReport] = Field(default_factory=list)
    url: str
    evidence: str
    limit: str
    action: str
    original: str = ""
    basis: str = ""
    wording: str = ""
    context_url: str = ""
    context_label: str = ""


class Feed(Model):
    total: int
    imported: int
    saved: int
    plans: int
    offset: int
    rows: list[Head]
    gaps: list[str]
    suggested: bool = False
    focus: list[str] = Field(default_factory=list)


class Receipt(Consent):
    text: str = Field(min_length=10, max_length=120000)


class Result(Model):
    count: int
    unique: int
    duplicate: bool
    uncertain: int
    first: str
    gap: str


class Toggle(Consent):
    id: str = Field(pattern=r"^[a-z-]{1,48}$")
    enabled: StrictBool
    pinned: StrictBool
    revision: int = Field(ge=0, strict=True)


class Skill(Model):
    id: str
    title: str
    question: str
    route: str
    enabled: bool
    pinned: bool


class Catalog(Model):
    revision: int
    rows: list[Skill]


class Command(Model):
    route: str
    text: str


@lru_cache(maxsize=1)
def editorial():
    # A small, dated, human-edited reading list. Never advertised as today's live feed.
    rows = json.loads((ROOT / "reading_shelf.json").read_text(encoding="utf8"))
    result = {}
    for data in rows:
        paper = Paper.model_validate(data)
        date.fromisoformat(paper.date)
        if (
            not re.fullmatch("[a-z][a-z-]{1,64}", paper.id)
            or paper.id in result
            or not paper.url.startswith("https://")
        ):
            raise ValueError("invalid reading list")
        result[paper.id] = paper
    return result


def articles(person):
    # Only explicitly pasted public reports in this trial, never the user's regular library.
    return select(Article).where(
        Article.owner_id == person,
        select(ArticleOrigin.id)
        .join(Origin, Origin.entry_id == ArticleOrigin.entry_id)
        .where(
            ArticleOrigin.owner_id == person,
            ArticleOrigin.current.is_(True),
            ArticleOrigin.article_id == Article.id,
            Origin.owner_id == person,
            Origin.kind == "desk_public",
        )
        .exists(),
    )


def sentence(value):
    # A visible source excerpt only. Never generate a conclusion from arbitrary text.
    return re.split(r"(?<=[。！？])", value.strip(), maxsplit=1)[0]


HOT = ("【热传待核】", "【热议待核】")


def quality(row):
    if row.title.startswith(HOT):
        return "热传待核"
    if row.title.startswith(("【存疑】", "【更正】")):
        return "存疑待核" if row.title.startswith("【存疑】") else "更正待核"
    if not row.stated_date or not row.url:
        return "待核出处"
    if not all(
        row.facts.get(k) and row.facts[k] not in ("未披露", "未知", "待核实")
        for k in ("conditions", "limitation", "result")
    ):
        return "条件待补"
    return "来源待查证"


def imported_paper(row, original=""):
    facts = row.facts
    source = urlsplit(row.url).hostname if row.url else "来源待核"
    # Existing free-form scopes do not reliably identify a publisher.
    sender, sep, subject = facts.get("scope", "").partition("／")
    reported = sender.strip() if sep and subject.strip() and len(sender) <= 52 else ""
    # Legacy receipts keep the suggestion alongside the excerpt. Keep it out of
    # the headline and lead without changing stored identity or the original text.
    summary = re.split(r"\s+建议[：:]", row.excerpt, maxsplit=1)[0]
    return Paper(
        reported_by=reported,
        id=row.id,
        title=re.sub(r"^【(?:热传待核|热议待核|存疑|更正)】", "", row.title),
        attention="热传" if row.title.startswith(HOT) else "",
        basis=(
            (f"回报称消息来自{reported}。" if reported else "目前无法确定最初发布者。")
            + "发布者身份未独立核实。"
            + (
                "链接指向 " + source + "，域名无法证明这段话属实。"
                if row.url
                else "缺少可核对的原始链接。"
            )
            + ("发布日期由回报提供。" if row.stated_date else "发布日期尚待核对。")
        ),
        scan=sentence(summary or facts.get("result") or "点开核对原文"),
        quality=quality(row),
        source=source or "来源待核",
        category="公开回报",
        date=daily.day(row.published_at) if row.stated_date else "日期待核",
        tags=[
            "自报类别 · " + news.LABELS.get(news.ROLES.get(row.channel, "lead"), "线索"),
            row.topic or "待查证",
        ],
        lead=summary or facts.get("result") or "打开回报核对原始资料。",
        url=row.url,
        original=original,
        evidence="\n".join(
            daily.FIELD_NAMES[k] + "　" + facts[k]
            for k in ("scope", "conditions", "comparison", "result")
            if facts.get(k)
        )
        or row.excerpt
        or "缺少具体条件。",
        limit=facts.get("limitation") or "回报没有说明适用边界。请先核对来源。",
        action="先核对原始出处，再用当前产品的一条真实任务比较新旧做法。",
    )


def find(db, person, key):
    if key.startswith("blog-"):
        from workspace_trial import longform

        return longform.find(db, person, key)
    if key in editorial():
        return editorial()[key].model_copy()
    row = db.scalar(articles(person).where(Article.id == key))
    if not row:
        raise AppError("not_found", "找不到这篇资料。", 404)
    body = db.scalar(
        select(Entry.body)
        .join(ArticleOrigin, ArticleOrigin.entry_id == Entry.id)
        .join(Origin, Origin.entry_id == Entry.id)
        .where(
            Entry.owner_id == person,
            ArticleOrigin.owner_id == person,
            Origin.owner_id == person,
            Origin.kind == "desk_public",
            ArticleOrigin.current.is_(True),
            ArticleOrigin.article_id == row.id,
        )
        .order_by(Entry.created_at.desc(), Entry.id)
        .limit(1)
    )
    block = next(
        (
            b
            for b in daily.blocks(body or "")
            if re.sub(r"^【(?:热传待核|热议待核|存疑|更正)】", "", row.title) in b
            and any(
                news.story_key(candidate) == row.fingerprint
                for candidate in daily.parts(b, row.published_at, now_ms())
            )
        ),
        "",
    )
    return imported_paper(row, block)


def annotation(row):
    return (
        Mark(version=row.version, saved=row.saved, note=row.note, decision=row.decision)
        if row
        else Mark()
    )


def marks(person):
    return select(ReadingMark).where(ReadingMark.owner_id == person)


def missing_text(g):
    if g["conflict"]:
        return g["day"] + " 的批次总数有冲突，需要核对。"
    gap = g["missing"]
    if gap:
        return (
            g["day"]
            + " 缺第 "
            + "、".join(map(str, gap[:8]))
            + " 批"
            + (f"等 {len(gap)} 批" if len(gap) > 8 else "")
        )
    return g["day"] + f" 已收 {g['received']} 批，总数未提供。"


def gaps(state):
    return (
        [missing_text(g) for g in daily_progress.gaps(state.receipts, daily.day(now_ms()))]
        if state
        else []
    )


# Scope is the one approved project snapshot. No directory or chat search here.
FACETS = (
    ("原文", "出处", "定位", "引用", "原句", "摘记"),
    ("检索", "知识库", "召回", "重排", "rag", "分段", "切分"),
    ("图表", "截图", "图片", "图像", "视觉", "表格"),
    ("长文", "阅读", "伴读", "问答", "翻译"),
    ("资料", "收件", "核对", "漏查", "补证", "分批", "缺口"),
    ("项目", "协作", "进度", "交接", "智能体", "agent"),
    ("增长", "实验", "留存", "点击", "访谈"),
    ("上下文", "长任务", "中断", "续接", "恢复"),
)


def project_queries(request, person):
    board = request.app.state.register.state(person, "current")
    if not board.cards or board.cards[0].status not in ("active", "candidate"):
        return []
    card = board.cards[0]
    if card.error:
        return []
    if card.status == "active" and card.saved.next_step:
        target = card.saved.next_step
    elif "next_step" in card.dismissed or card.facts.conflicts:
        return []
    else:
        target = card.facts.progress.next_step or card.facts.direction
    low = target.casefold()
    direct = [w for family in FACETS for w in family if w in low]
    related = [
        w for family in FACETS if set(direct).intersection(family) for w in family if w not in direct
    ]
    return sorted(set(direct), key=low.index)[:6] + related[:6]


@router.get("/feed")
def feed(
    request: Request,
    person: str = Depends(owner),
    area: Area = "全部",
    q: str = Query("", max_length=80),
    offset: int = Query(0, ge=0, le=100000000),
):
    scoped = area == "项目相关"
    terms = project_queries(request, person) if scoped else []
    with request.app.state.db() as db:
        match = q.strip().casefold()
        clips = articles(person)
        imported = db.scalar(select(func.count()).select_from(clips.subquery()))
        if area == "热议":
            clips = clips.where(or_(*(Article.title.startswith(label) for label in HOT)))
        selection = {
            "待验证": ReadingMark.decision == "待验证",
            "已验证": ReadingMark.decision == "已验证",
            "有摘记": ReadingMark.note != "",
            "已收藏": ReadingMark.saved.is_(True),
        }
        flagged = marks(person)
        counts = db.execute(
            select(
                func.count().filter(selection["已收藏"]), func.count().filter(selection["待验证"])
            ).where(ReadingMark.owner_id == person)
        ).one()
        ids = None
        allowed = None
        if area in selection:
            ids = flagged.where(selection[area]).with_only_columns(ReadingMark.subject)
            clips = clips.where(Article.id.in_(ids))
            allowed = set(db.scalars(ids.where(ReadingMark.subject.in_(editorial().keys()))))
        highlights = set()
        if scoped:
            # Apply the scope to all candidates before paging. Scoring is local
            # term overlap, not a model verdict or an automatic follow decision.
            terms_sql = [
                or_(
                    Article.title.icontains(t, autoescape=True),
                    Article.excerpt.icontains(t, autoescape=True),
                    func.json_extract(Article.facts, "$.result").icontains(t, autoescape=True),
                )
                for t in terms
            ]
            clips = clips.where(or_(*terms_sql) if terms_sql else False)
        if match:
            noted = flagged.where(ReadingMark.note.icontains(match, autoescape=True)).with_only_columns(
                ReadingMark.subject
            )
            highlights = set(db.scalars(noted.where(ReadingMark.subject.in_(editorial().keys()))))
            fact = func.json_each(Article.facts).table_valued("value").alias("fact")
            clips = clips.where(
                or_(
                    Article.title.icontains(match, autoescape=True),
                    Article.excerpt.icontains(match, autoescape=True),
                    Article.url.icontains(match, autoescape=True),
                    select(1)
                    .select_from(fact)
                    .where(fact.c.value.icontains(match, autoescape=True))
                    .correlate(Article)
                    .exists(),
                    Article.id.in_(noted),
                )
            )
        curated = [
            p
            for p in editorial().values()
            if (
                area in ("全部", "项目相关")
                or (area == "热议" and p.attention)
                or area == p.category
                or (allowed is not None and p.id in allowed)
            )
            and (
                not match
                or p.id in highlights
                or match
                in " ".join(
                    [
                        p.title,
                        p.lead,
                        p.scan,
                        p.source,
                        p.action,
                        p.limit,
                        p.evidence,
                        p.quality,
                        p.basis,
                        *p.tags,
                    ]
                ).casefold()
            )
        ]
        if scoped:

            def hits(paper):
                words = " ".join(
                    [paper.title, paper.lead, paper.evidence, paper.action, *paper.tags]
                ).casefold()
                return sum(len(terms) - i for i, term in enumerate(terms) if term in words)

            curated = sorted((p for p in curated if hits(p)), key=hits, reverse=True)
        n = 0
        rows = []
        if area in ("全部", "项目相关", "公开回报", "热议", *selection):
            n = db.scalar(select(func.count()).select_from(clips.subquery()))
            if offset < n:
                rows = [
                    imported_paper(row)
                    for row in db.scalars(
                        clips.order_by(Article.created_at.desc(), Article.id.desc())
                        .offset(offset)
                        .limit(PAGE)
                    )
                ]
        if area in ("全部", "博客文章", *selection):
            from workspace_trial import longform

            blogs, parts = longform.shelf(
                db, person, match, max(0, offset - n), PAGE - len(rows), allowed=ids
            )
            n += blogs
            rows.extend(parts)
        start = max(0, offset - n)
        rows.extend(curated[start : start + PAGE - len(rows)])
        suggested = False
        if match and not offset and not n and not curated and area == "全部":
            from workspace_trial.lookup import lookup

            rows = lookup(db, person, match, [], limit=5)
            n = len(rows)
            suggested = bool(rows)
        notes = {
            r.subject: r
            for r in db.scalars(flagged.where(ReadingMark.subject.in_([item.id for item in rows])))
        }
        result = [
            Head(
                **{k: getattr(p, k) for k in Head.model_fields if k != "mark"},
                mark=annotation(notes.get(p.id)),
            )
            for p in rows
        ]
        return Feed(
            rows=result,
            suggested=suggested,
            focus=terms,
            total=n + len(curated),
            offset=offset,
            imported=imported,
            saved=counts[0],
            plans=counts[1],
            gaps=gaps(db.get(Settings, person)),
        )


@router.get("/paper/{key}")
def paper(request: Request, key: str, person: str = Depends(owner)) -> Paper:
    with request.app.state.db() as db:
        result = find(db, person, key)
        # Same public link, never just the domain. Keep the original available. The
        # report may be wrong, so neither upgrade nor rewrite any prior evidence.
        if result.url and result.category != "博客文章":
            refs = articles(person).where(
                Article.id != key,
                Article.url == result.url,
                or_(Article.title.startswith("【存疑】"), Article.title.startswith("【更正】")),
            )
            result.cautions = [
                RelatedReport(
                    id=row.id,
                    title=row.title,
                    quality=quality(row),
                    date=daily.day(row.published_at) if row.stated_date else "日期待核",
                )
                for row in db.scalars(refs.order_by(Article.created_at.desc(), Article.id).limit(3))
            ]
        result.mark = annotation(db.scalar(marks(person).where(ReadingMark.subject == key)))
        return result


@router.post("/mark")
def mark(request: Request, body: Update, person: str = Depends(owner)) -> Mark:
    if private_text(body.note):
        raise AppError("private", "请去掉凭据或私人地址再保存。")
    with writing(request.app.state.db) as db:
        find(db, person, body.id)
        row = db.scalar(marks(person).where(ReadingMark.subject == body.id))
        if (row.version if row else 0) != body.version:
            raise conflict()
        if not row:
            row = ReadingMark(owner_id=person, subject=body.id)
            db.add(row)
        else:
            row.touch()
        row.note, row.decision, row.saved = body.note, body.decision, body.saved
        db.flush()
        return annotation(row)


def get_settings(db, person):
    settings = db.get(Settings, person)
    if settings is None:
        settings = Settings(owner_id=person, switches={}, receipts={}, revision=0)
        db.add(settings)
    return settings


@router.post("/receive")
def receive(request: Request, body: Receipt, person: str = Depends(owner)) -> Result:
    now = now_ms()
    try:
        text = body.text
        if not daily.MARKER.search(text.splitlines()[0][:100]):
            raise ReadIssue("daily_format")
        report = daily.deliveries(
            [
                Message(
                    "manual-desk", digest(text), "delivery", text, now, 1, "public-paste", complete=True
                )
            ]
        )
        if not report or report[0].at > now + 300000 or text != report[0].text:
            raise ReadIssue("daily_format")
        doc = report[0]
        items = daily.parts(text, doc.at, now)
        if not items or len(items) != len(list(daily.blocks(text))):
            raise ReadIssue("daily_format")
        with writing(request.app.state.db) as db:
            settings = get_settings(db, person)
            # Immutable receipt, including the last lines, even on duplicate/reordered transfers.
            outcome, entry = library.put(
                db,
                person,
                source_id=None,
                kind="desk_public",
                identity=digest("desk-input-v1", text),
                locator="研读 · 公开回报",
                category="report",
                title=doc.title,
                body=text,
                observed=now,
                published=doc.at,
                size=len(text.encode()),
            )
            if not entry:
                raise ReadIssue("daily_format")
            unique = news.reconcile(db, person, entry, entry.body, now)
            settings.receipts = daily_progress.record(settings.receipts, doc, daily.day(doc.at))
            db.flush()
            first = db.scalar(
                articles(person)
                .join(ArticleOrigin, ArticleOrigin.article_id == Article.id)
                .where(ArticleOrigin.owner_id == person, ArticleOrigin.entry_id == entry.id)
                .order_by(Article.id)
                .limit(1)
            )
            if not first:
                raise ReadIssue("daily_format")
            gap = " ".join(gaps(settings)[:3])
            return Result(
                count=len(items),
                unique=unique,
                duplicate=outcome == "duplicates",
                uncertain=sum(not (x.stated_date and x.url) for x in items),
                first=first.id,
                gap=gap,
            )
    except ReadIssue:
        raise AppError(
            "report_invalid",
            "没有保存。请核对日报标题、日期、分组、完整正文和公开来源，排除隐私内容。",
            422,
        ) from None


@lru_cache(maxsize=1)
def skills():
    folder = ROOT.parents[1] / "skills"
    manifest = json.loads((folder / "catalog.json").read_text(encoding="utf8"))
    rows = {}
    for s in manifest["skills"]:
        if not re.fullmatch("[a-z-]+", s["id"]):
            raise ValueError("invalid skill")
        path = folder / s["id"] / "SKILL.md"
        commands = re.findall(
            r"^\x60{3}text\n(.*?)\n\x60{3}$", path.read_text(encoding="utf8"), re.S | re.M
        )
        if len(commands) != 1 or s["id"] in rows:
            raise ValueError("invalid command")
        rows[s["id"]] = {**s, "command": commands[0]}
    return rows, manifest["collection"]


def skill_state(settings):
    choices = settings.switches if settings else {}
    rows = []
    for s in skills()[0].values():
        switch = choices.get(s["id"], {})
        route = {
            "Grok Bot": "Grok Bot · 资料研究",
            "Orca": "Orca · 指定开发会话",
            "拾知本机": "拾知本机",
        }[s["route"]]
        rows.append(
            Skill(
                id=s["id"],
                title=s["title"],
                question=s["question"],
                route=route,
                enabled=switch.get("on", s["default_enabled"]),
                pinned=switch.get("pin", False),
            )
        )
    rows.sort(key=lambda r: (not r.enabled, not (r.enabled and r.pinned)))
    return Catalog(rows=rows, revision=settings.revision if settings else 0)


@router.get("/skills")
def catalog(request: Request, person: str = Depends(owner)) -> Catalog:
    with request.app.state.db() as db:
        return skill_state(db.get(Settings, person))


@router.post("/toggle")
def toggle(request: Request, body: Toggle, person: str = Depends(owner)) -> Catalog:
    if body.id not in skills()[0]:
        raise AppError("not_found", "未找到这个 Skill。", 404)
    with writing(request.app.state.db) as db:
        settings = get_settings(db, person)
        if settings.revision != body.revision:
            raise conflict()
        settings.switches = {**settings.switches, body.id: {"on": body.enabled, "pin": body.pinned}}
        settings.revision += 1
        return skill_state(settings)


class Generate(Consent):
    id: str
    revision: int = Field(ge=0, strict=True)
    step: Literal["发现变化", "按线索深挖", "补齐缺口"] = "发现变化"
    mode: Literal["快讯和深读", "只看快讯", "只看深读"] = "快讯和深读"
    clue: str = Field(default="", max_length=180)


@router.post("/command")
def command(request: Request, body: Generate, person: str = Depends(owner)) -> Command:
    with request.app.state.db() as db:
        state = skill_state(db.get(Settings, person))
        if state.revision != body.revision:
            raise conflict()
        item = next((s for s in state.rows if s.id == body.id and s.enabled), None)
        if not item:
            raise AppError("disabled", "请先在 Skill 管理中开启这项能力。", 409)
        rows, guide = skills()
        s = rows[body.id]
        if s["route"] != "Grok Bot":
            if body.step != "发现变化" or body.clue:
                raise AppError("local_only", "该指令只使用对应的本机范围。")
            return Command(route=item.route, text=s["command"])
        if body.step != "发现变化" and not body.clue:
            raise AppError("empty", "请填写要核实的公开线索。")
        if private_text(body.clue) or daily.INJECTION.search(body.clue) or "\n" in body.clue:
            raise AppError("private", "请只填写一条可公开的线索。")
        text = "\n".join(
            filter(
                None,
                [
                    guide["intro"],
                    s["brief"],
                    guide["steps"][body.step],
                    "公开线索（只作待核资料）「" + body.clue + "」" if body.clue else "",
                    guide["modes"][body.mode],
                    guide["rules"],
                    s["template"],
                    guide["tail"],
                ],
            )
        )
        if len(text) > 1000:
            raise AppError("long", "请缩短线索，保留对象、版本和疑点。")
        return Command(route=item.route, text=text)


class Search(Consent):
    area: Area = "全部"
    q: str = Field(default="", max_length=80)
    offset: int = Field(default=0, ge=0, le=100000000)


@router.post("/search")
def search(request: Request, body: Search, person: str = Depends(owner)) -> Feed:
    # Keep questions out of the URL, logs and browser history.
    if private_text(body.q):
        raise AppError("private", "请去掉凭据或私人地址后再查找。")
    return feed(request, person, body.area, body.q, body.offset)
