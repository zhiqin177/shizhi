"""Per-device policy; approved summaries are short independent text, never source excerpts."""

import re
import unicodedata
from dataclasses import dataclass, field

from pydantic import ValidationError
from sqlalchemy import and_, delete, func, literal, select

from app.core.errors import AppError, conflict
from app.models.briefs import Phone
from app.models.insights import Article
from app.models.library import Entry, Project, Proposal, now_ms
from app.models.phone_scope import PhonePublicCopy, PhoneScope, PhoneSummary
from app.models.reading_index import ProjectIntro
from app.repositories.owned import owned
from app.schemas import phone_progress as progress
from app.schemas import phone_scope as spec
from app.schemas.briefs import Action, ReadingItem
from app.services import projects, reading_index
from app.services.library import effective
from app.services.permissions import UNSAFE
from app.services.phone_keys import denied
from app.services.research import digest
from app.tools.documents import private_text


@dataclass
class Scope:
    legacy: bool
    public_news: bool
    research: bool
    projects: bool
    version: int
    research_items: list[ReadingItem] = field(default_factory=list)
    project_items: list[Action] = field(default_factory=list)
    progress_cards: list[progress.PhoneProgressCard] = field(default_factory=list)
    # Internal only. Never include this mapping or key in the device response.
    original_grants: dict[str, str] = field(default_factory=dict)
    original_device: str = ""


def scope_row(db, phone):
    row = db.get(PhoneScope, phone.id)
    if row is None or row.owner_id != phone.owner_id:
        raise denied()
    return row


def active(db, owner, key, data=None):
    phone = owned(db, Phone, owner, key)
    if phone.revoked_at is not None or phone.expires_at <= now_ms():
        raise conflict()
    row = scope_row(db, phone)
    if data and row.version != data.version:
        raise conflict()
    return row


def unsafe(text):
    normalized = unicodedata.normalize("NFKC", text)
    if normalized != text and private_text(text):
        return True
    text = normalized
    return bool(
        private_text(text)
        or UNSAFE.search(text)
        or re.search(
            r"[\\/@%<>]|www\.|\b(?:\w[\w-]*\.)+[a-z]{2,}\b|[\x00-\x1f\u200b-\u200f\u202a-\u202e\u2066-\u2069]",
            text,
            re.I,
        )
    )


def records(db, row):
    return list(
        db.scalars(
            select(PhoneSummary)
            .filter_by(owner_id=row.owner_id, phone_id=row.phone_id)
            .order_by(PhoneSummary.created_at.desc(), PhoneSummary.id)
        )
    )


def current(db, row, approved=None):
    if approved is None:
        approved = records(db, row)
    if row.legacy or not approved:
        return []
    live = {}
    for model, attr, enabled in (
        (Project, "project_id", row.projects),
        (Entry, "entry_id", row.research),
    ):
        ids = [getattr(r, attr) for r in approved if getattr(r, attr)]
        if not enabled or not ids:
            continue
        query = select(model.id, model.version).where(model.id.in_(ids), model.owner_id == row.owner_id)
        if model is Project:
            query = (
                query.outerjoin(
                    ProjectIntro,
                    and_(ProjectIntro.project_id == model.id, ProjectIntro.owner_id == row.owner_id),
                )
                .where(model.state == "active")
                .add_columns(ProjectIntro.version)
            )
        else:
            query = query.where(
                model.missing == "",
                model.category.in_(("report", "question", "investigation", "competitor")),
            ).add_columns(literal(0))
        for key, version, intro_version in db.execute(query):
            live[attr, key] = (version, intro_version or 0)
    clocks = _clocks(db, row.owner_id, [i.project_id for i in approved if i.progress is not None])
    return [
        r
        for r in approved
        if _valid_card(r, clocks.get(r.project_id))
        and live.get(("project_id", r.project_id) if r.project_id else ("entry_id", r.entry_id))
        == (r.source_version, r.intro_version)
    ]


def view(db, row):
    return spec.PhonePermissions(
        version=row.version,
        legacy=row.legacy,
        public_news=row.public_news,
        research=row.research,
        projects=row.projects,
        summaries=[
            spec.SharedCard(
                id=s.id,
                kind="projects" if s.project_id else "research",
                source_id=s.entry_id or s.project_id,
                source_version=s.source_version,
                summary=s.summary,
            )
            for s in current(db, row)
            if s.progress is None
        ],
    )


