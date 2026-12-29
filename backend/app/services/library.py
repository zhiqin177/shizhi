"""Queryable local material with separate source revisions and user corrections."""

import re
from collections import defaultdict
from pathlib import Path

from sqlalchemy import func, literal_column, select, tuple_
from sqlalchemy import true as sql_true

from app.core.errors import AppError
from app.models.library import Edition, Entry, Origin, Project, ProjectLink, Suppression, now_ms, uid
from app.models.reading import FavoriteRun
from app.repositories.audit import log
from app.repositories.owned import all_for, owned
from app.schemas.library import Card, Detail, LibraryPage, Revision, RevisionBody, RevisionPage, Trace
from app.schemas.retrieval import Filters
from app.services import news, provenance, research_content, research_visibility
from app.services.question_identity import QuestionIdentity
from app.services.report_identity import ReportIdentity, removal_marks
from app.services.research import Research, digest, tags_for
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


def _removal_hits(db, owner, keys):
    return set(
        db.scalars(
            select(Suppression.fingerprint).where(
                Suppression.owner_id == owner, Suppression.fingerprint.in_(keys)
            )
        )
    )


def suppressed(db, owner, keys):
    return bool(_removal_hits(db, owner, keys))


def _question_digest(title, body, missing, long_prompt_digest):
    if long_prompt_digest:
        return digest("qa-long-v1", title, long_prompt_digest, body, missing)
    return digest("qa", title, body, missing)


