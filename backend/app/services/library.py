"""Queryable local material with separate source revisions and user corrections."""

import re
from collections import defaultdict
from pathlib import Path

from sqlalchemy import func, literal_column, or_, select
from sqlalchemy import true as sql_true

from app.core.errors import AppError
from app.models.library import Edition, Entry, Origin, Project, ProjectLink, Suppression, now_ms, uid
from app.repositories.audit import log
from app.repositories.owned import all_for, owned
from app.schemas.library import Card, Detail, LibraryPage, Revision, RevisionBody, Trace
from app.services import news
from app.services.research import Research, digest, normalized, tags_for
from app.tools.documents import ReadIssue, private_text


def effective(row):
    return {key: row.edits.get(key, getattr(row, key)) for key in ("title", "category", "body", "tags")}


def revision(db, row, reason, observed, *, manual=False):
    values = effective(row) if manual else vars(row)
    db.add(
        Edition(
            owner_id=row.owner_id,
            entry_id=row.id,
            title=values["title"],
            category=values["category"],
            body=values["body"],
            digest=row.digest,
            reason=reason,
            observed_at=observed,
        )
    )


def suppressed(db, owner, keys):
    return (
        db.scalar(
            select(Suppression.id).where(
                Suppression.owner_id == owner, Suppression.fingerprint.in_(keys)
            )
        )
        is not None
    )


def put(
    db,
    owner,
    *,
    source_id,
    kind,
    identity,
    locator,
    category,
    title,
    body,
    observed,
    published=None,
    missing="",
    size=0,
):
    is_question = category == "question"
    content_hash = (
        digest("report", normalized(body)) if not is_question else digest("qa", title, body, missing)
    )
    if suppressed(db, owner, [identity] if is_question else [identity, content_hash]):
        return "removed", None
    if (
        not title
        or len(title) > 300
        or private_text(title)
        or private_text(body)
        or private_text(locator)
    ):
        raise ReadIssue("sensitive")
    reference = db.scalar(
        select(Origin).where(Origin.owner_id == owner, Origin.fingerprint == identity)
    )
    row = owned(db, Entry, owner, reference.entry_id) if reference else None
    if reference:
        if reference.digest == content_hash:
            return "duplicates", row
        if observed < reference.observed_at and kind != "manual":
            return "ignored", row
        if is_question and row.body and not body:
            return "ignored", row
        if not is_question:
            # Preserve the first recorded file as the version lineage. Later copies still
            # identify their edition by digest. Fork only when one of those copies diverges.
            primary = db.scalar(
                select(Origin.id)
                .where(Origin.owner_id == owner, Origin.entry_id == row.id)
                .order_by(Origin.created_at, literal_column("rowid"))
                .limit(1)
            )
            if primary != reference.id:
                row.touch()
                row = None
    outcome = "updated"
    if row is None and not is_question:
        row = db.scalar(
            select(Entry).where(
                Entry.owner_id == owner, Entry.category != "question", Entry.digest == content_hash
            )
        )
        if row:
            row.touch()
            outcome = "duplicates"
    if row is None:
        row = Entry(
            owner_id=owner,
            title=title,
            body=body,
            category=category,
            digest=content_hash,
            published_at=published or observed,
            missing=missing,
            tags=tags_for(title, body),
        )
        db.add(row)
        db.flush()
        revision(db, row, "import", observed)
        outcome = "added"
    elif outcome == "updated":
        reason = "answer" if is_question and body and not row.body else "update"
        row.title, row.body, row.category = title, body, category
        row.digest, row.missing = content_hash, missing
        row.tags = tags_for(title, body)
        row.touch()
        revision(db, row, reason, observed)
    if reference is None:
        reference = Origin(owner_id=owner, source_id=source_id, kind=kind, fingerprint=identity)
        db.add(reference)
    reference.entry_id = row.id
    reference.locator, reference.digest, reference.observed_at, reference.size = (
        locator,
        content_hash,
        observed,
        size,
    )
    db.flush()
    return outcome, row