def candidates(db, row, data):
    if row.legacy or not getattr(row, data.kind):
        raise conflict()
    if data.kind == "research":
        model = Entry
        title = func.coalesce(func.json_extract(Entry.edits, "$.title"), Entry.title)
        query = select(Entry.id, Entry.version, title, literal(0), Entry.updated_at).where(
            Entry.missing == "",
            Entry.category.in_(("report", "question", "investigation", "competitor")),
        )
    elif data.kind == "projects":
        model = Project
        title = Project.name
        query = (
            select(
                Project.id,
                Project.version,
                title,
                func.coalesce(ProjectIntro.version, 0),
                Project.updated_at,
            )
            .outerjoin(
                ProjectIntro,
                and_(ProjectIntro.project_id == Project.id, ProjectIntro.owner_id == row.owner_id),
            )
            .where(Project.state == "active")
        )
    else:
        model = Article
        title = Article.title
        query = select(Article.id, Article.version, title, literal(0), Article.updated_at).where(
            Article.reviewed.is_(False)
        )
    query = query.where(model.owner_id == row.owner_id)
    if data.query:
        query = query.where(title.icontains(data.query, autoescape=True))
    # Bound the number of receipts verified per page, including sparse/invalid pages.
    rows = db.execute(
        query.order_by(model.updated_at.desc(), model.id).offset(data.offset).limit(13)
    ).all()
    visible = rows[:12]
    if data.kind == "public_news":
        from app.services.phone_copies import verified

        checked = verified(db, row.owner_id, [item.id for item in visible])
        visible = [
            item
            for item in visible
            if item.id in checked
            and checked[item.id][1].text.replace("\n", " ") != checked[item.id][0].excerpt
        ]
    return spec.Candidates(
        version=row.version,
        kind=data.kind,
        offset=data.offset,
        more=len(rows) > 12 and data.offset <= 9_999_988,
        items=[
            spec.Candidate(id=key, version=version, title=label, intro_version=intro, updated_at=at)
            for key, version, label, intro, at in visible
            if label and label.strip() and not private_text(label)
        ],
    )


def original_grants(db, row):
    if row.legacy or not row.public_news:
        return {}
    return dict(
        db.execute(
            select(PhonePublicCopy.article_id, PhonePublicCopy.approval).filter_by(
                phone_id=row.phone_id, owner_id=row.owner_id
            )
        ).all()
    )


def clear_originals(db, owner, key):
    db.execute(delete(PhonePublicCopy).filter_by(phone_id=key, owner_id=owner))


def clear(db, owner, key):
    clear_originals(db, owner, key)
    db.execute(delete(PhoneSummary).filter_by(phone_id=key, owner_id=owner))


def change(db, row, data):
    # active() has already checked ownership, expiry and the submitted version.
    # Moving off legacy read is an actual policy change even with identical switches.
    if (
        not row.legacy
        and row.public_news == data.public_news
        and row.research == data.research
        and row.projects == data.projects
    ):
        return view(db, row)
    if row.legacy or not row.public_news or not data.public_news:
        clear_originals(db, row.owner_id, row.phone_id)
    row.legacy = False
    row.public_news = data.public_news
    row.research = data.research
    row.projects = data.projects
    for s in records(db, row):
        if not (row.research if s.entry_id else row.projects):
            db.delete(s)
    row.touch()
    db.flush()
    return view(db, row)


def single_setting(db, row, data):
    # A legacy brief cannot silently become a set of grants. Moving to the
    # new policy and enabling a category are always separate owner decisions.
    settings = dict(public_news=False, research=False, projects=False)
    if data.setting == "upgrade":
        if not row.legacy or data.enabled:
            raise conflict()
    else:
        if row.legacy or getattr(row, data.setting) == data.enabled:
            raise conflict()
        settings = {name: getattr(row, name) for name in settings}
        settings[data.setting] = data.enabled
    return change(
        db, row, spec.PhoneScopeChange(version=data.version, confirm=data.confirm, **settings)
    )


def withdraw_project_summaries(db, owner, key):
    # An introduction has its own independent revision. Invalidate only these
    # cards, including a phone request whose read snapshot predates the change.
    target = (PhoneSummary.owner_id == owner, PhoneSummary.project_id == key)
    affected = select(PhoneSummary.phone_id).where(*target)
    for scope in db.scalars(
        select(PhoneScope).where(PhoneScope.owner_id == owner, PhoneScope.phone_id.in_(affected))
    ):
        scope.touch()
    db.execute(delete(PhoneSummary).where(*target))