def _join_as_copy(db, owner, reference, target):
    # A pre-existing origin may predate every origin of the destination.
    # Keep the true receipt millisecond, especially at an issue cutoff.
    # Only renew the tie-break order when the move could displace the
    # destination's primary. IDs and source identities stay unchanged.
    first = db.scalar(
        select(func.min(Origin.created_at)).where(
            Origin.owner_id == owner, Origin.entry_id == target.id
        )
    )
    if first is None or reference.created_at > first:
        return
    reference.created_at = first
    db.connection().exec_driver_sql(
        "UPDATE library_origins SET rowid = (SELECT max(rowid) + 1 FROM library_origins) "
        "WHERE owner_id = ? AND id = ? AND entry_id = ?",
        (owner, reference.id, reference.entry_id),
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
    answer_at=0,
    legacy_keys=(),
    long_prompt_digest="",
    question_identity=None,
):
    is_question = category == "question"
    # An undated file can display its receipt time, but that time must
    # never order it ahead of a dated file from the same inbox.
    source_at = answer_at if is_question else observed
    if kind == "reports" and not observed:
        observed = now_ms()
    report = None if is_question else ReportIdentity(body)
    # A pre-2-7 deletion left no text with which to disambiguate its old key.
    keys = [identity]
    if report:
        body = report.body
        keys.extend(report.removal_keys)
    elif question_identity:
        keys.extend(question_identity.candidates)
    # Another entry's deleted history may include this live file's text.
    # Only an exact content mark can allow a replay, never a source or v1 mark.
    hits = _removal_hits(db, owner, keys)
    if identity in hits:
        return "removed", None
    replay_only = report and hits
    if replay_only and (kind not in ("manual", "reports") or hits != {report.exact}):
        return "removed", None
    if (
        report
        and report.flat_removal
        and suppressed(db, owner, [report.flat_removal])
        and (hits or not report.has_live_version(db, owner))
    ):
        return "removed", None
    if (
        not title
        or len(title) > 300
        or private_text(title)
        or private_text(body)
        or private_text(locator)
    ):
        raise ReadIssue("sensitive")
    if question_identity and question_identity.candidates:
        reference, uncertain = question_identity.resolve(db, owner, source_id, hits)
        if uncertain:
            return "ignored", None
    else:
        reference = db.scalar(
            select(Origin).where(Origin.owner_id == owner, Origin.fingerprint == identity)
        )
    if replay_only and (not reference or reference.source_id != source_id or reference.kind != kind):
        return "removed", None
    if is_question and legacy_keys and reference is None:
        # Only exact legacy fingerprints of the same source/thread/prompt
        # qualify. Never merge records based on title, body or a locator prefix.
        old = list(
            db.scalars(
                select(Origin).where(
                    Origin.owner_id == owner,
                    Origin.source_id == source_id,
                    Origin.fingerprint.in_(legacy_keys),
                )
            )
        )
        if len(old) > 1:
            raise ReadIssue("unknown_pair")
        if suppressed(db, owner, legacy_keys):
            if old:
                raise ReadIssue("unknown_pair")
            db.add(Suppression(owner_id=owner, fingerprint=identity))
            db.flush()
            return "removed", None
        if old:
            reference = old[0]
            reference.fingerprint, reference.locator = identity, locator
            db.flush()
    row = owned(db, Entry, owner, reference.entry_id) if reference else None
    if report:
        content_hash = report.exact
    else:
        content_hash = _question_digest(title, body, missing, long_prompt_digest)
        if question_identity and question_identity.record.multiple_message_prompts:
            # Keep the turn key, but distinguish a group label from a real
            # single prompt even when the visible title and answer match.
            group_hash = digest("qa-message-group-v1", content_hash)
            if (
                reference
                and reference.fingerprint == identity
                and not reference.observed_at
                and reference.digest == content_hash
                and row.missing == "ambiguous"
            ):
                # Only a fresh observation of this group can supply evidence
                # absent in an old pending edition. Leave its history intact.
                reference.digest = group_hash
                db.flush()
            content_hash = group_hash
        if (
            reference
            and question_identity
            and question_identity.candidates
            and reference.fingerprint != identity
        ):
            action = question_identity.flat_action(db, owner, kind, reference, row, content_hash)
            if action:
                # No project hints, clock changes or new identities on an
                # uncertain match or a read-only replay of legacy evidence.
                return action, None
            locator = reference.locator
        elif row and question_identity and reference.digest != content_hash:
            # Substitute only the prompt, including its filtered middle.
            # Compare against the imported answer, never the owner's edits.
            previous = _question_digest(title, row.body, row.missing, long_prompt_digest)
            if question_identity.prompt_conflict(reference, row, previous):
                if question_identity.replays_older_edition(db, owner, reference, content_hash):
                    return "ignored", row
                return "ignored", None
        if reference and long_prompt_digest and reference.digest == digest("qa", title, body, missing):
            # Pre-upgrade evidence cannot prove which middle was omitted.
            # Anchor only this origin on a fresh read. Do not invent a
            # edition or change the stored answer, edits or ordering clock.
            if answer_at < reference.observed_at:
                return "ignored", row
            if row and row.body and reference.digest == row.digest != content_hash:
                # Even under a personal correction, the original answer can
                # still be read by edition ID. Its proof has just changed.
                row.version += 1
            reference.digest = content_hash
            db.flush()
        if row and answer_at and answer_at == reference.observed_at:
            # Compare original evidence, never the owner's separate correction.
            # The same conflict in one export is already marked by pair().
            if row.title == title and row.body and body and reference.digest != content_hash:
                body, missing = "", "ambiguous"
                size = 0
                content_hash = _question_digest(title, body, missing, long_prompt_digest)
    if reference:
        duplicate = report.matches(db, reference, row) if report else reference.digest == content_hash
        if duplicate:
            # Only advance this origin. A copy may still point to an older
            # edition, and neither receipt time nor file mtime dates an answer.
            timed = kind == "reports" or (is_question and (bool(body) or missing == "ambiguous"))
            if timed and source_at > reference.observed_at:
                reference.observed_at = source_at
                db.flush()
            return "duplicates", row
        if replay_only:
            # The live origin did not replay its own edition. Do not attach,
            # restore or fork a suppressed version, even under a known name.
            return "removed", None
        if is_question:
            # An explicitly tied pair is a durable, unanswered revision.
            # A singleton replay, undated answer or lack of an answer cannot resolve it.
            pending = row.missing == "ambiguous" and reference.observed_at > 0
            tied = missing == "ambiguous" and answer_at > 0
            if pending and answer_at <= reference.observed_at:
                return "ignored", row
            if row.body and (not (body or tied) or answer_at < reference.observed_at):
                return "ignored", row
        elif source_at < reference.observed_at and kind != "manual":
            return "ignored", row
    outcome = "updated"
    is_copy = False
    if reference and report:
        # Preserve the first recorded file as the version lineage.
        primary = db.scalar(
            select(Origin.id)
            .where(Origin.owner_id == owner, Origin.entry_id == row.id)
            .order_by(Origin.created_at, literal_column("rowid"))
            .limit(1)
        )
        is_copy = primary != reference.id
    if report and (row is None or is_copy):
        # Prefer the copy's own original, never an edit or a weak key alone.
        # Resolve any other destination before mutating either entry: the
        # caller may catch an ambiguous report and commit its siblings.
        target = row
        if row is None or row.digest not in (report.exact, report.legacy) or row.body != body:
            target = report.find_entry(db, owner)
        if is_copy:
            # Date this association locally even when a backdated file catches
            # up to its own original. Ordinary replays already returned above.
            reference.created_at = max(reference.created_at, now_ms())
            if target is not row:
                row.touch()
                if target is not None:
                    _join_as_copy(db, owner, reference, target)
        row = target
        if row:
            row.touch()
            outcome = "duplicates"
    if report and row is not None and (kind == "grok_daily" or outcome == "updated"):
        # Resolve the target first. A rejected or skipped file must make no
        # writes. Check the previous delivery before changing body or origin.
        news.retire_unproven(db, owner, row.id)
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
        row.digest,
        source_at,
        size,
    )
    db.flush()
    return outcome, row


