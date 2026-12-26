"""One explicitly approved short report. A model never supplies text, source or position."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.library import Entry, ProjectLink
from app.models.topic_review import TopicReview, TopicReviewMode
from app.repositories import sessions
from app.repositories.owned import writing
from app.schemas import topic_review as spec
from app.schemas.retrieval import Hit
from app.services import library, provenance, topic_signal
from app.tools import accounts
from app.tools.documents import protect_credentials

MESSAGES = {
    "pending": "正在核对报告。",
    "accepted": "报告里有检索效果的实测记录，可回到原文核对。",
    "rejected": "这份报告未能提供检索效果的实测依据。",
    "cancelled": "已取消，不引用这份报告。",
    "unavailable": "暂时无法核实，保留原文。",
}
FIELDS = tuple(spec.Target.model_fields)
LIMIT = 4
SCAN = 64


def _hash(*values):
    return sha256("\0".join(str(v) for v in values).encode()).hexdigest()


def target(row):
    return spec.Target(**{f: getattr(row, f) for f in FIELDS})


def anchor(row):
    return _hash(
        "topics.review.v1",
        row.owner_id,
        row.project_id,
        row.project_version,
        row.entry_id,
        row.entry_version,
        row.link_id,
        row.edition_id,
        row.binding,
    )


def stamp(row):
    return _hash(anchor(row), row.request_id, row.instance, row.status)


def set_status(row, status):
    row.status = status
    row.fingerprint = stamp(row)


def eligible(state, binding):
    return state.topic_selector is not None and binding in state.topic_allowlist


@dataclass(frozen=True)
class Source:
    row: TopicReview
    body: str
    title: str
    proof: object


def source(db, owner, ref):
    item = db.execute(
        select(Entry, ProjectLink.id)
        .join(ProjectLink, Entry.id == ProjectLink.entry_id)
        .where(
            Entry.owner_id == owner,
            ProjectLink.owner_id == owner,
            ProjectLink.project_id == ref.project_id,
            Entry.id == ref.entry_id,
            Entry.version == ref.entry_version,
            Entry.missing == "",
            Entry.category.in_(("report", "competitor", "investigation")),
        )
    ).one_or_none()
    if item is None:
        raise conflict()
    entry, link = item
    proof = provenance.evidence(db, owner, entry.id, version=entry.version)
    if (
        proof.body.kind != "original"
        or not proof.body.edition_id
        or not any(s.relation == "supports" for s in proof.sources)
    ):
        raise conflict()
    doc = library.effective(entry)
    try:
        digest = topic_signal.binding(doc["body"])
    except ValueError:
        raise AppError("invalid_report", "请选用有原件支持的单段短报告。", 422) from None
    row = TopicReview(
        owner_id=owner,
        **target(ref).model_dump(),
        link_id=link,
        edition_id=proof.body.edition_id,
        binding=digest,
    )
    return Source(row, doc["body"], doc["title"], proof)


def find(db, owner, request_id):
    row = db.scalar(
        select(TopicReview).where(TopicReview.owner_id == owner, TopicReview.request_id == request_id)
    )
    if row is not None and row.fingerprint != stamp(row):
        raise conflict()
    return row


def reserve(db, src, request_id, instance):
    row = src.row
    if db.scalar(
        select(TopicReview.id).filter_by(
            owner_id=row.owner_id,
            **target(row).model_dump(),
            edition_id=row.edition_id,
            link_id=row.link_id,
        )
    ):
        raise conflict()
    # Keep this switch when the last reviewed entry is deleted. Only removing
    # the project may return it to the unreviewed state.
    if db.get(TopicReviewMode, {"owner_id": row.owner_id, "project_id": row.project_id}) is None:
        db.add(TopicReviewMode(owner_id=row.owner_id, project_id=row.project_id))
    row.request_id = request_id
    row.instance = instance
    set_status(row, "pending")
    db.add(row)
    db.flush()
    return row.id


def view(row, instance):
    if row.status == "pending" and row.instance != instance:
        set_status(row, "unavailable")
    return spec.Result(
        **target(row).model_dump(),
        request_id=row.request_id,
        status=row.status,
        message=MESSAGES[row.status],
    )


def approved(db, owner, card):
    """None preserves the legacy planner. A reviewed project uses only confirmed original reports."""
    rows = select(TopicReview).filter_by(owner_id=owner, project_id=card["id"])
    if db.get(TopicReviewMode, {"owner_id": owner, "project_id": card["id"]}) is None:
        return None, False
    query = (
        rows.join(ProjectLink, ProjectLink.id == TopicReview.link_id)
        .join(Entry, Entry.id == TopicReview.entry_id)
        .where(
            TopicReview.project_version == card["version"],
            TopicReview.status == "accepted",
            Entry.version == TopicReview.entry_version,
            ProjectLink.entry_id == Entry.id,
            ProjectLink.project_id == card["id"],
            ProjectLink.owner_id == owner,
            Entry.owner_id == owner,
        )
        .order_by(TopicReview.created_at.desc(), TopicReview.id)
        .limit(SCAN + 1)
    )
    accepted = []
    items = list(db.scalars(query))
    more = len(items) > SCAN
    for row in items[:SCAN]:
        try:
            src = source(db, owner, row)
        except AppError:
            continue
        if stamp(row) != row.fingerprint or anchor(src.row) != anchor(row):
            continue
        hit = Hit(
            id=row.entry_id,
            version=row.entry_version,
            title=src.title,
            edition_id=row.edition_id,
            quote=src.body,
            start=0,
            end=len(src.body),
            kind="result",
            match="semantic",
            evidence=src.proof,
            folded_ids=[],
        )
        accepted.append(
            {
                "hit": hit.model_dump(),
                "current": {
                    "id": row.entry_id,
                    "version": row.entry_version,
                    "project_ids": [card["id"]],
                    "body": src.body,
                    "missing": "",
                },
            }
        )
    return accepted, more


@dataclass(frozen=True)
class Task:
    owner: str
    request_id: str
    claim: str
    expected: str


def fail(state, task):
    with writing(state.db) as db:
        row = find(db, task.owner, task.request_id)
        if row and row.id == task.claim and row.status == "pending":
            set_status(row, "unavailable")


def run(state, task, token, selector):
    from app.services.project_topics import review_target

    @contextmanager
    def current():
        with writing(state.db) as db:
            cfg = state.config.read()
            if sessions.active_owner(db, token, cfg.invite) != task.owner:
                raise conflict()
            with protect_credentials(cfg):
                row = find(db, task.owner, task.request_id)
                if (
                    not row
                    or row.id != task.claim
                    or row.status != "pending"
                    or state.topic_instance != row.instance
                    or anchor(row) != task.expected
                    or not eligible(state, row.binding)
                    or state.topic_selector is not selector
                ):
                    raise conflict()
                src = review_target(db, task.owner, row, state.scheduler.clock())
                if anchor(src.row) != task.expected:
                    raise conflict()
                yield row, src

    def fresh():
        with current():
            pass

    try:
        with current() as (_, src):
            payload = topic_signal.payload(src.body)
        with accounts.guard_dispatch(fresh):
            raw = selector(topic_signal.SYSTEM, payload)
        use = topic_signal.parse(raw)
        with current() as (row, _):
            set_status(row, "accepted" if use else "rejected")
    except Exception:
        fail(state, task)
    finally:
        state.topic_capacity.release()