def _flat(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def _copied(text, originals, names):
    sample = _flat(text)
    if not sample or any(name and name in sample for name in map(_flat, names)):
        return True
    for original in originals:
        if not original:
            continue
        if text in original or (len(original) >= 4 and original in text):
            return True
        if len(sample) >= 12 and sample in _flat(original):
            return True
        for paragraph in original.splitlines():
            normalized = _flat(paragraph)
            if len(normalized) >= 6 and normalized in sample:
                return True
    return False


def _check_source(db, row, data):
    project = data.kind == "projects"
    if row.legacy or not (row.projects if project else row.research):
        raise conflict()
    source = owned(db, Project if project else Entry, row.owner_id, data.source_id, data.source_version)
    if project:
        intro = db.scalar(select(ProjectIntro).filter_by(owner_id=row.owner_id, project_id=source.id))
        if source.state != "active" or data.intro_version != (intro.version if intro else 0):
            raise conflict()
        names = (source.name,)
        originals = (
            source.name,
            source.stage,
            source.next_step,
            source.risk,
            intro.intro if intro else "",
        )
    else:
        if source.missing or source.category not in (
            "report",
            "question",
            "investigation",
            "competitor",
        ):
            raise conflict()
        now = effective(source)
        names = (source.title, now["title"])
        originals = (source.title, source.body, now["title"], now["body"])
    if unsafe(data.summary) or _copied(data.summary, originals, names):
        raise AppError("summary_unsafe", "请改写为脱敏摘要，勿含原文、项目名称、地址或账号。", 422)


def _review(db, row, data):
    _check_source(db, row, data)
    old = records(db, row)
    live = current(db, row, old)
    project = data.kind == "projects"
    discard = []
    replaces = False
    for item in old:
        if item not in live:
            discard.append(item)
        elif (item.project_id if project else item.entry_id) == data.source_id:
            replaces = True
            discard.append(item)
        elif item.summary == data.summary:
            raise conflict()
    if len(old) - len(discard) >= 20:
        raise AppError("summary_limit", "每台设备最多保留二十条授权摘要，请先移除旧条目。", 409)
    # A check for accidental draft changes, never an authorization substitute.
    key = digest(
        "phone.summary.preview.v1",
        row.owner_id,
        row.phone_id,
        row.version,
        data.kind,
        data.source_id,
        data.source_version,
        data.intro_version,
        data.summary,
        replaces,
    )
    card = spec.SummaryPreview(
        title="项目摘要" if project else "研究摘要",
        summary=data.summary,
        replaces=replaces,
        preview_id=key,
    )
    return card, discard


def preview(db, row, data):
    card, _ = _review(db, row, data)
    return card


def share(db, row, data):
    card, discard = _review(db, row, data)
    require_preview = (
        data.intro_version
        or data.preview_id is not None
        or any(s.progress is not None and s.project_id == data.source_id for s in discard)
    )
    if require_preview and data.preview_id != card.preview_id:
        raise conflict()
    for item in discard:
        db.delete(item)
    db.flush()
    db.add(
        PhoneSummary(
            owner_id=row.owner_id,
            phone_id=row.phone_id,
            source_version=data.source_version,
            intro_version=data.intro_version,
            project_id=data.source_id if data.kind == "projects" else None,
            entry_id=data.source_id if data.kind == "research" else None,
            summary=card.summary,
        )
    )
    row.touch()
    db.flush()
    return view(db, row)


def remove(db, row, key):
    item = owned(db, PhoneSummary, row.owner_id, key)
    if item.phone_id != row.phone_id:
        raise AppError("not_found", "找不到这条摘要。", 404)
    db.delete(item)
    row.touch()
    db.flush()
    return view(db, row)


def resolve(db, phone):
    row = scope_row(db, phone)
    result = Scope(row.legacy, row.public_news, row.research, row.projects, row.version)
    if row.legacy:
        return result
    result.original_grants = original_grants(db, row)
    if result.original_grants:
        result.original_device = row.phone_id
    for item in current(db, row):
        if item.progress is not None:
            result.progress_cards.append(
                progress.PhoneProgressCard.model_validate(item.progress["card"])
            )
        elif item.entry_id:
            result.research_items.append(
                ReadingItem(
                    state="available",
                    category="report",
                    title="研究摘要",
                    excerpt=item.summary,
                    published_at=item.created_at,
                )
            )
        elif item.project_id:
            result.project_items.append(
                Action(
                    name="项目摘要",
                    stage=item.summary,
                    next_step="",
                    due=None,
                    risk="",
                    changed=False,
                    confirmed_at=item.created_at,
                )
            )
    return result


def _clocks(db, owner, ids):
    # The pending set may become empty again without changing Project.version.
    # Include closed rows too. Keep reads bounded to a single grouped query and
    # never load source evidence or project text to build the mobile page.
    if not ids:
        return {}
    statement = (
        select(
            Proposal.project_id, func.count(), func.sum(Proposal.version), func.max(Proposal.updated_at)
        )
        .where(Proposal.owner_id == owner, Proposal.project_id.in_(ids))
        .group_by(Proposal.project_id)
    )
    return {k: (count, versions, latest) for k, count, versions, latest in db.execute(statement)}


def _binding(owner, phone_id, project_id, version, intro_version, clock, card):
    return digest(
        "phone.progress.approval.v1", owner, phone_id, project_id, version, intro_version, clock, card
    )


def _valid_card(item, clock):
    if item.progress is None:
        return bool(item.summary) and not unsafe(item.summary)
    if (
        not item.project_id
        or item.summary
        or not isinstance(item.progress, dict)
        or set(item.progress) != {"card", "binding"}
    ):
        return False
    try:
        card = progress.PhoneProgressCard.model_validate(item.progress["card"])
    except ValidationError:
        return False
    if any(unsafe(text) for text in _progress_text(card)):
        return False
    return item.progress["binding"] == _binding(
        item.owner_id,
        item.phone_id,
        item.project_id,
        item.source_version,
        item.intro_version,
        clock,
        card.model_dump(mode="json", exclude_none=True),
    )


def _progress_text(card):
    return [card.alias, card.stage, card.latest, card.next, *(line for _, line in card.history)]


def project_page(scope):
    # Never infer values from a text-only summary or a legacy full-brief grant.
    return progress.PhoneProjectsPage(
        items=sorted(scope.progress_cards, key=lambda card: (card.updated, card.alias), reverse=True)
    )


def progress_view(db, row):
    return progress.PhoneProgressApprovals(
        version=row.version,
        items=[
            progress.PhoneProgressApproval(
                id=i.id,
                source_id=i.project_id,
                source_version=i.source_version,
                intro_version=i.intro_version,
                progress=i.progress["card"],
            )
            for i in current(db, row)
            if i.progress is not None
        ],
    )


def _selected_project(db, row, data):
    if row.legacy or not row.projects:
        raise conflict()
    source = owned(db, Project, row.owner_id, data.source_id, data.source_version)
    intro = db.scalar(select(ProjectIntro).filter_by(owner_id=row.owner_id, project_id=source.id))
    if source.state != "active" or data.intro_version != (intro.version if intro else 0):
        raise conflict()
    views = projects.pending_views(db, row.owner_id, source.id)
    versions = reading_index._scope_versions(source, [c for c, _ in views.values()])
    return source, intro, versions


def progress_selection(db, row, data):
    _, _, versions = _selected_project(db, row, data)
    return spec.ProgressSelection(**data.model_dump(), scope_versions=versions)


def progress_review(db, row, data):
    source, intro, versions = _selected_project(db, row, data)
    if versions != data.scope_versions.model_dump():
        raise conflict()
    originals = (
        source.name,
        source.next_step,
        source.risk,
        intro.intro if intro else "",
        source.stage if len(source.stage) >= 6 else "",
    )
    texts = _progress_text(data.progress)
    if any(unsafe(t) or _copied(t, originals, (source.name,)) for t in texts if t):
        raise AppError("summary_unsafe", "请使用别名和脱敏进度，勿含项目名称、原文、地址或账号。", 422)
    old = records(db, row)
    live = current(db, row, old)
    discard = [item for item in old if item not in live or item.project_id == source.id]
    replaces = any(item.project_id == source.id for item in live)
    if any(
        item not in discard
        and item.progress is not None
        and _flat(item.progress["card"]["alias"]) == _flat(data.progress.alias)
        for item in live
    ):
        raise AppError("alias_taken", "这台设备已有同名项目，请换一个别名。", 409)
    if len(old) - len(discard) >= 20:
        raise AppError("summary_limit", "每台设备最多保留二十条授权摘要，请先移除旧条目。", 409)
    clock = _clocks(db, row.owner_id, [source.id]).get(source.id)
    card = data.progress.model_dump(mode="json", exclude_none=True)
    binding = _binding(
        row.owner_id, row.phone_id, source.id, source.version, data.intro_version, clock, card
    )
    preview = progress.PhoneProgressPreview(
        progress=data.progress,
        replaces=replaces,
        preview_id=digest("phone.progress.preview.v1", row.version, versions, binding, replaces),
    )
    return preview, discard, {"card": card, "binding": binding}


def approve_progress(db, row, data):
    card, discard, approved = progress_review(db, row, data)
    if data.preview_id != card.preview_id:
        raise conflict()
    for item in discard:
        db.delete(item)
    db.flush()
    # Keep plain-text and structured visibility disjoint on older clients.
    db.add(
        PhoneSummary(
            owner_id=row.owner_id,
            phone_id=row.phone_id,
            project_id=data.source_id,
            source_version=data.source_version,
            intro_version=data.intro_version,
            summary="",
            progress=approved,
        )
    )
    row.touch()
    db.flush()
    return progress_view(db, row)