def put_research(db, owner, source, record: Research, *, filename="", on_ambiguous=None):
    kind = source.kind.split("_")[0]
    identity = QuestionIdentity(source, record)
    key = identity.key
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
        answer_at=record.answer_at,
        long_prompt_digest=record.long_prompt_digest,
        question_identity=identity,
        legacy_keys=identity.aliases,
        category="question",
        missing=record.missing,
    )
    if on_ambiguous and (
        (row is None and outcome == "ignored")
        or (row and row.missing == "ambiguous" and record.missing != "ambiguous")
    ):
        on_ambiguous(record)
    # Chat labels and session IDs are not project evidence. The collector handles
    # independently supplied folder inventories once per authorized export.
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
        observed=stamp or (0 if source else now_ms()),
        size=size,
    )


def put_daily(db, owner, source, report, now):
    from app.tools import daily

    key = digest("delivery", source.identity, daily.day(report.at), report.ref)
    text = daily.without_operations(report.text)
    if report.legacy_ref:
        # Keep a pre-upgrade deletion effective. Reuse the old origin only for
        # its own numbered delivery. This preserves amendments and user edits.
        old = digest("delivery", source.identity, daily.day(report.at), report.legacy_ref)
        if suppressed(db, owner, [old]):
            return "removed"
        prior = db.execute(
            select(Origin, Entry.title)
            .join(Entry, Entry.id == Origin.entry_id)
            .where(
                Origin.owner_id == owner,
                Entry.owner_id == owner,
                Origin.fingerprint == old,
            )
        ).first()
        if (
            prior
            and prior[1] == report.title
            and (report.part or ReportIdentity(text).matches(db, prior[0]))
        ):
            key = old
    if not daily.parts(text, report.at, now):
        return "filtered"
    if report.generated_heading:
        # Earlier JSON imports synthesized a branded heading in the stored
        # body. Respect their deletion marks and unchanged, same-grant
        # replays without rewriting the text, revisions or pin identities.
        old = ReportIdentity("# " + daily.LEGACY_TITLE + "\n" + text.partition("\n")[2])
        if suppressed(db, owner, old.removal_keys):
            return "removed"
        receipt = db.scalar(
            select(Origin).where(
                Origin.owner_id == owner, Origin.source_id == source.id, Origin.fingerprint == key
            )
        )
        if receipt and old.matches(db, receipt):
            text = old.body
    outcome, row = put(
        db,
        owner,
        source_id=source.id,
        kind="grok_daily",
        identity=key,
        locator=provenance.daily_locator(source.kind, daily.day(report.at), key[:7]),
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


def reading_answer(data, missing):
    """Only the reading view treats a legacy control token as an absent reply."""
    body = data["body"]
    if data["category"] == "question" and research_content.placeholder(body):
        return "", "incomplete"
    return body, "" if body.strip() else (missing or "no_answer")


def cards(db, owner, entries, query="", *, readable_only=False):
    if not entries:
        return []
    ids = [row.id for row in entries]
    groups = {row.group_id for row in entries if row.group_id}
    origins, projects, related = defaultdict(list), defaultdict(list), defaultdict(list)
    for r, locator in provenance.traces(db, owner, Origin.entry_id.in_(ids)):
        origins[r.entry_id].append(
            # Undated answers have no ordering clock. Show the local receipt
            # time without writing that fallback back into the source.
            Trace(
                source=r.kind, locator=locator, observed_at=r.observed_at or r.created_at, size=r.size
            )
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
        body = data["body"]
        missing = row.missing if not body else ""
        if readable_only and data["category"] == "question":
            body, missing = reading_answer(data, row.missing)
            if body and not query:
                body = research_content.answer_lead(body)
        result.append(
            Card(
                id=row.id,
                version=row.version,
                category=data["category"],
                title=data["title"],
                excerpt=excerpt(body, query),
                missing=missing,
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


def search_filters(db, owner, options, *, history=False, readable_only=False):
    """Shared library scope. A selected historical edition supplies its own category and gap."""
    filters = [Entry.owner_id == owner]
    tags = func.coalesce(func.json_extract(Entry.edits, "$.tags"), Entry.tags)
    tags_table = func.json_each(tags).table_valued("value").alias("item_tags")
    category = func.coalesce(func.json_extract(Entry.edits, "$.category"), Entry.category)
    if options.category and not history:
        filters.append(category == options.category)
    if readable_only:
        title = func.coalesce(func.json_extract(Entry.edits, "$.title"), Entry.title)
        filters.append(research_visibility.eligible(category, title, effective_body()))
    if options.project_id:
        owned(db, Project, owner, options.project_id)
        filters.append(
            Entry.id.in_(
                select(ProjectLink.entry_id).where(
                    ProjectLink.owner_id == owner, ProjectLink.project_id == options.project_id
                )
            )
        )
    if options.favorite:
        filters.append(Entry.favorite.is_(True))
    if options.missing and not history:
        body = effective_body()
        if readable_only:
            filters.extend(
                [
                    category == "question",
                    (body == "") | (func.research_placeholder(func.substr(body, 1, 65)) == 1),
                ]
            )
        else:
            filters.extend([Entry.category == "question", body == ""])
    if options.tag:
        filters.append(
            select(1)
            .select_from(tags_table)
            .where(tags_table.c.value == options.tag)
            .correlate(Entry)
            .exists()
        )
    return filters, tags_table


def effective_body():
    return func.coalesce(func.json_extract(Entry.edits, "$.body"), Entry.body)


def available_tags(db, owner, tags_table):
    return list(
        db.scalars(
            select(tags_table.c.value)
            .select_from(Entry)
            .join(tags_table, sql_true())
            .where(Entry.owner_id == owner)
            .distinct()
            .order_by(tags_table.c.value)
            .limit(100)
        )
    )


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
    readable_only=False,
    offset=0,
    limit=30,
):
    options = Filters(
        category=category,
        source=source,
        project_id=project_id,
        tag=tag,
        favorite=favorite,
        missing=missing,
        offset=offset,
        limit=limit,
    )
    filters, tags_table = search_filters(db, owner, options, readable_only=readable_only)
    if q.strip():
        from app.services.retrieval import ranked_page

        return ranked_page(db, owner, q, options, filters, tags_table, readable_only=readable_only)
    if source:
        filters.append(provenance.matching_origin(owner, source, effective_body(), {}, {}))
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
            select(Entry)
            .where(Entry.owner_id == owner, Entry.id.in_(chosen))
            .order_by(Entry.updated_at.desc(), Entry.id)
            .offset(offset)
            .limit(limit)
        )
    )
    return LibraryPage(
        items=cards(db, owner, subset, readable_only=readable_only),
        total=total,
        offset=offset,
        available_tags=available_tags(db, owner, tags_table),
    )


HISTORY_LIMIT = 100


def _history(db, owner, key, before=None):
    # Keep the original order, including its tie-breaker. An ID from another
    # entry or owner must never act as a position in this entry's history.
    scope = (Edition.owner_id == owner, Edition.entry_id == key)
    order = tuple_(Edition.created_at, Edition.id)
    filters = list(scope)
    if before:
        stamp = db.scalar(select(Edition.created_at).where(*scope, Edition.id == before))
        if stamp is None:
            raise AppError("not_found", "找不到这份原文。", 404)
        filters.append(order < (stamp, before))
    # Fetch metadata only. Older bodies remain behind the single-version read.
    rows = db.execute(
        select(
            Edition.id,
            Edition.title,
            Edition.category,
            Edition.reason,
            Edition.observed_at,
            Edition.created_at,
        )
        .where(*filters)
        .order_by(Edition.created_at.desc(), Edition.id.desc())
        .limit(HISTORY_LIMIT)
    ).mappings()
    versions = [Revision.model_validate(r) for r in rows]
    more = False
    if len(versions) == HISTORY_LIMIT:
        last = versions[-1]
        older = select(Edition.id).where(*scope, order < (last.created_at, last.id))
        more = bool(db.scalar(select(older.exists())))
    return versions, more


def detail(db, owner, key):
    row = owned(db, Entry, owner, key)
    card = cards(db, owner, [row])[0]
    versions, more = _history(db, owner, key)
    return Detail(**card.model_dump(), body=effective(row)["body"], versions=versions, has_earlier=more)


def earlier_versions(db, owner, key, before):
    version = db.scalar(select(Entry.version).where(Entry.owner_id == owner, Entry.id == key))
    if version is None:
        raise AppError("not_found", "找不到这条记录。", 404)
    versions, more = _history(db, owner, key, before)
    return RevisionPage(id=key, version=version, versions=versions, has_earlier=more)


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
    if set(patch) == {"favorite"}:
        # The entry's optimistic version still advances. Only an uninterrupted run of
        # pure favorite toggles is harmless to previously saved reading positions.
        run = db.get(FavoriteRun, (row.id, owner))
        if run is None:
            run = FavoriteRun(entry_id=row.id, owner_id=owner, start_version=row.version)
            db.add(run)
        elif run.end_version != row.version:
            run.start_version = row.version
        run.end_version = row.version + 1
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
        if "body" in patch and row.category != "question":
            news.retire_unproven(db, owner, row.id)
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
    origins = list(all_for(db, Origin, owner, Origin.entry_id == key))
    suppress = {o.fingerprint for o in origins}
    if row.category != "question":
        # Re-key even legacy originals precisely at deletion time, while the
        # text still exists. A personal correction isn't an imported source.
        originals = select(Edition.body, Edition.digest).where(
            Edition.owner_id == owner, Edition.entry_id == key, Edition.reason != "manual"
        )
        suppress.update(removal_marks(origins, db.execute(originals).yield_per(32)))
    for value in suppress:
        if not suppressed(db, owner, [value]):
            db.add(Suppression(owner_id=owner, fingerprint=value))
    group_id = row.group_id
    news.detach(db, owner, key)
    db.delete(row)
    db.flush()
    tidy_group(db, owner, group_id)
    log(db, owner, "library_remove", "ok", key)