def put_research(db, owner, source, record: Research, *, filename=""):
    kind = source.kind.split("_")[0]
    key = digest("question", source.identity, record.thread, record.turn)
    label = ("Orca" if kind == "orca" else "Grok Bot") if kind in ("orca", "grok") else source.label
    if source.kind.endswith("_export"):
        label += " · " + Path(source.location).name[:145]
    elif filename and source.kind in ("ai_file", "ai_folder"):
        label += " · " + filename[:112]
    outcome, row = put(
        db,
        owner,
        source_id=source.id,
        kind=kind,
        identity=key,
        locator=f"{label} · 会话 {record.thread[:7]} / 轮次 {key[:7]}",
        title=record.title,
        body=record.body,
        published=record.at or now_ms(),
        observed=record.answer_at or record.at or now_ms(),
        category="question",
        missing=record.missing,
    )
    if row and record.project and source.kind.endswith("_export"):
        from app.services.projects import candidate_hint

        candidate_hint(db, owner, record.project, source.identity, record.thread)
    return outcome


def put_report(db, owner, filename, text, size, *, source=None, stamp=None, category=None):
    title = Path(filename).stem
    headline = text.splitlines()[0].lstrip("# ").strip()
    if text.startswith("#") and headline and len(headline) <= 160:
        title = headline
    if category is None:
        cues = filename + " " + text[:400]
        category = (
            "competitor"
            if re.search(r"竞品|竞对|竞争对手|competitive analysis|competitor", cues, re.I)
            else "investigation"
            if re.search(r"项目调研|调研报告|用户研究|访谈报告|调研纪要|project research", cues, re.I)
            else "report"
        )
    return put(
        db,
        owner,
        source_id=source.id if source else None,
        kind="reports" if source else "manual",
        identity=digest("file", source.identity if source else "manual", filename),
        locator=(source.label + " · " + filename)[:200]
        if source and source.kind in ("ai_file", "ai_folder")
        else filename,
        title=title[:300],
        category=category,
        body=text,
        observed=stamp or now_ms(),
        size=size,
    )


def put_daily(db, owner, source, report, now):
    from app.tools import daily

    key = digest("delivery", source.identity, daily.day(report.at), report.ref)
    text = daily.without_operations(report.text)
    if not daily.parts(text, report.at, now):
        return "filtered"
    outcome, row = put(
        db,
        owner,
        source_id=source.id,
        kind="grok_daily",
        identity=key,
        locator="Grok Bot · " + daily.day(report.at) + " · " + key[:7],
        category="report",
        title=report.title,
        body=text,
        observed=now,
        published=report.at,
        size=len(text.encode("utf-8")),
    )
    if row:
        news.reconcile(db, owner, row, effective(row)["body"], now)
    return outcome


def excerpt(text, query):
    if text.startswith("#") and "\n" in text:
        # List cards already display the heading. Leave the raw source untouched in detail and editions.
        text = text.partition("\n")[2].strip() or text
    if not text:
        return ""
    index = text.casefold().find(query.casefold()) if query else -1
    start = max(0, index - 60)
    return (
        ("…" if start else "")
        + " ".join(text[start : start + 230].split())
        + ("…" if start + 230 < len(text) else "")
    )


def cards(db, owner, entries, query=""):
    if not entries:
        return []
    ids = [row.id for row in entries]
    groups = {row.group_id for row in entries if row.group_id}
    origins, projects, related = defaultdict(list), defaultdict(list), defaultdict(list)
    for r in all_for(db, Origin, owner, Origin.entry_id.in_(ids)):
        origins[r.entry_id].append(
            Trace(source=r.kind, locator=r.locator, observed_at=r.observed_at, size=r.size)
        )
    for r in all_for(db, ProjectLink, owner, ProjectLink.entry_id.in_(ids)):
        projects[r.entry_id].append(r.project_id)
    if groups:
        for group, key in db.execute(
            select(Entry.group_id, Entry.id).where(Entry.owner_id == owner, Entry.group_id.in_(groups))
        ):
            related[group].append(key)
    result = []
    for row in entries:
        data = effective(row)
        result.append(
            Card(
                id=row.id,
                version=row.version,
                category=data["category"],
                title=data["title"],
                excerpt=excerpt(data["body"], query),
                missing=row.missing if not data["body"] else "",
                tags=data["tags"],
                favorite=row.favorite,
                corrected=bool(row.edits),
                published_at=row.published_at,
                updated_at=row.updated_at,
                created_at=row.created_at,
                sources=origins[row.id],
                project_ids=projects[row.id],
                group_id=row.group_id,
                related=[x for x in related[row.group_id] if x != row.id],
            )
        )
    return result


def lookup_terms(query):
    """Look up a simple concept question on demand. Never persist a profile or a second answer."""
    value = query.strip()
    found = re.fullmatch(
        r"(?:请问\s*)?(?:(?:什么是|何为|解释一下|what is\s+)\s*(.{1,60}?)|(.{1,60}?)\s*(?:是什么(?:意思)?|是什么意思|指什么|的概念))\s*[？?。]?",
        value,
        re.I,
    )
    if found:
        term = (found[1] or found[2]).strip(" ‘“”’「」")
        if re.fullmatch(r"[\w .+#-]{1,60}", term):
            return term
    return value


def search(
    db,
    owner,
    *,
    q="",
    category=None,
    source=None,
    project_id=None,
    tag="",
    favorite=False,
    missing=False,
    offset=0,
    limit=30,
):
    q = lookup_terms(q)
    filters = [Entry.owner_id == owner]
    title = func.coalesce(func.json_extract(Entry.edits, "$.title"), Entry.title)
    body = func.coalesce(func.json_extract(Entry.edits, "$.body"), Entry.body)
    tags = func.coalesce(func.json_extract(Entry.edits, "$.tags"), Entry.tags)
    if category:
        filters.append(
            func.coalesce(func.json_extract(Entry.edits, "$.category"), Entry.category) == category
        )
    if source:
        filters.append(
            Entry.id.in_(select(Origin.entry_id).where(Origin.owner_id == owner, Origin.kind == source))
        )
    if project_id:
        owned(db, Project, owner, project_id)
        filters.append(
            Entry.id.in_(
                select(ProjectLink.entry_id).where(
                    ProjectLink.owner_id == owner, ProjectLink.project_id == project_id
                )
            )
        )
    if favorite:
        filters.append(Entry.favorite.is_(True))
    if missing:
        filters.extend([Entry.category == "question", body == ""])
    tags_table = func.json_each(tags).table_valued("value").alias("item_tags")
    if tag:
        filters.append(
            select(1).select_from(tags_table).where(tags_table.c.value == tag).correlate(Entry).exists()
        )
    for word in q.split()[:8]:
        filters.append(
            or_(
                title.icontains(word, autoescape=True),
                body.icontains(word, autoescape=True),
                select(1)
                .select_from(tags_table)
                .where(tags_table.c.value.icontains(word, autoescape=True))
                .correlate(Entry)
                .exists(),
                Entry.id.in_(
                    select(Origin.entry_id).where(
                        Origin.owner_id == owner, Origin.locator.icontains(word, autoescape=True)
                    )
                ),
            )
        )
    statement = select(Entry).where(*filters)
    # Present grouped copies as one result without destroying their sources or editions.
    ranked = (
        select(
            Entry.id,
            func.row_number()
            .over(
                partition_by=func.coalesce(Entry.group_id, Entry.id),
                order_by=(Entry.updated_at.desc(), Entry.id),
            )
            .label("r"),
        )
        .where(*filters)
        .subquery()
    )
    chosen = select(ranked.c.id).where(ranked.c.r == 1)
    total = db.scalar(select(func.count()).select_from(chosen.subquery()))
    subset = list(
        db.scalars(
            statement.where(Entry.id.in_(chosen))
            .order_by(Entry.updated_at.desc(), Entry.id)
            .offset(offset)
            .limit(limit)
        )
    )
    available = db.scalars(
        select(tags_table.c.value)
        .select_from(Entry)
        .join(tags_table, sql_true())
        .where(Entry.owner_id == owner)
        .distinct()
        .order_by(tags_table.c.value)
        .limit(100)
    )
    return LibraryPage(
        items=cards(db, owner, subset, q.split()[0] if q.split() else ""),
        total=total,
        offset=offset,
        available_tags=list(available),
    )


def detail(db, owner, key):
    row = owned(db, Entry, owner, key)
    card = cards(db, owner, [row])[0]
    versions = db.scalars(
        select(Edition)
        .where(Edition.owner_id == owner, Edition.entry_id == key)
        .order_by(Edition.created_at.desc(), Edition.id.desc())
        .limit(100)
    )
    return Detail(
        **card.model_dump(),
        body=effective(row)["body"],
        versions=[Revision.model_validate(x, from_attributes=True) for x in versions],
    )


def edition_body(db, owner, key, edition_id):
    row = owned(db, Edition, owner, edition_id)
    if row.entry_id != key:
        raise AppError("not_found", "找不到这份原文。", 404)
    return RevisionBody.model_validate(row, from_attributes=True)


def edit(db, owner, key, data):
    row = owned(db, Entry, owner, key, data.version)
    patch = data.model_dump(exclude_none=True, exclude={"confirm", "version"})
    if not patch:
        raise AppError("empty_edit", "请先修改内容。", 422)
    if "favorite" in patch:
        row.favorite = patch.pop("favorite")
    if "category" in patch and row.category == "question":
        raise AppError("invalid_category", "研究问答不能改成报告。", 422)
    if "tags" in patch:
        patch["tags"] = list(dict.fromkeys(patch["tags"]))
    if "body" in patch and not patch["body"]:
        raise AppError("empty_body", "正文不能为空。", 422)
    if patch:
        if any(
            private_text(v)
            for v in [patch.get("body", ""), patch.get("title", ""), *patch.get("tags", [])]
        ):
            raise AppError("unsafe_content", "请先移除疑似凭据。", 422)
        row.edits = {**row.edits, **patch}
        revision(db, row, "manual", now_ms(), manual=True)
    if "body" in patch and db.scalar(
        select(Origin.id).where(
            Origin.owner_id == owner, Origin.entry_id == row.id, Origin.kind == "grok_daily"
        )
    ):
        news.reconcile(db, owner, row, effective(row)["body"], now_ms())
    row.touch()
    log(db, owner, "library_edit", "ok", key)
    db.flush()
    return detail(db, owner, key)


def link(db, owner, key, data):
    row = owned(db, Entry, owner, key, data.version)
    project = owned(db, Project, owner, data.project_id)
    if data.linked and project.state == "candidate":
        raise AppError("not_followed", "请先在项目跟进中选定这个项目。", 409)
    rel = db.scalar(
        select(ProjectLink).where(
            ProjectLink.owner_id == owner,
            ProjectLink.entry_id == key,
            ProjectLink.project_id == project.id,
        )
    )
    if data.linked and rel is None:
        db.add(ProjectLink(owner_id=owner, entry_id=key, project_id=project.id))
    elif not data.linked and rel:
        db.delete(rel)
    row.touch()
    log(db, owner, "library_link", "linked" if data.linked else "unlinked", key)
    db.flush()
    return detail(db, owner, key)


def tidy_group(db, owner, group_id):
    if not group_id:
        return
    db.flush()
    others = list(all_for(db, Entry, owner, Entry.group_id == group_id))
    if len(others) == 1:
        others[0].group_id = None
        others[0].touch()


def regroup(db, owner, key, data):
    row = owned(db, Entry, owner, key, data.version)
    old = row.group_id
    if data.other_id:
        target = owned(db, Entry, owner, data.other_id, data.other_version)
        if row.id == target.id:
            raise AppError("identical", "请选择另一条记录。", 422)
        group_id = target.group_id or uid()
        target.group_id = group_id
        target.touch()
        row.group_id = group_id
    else:
        row.group_id = None
    row.touch()
    if old != row.group_id:
        tidy_group(db, owner, old)
    log(db, owner, "library_group", "attached" if row.group_id else "detached", key)
    db.flush()
    return detail(db, owner, key)


def remove(db, owner, key, version):
    row = owned(db, Entry, owner, key, version)
    suppress = {o.fingerprint for o in all_for(db, Origin, owner, Origin.entry_id == key)}
    if row.category != "question":
        suppress.update(e.digest for e in all_for(db, Edition, owner, Edition.entry_id == key))
    for value in suppress:
        if not suppressed(db, owner, [value]):
            db.add(Suppression(owner_id=owner, fingerprint=value))
    group_id = row.group_id
    news.detach(db, owner, key)
    db.delete(row)
    db.flush()
    tidy_group(db, owner, group_id)
    log(db, owner, "library_remove", "ok", key)
