"""Local search over one owned SQLite read snapshot; no stored queries or generated quotations."""

import json
import re
from dataclasses import dataclass, field, replace

from sqlalchemy import and_, case, func, null, or_, select

from app.core.errors import AppError
from app.models.library import Edition, Entry, Origin, Project
from app.repositories.owned import owned
from app.schemas.library import LibraryPage
from app.schemas.retrieval import Choice, Hit, Retrieved
from app.services import (
    library,
    provenance,
    retrieval_choice,
    retrieval_coverage,
    retrieval_intent,
    retrieval_paraphrase,
    retrieval_parts,
    retrieval_rank,
    retrieval_recall,
    retrieval_tasks,
)
from app.services.report_identity import report_digest
from app.services.research_visibility import searchable_body
from app.services.retrieval_match import literal_match, matcher, prefixes
from app.services.retrieval_types import Passage, Plan
from app.tools.documents import AI_EXTENSIONS


@dataclass(slots=True)
class _Candidate:
    # Keep only ranking data, not the candidate corpus or historical bodies.
    id: str
    group: str | None
    updated: int
    match: str
    passage: Passage
    variant: retrieval_choice.Variant | None
    folded: list[str] = field(default_factory=list)
    covers: int = 0
    sufficient: bool = False
    witnesses: tuple[str, ...] = ()


# A named event locates a condition in the source. Only an edition
# reference should send a user to the version chooser.
_PROCESS = re.compile(
    r"(?:开演|开场|入场|散场|开幕|闭幕|入馆|离场|开始营业|闭店|开业|开车|发车|到站|到达|登机|起飞|"
    r"入住|退房|离店|办理入住|付款|下单|支付|发货|签收|收货|送达|验收|退款|报名|提交|受理|"
    r"生效|过期|到期|获批|开通|停用|解约|注销|取消|续费|退订|安装|卸载|登录|断网|上线|"
    r"(?:关闭|关掉|打开|取消|启用|停用|卸载|删除)(?:了)?[\u3400-\u9fff]{1,7})[之以]前"
)


def _plan(db, owner, q, options, title=None):
    anchors = []
    if options.project_id:
        anchors.append(owned(db, Project, owner, options.project_id).name)
    if title:
        anchors.append(title)
    query = q.strip()
    initial = retrieval_intent.analyze(query, anchors=tuple(anchors))
    if initial.intent == "history" and re.search(
        r"(?:卸载|迁移|修改|清除|取消|关掉|关闭|停用|注销|退出|删除|重装).{0,9}[之以]?后", query
    ):
        action = re.sub(
            r"(?:原先|当时|之前|以前)(?=(?:做|记|写|存|买|备份|收藏|保存|导入|创建|添加|上传)(?:过|好|下|了)?的)",
            "",
            query,
        )
        if action != query and not _PREVIOUS.search(action) and not _AS_OF.search(action):
            initial = replace(retrieval_intent.analyze(action, anchors=tuple(anchors)), intent="fact")
    if initial.intent == "history" and _PROCESS.search(query):
        if not (_PREVIOUS.search(query) or _AS_OF.search(_PROCESS.sub(" ", query))):
            event_query = re.sub(
                r"(?<=[\u3400-\u9fff]{2})(?:的)?(?:规定|政策|规则)(?=[?？]?$)", "", query
            )
            condition = retrieval_intent.analyze(event_query, anchors=tuple(anchors))
            initial = replace(condition, intent="fact")
    return initial


def _text_fields(*, readable_only=False):
    title = func.coalesce(func.json_extract(Entry.edits, "$.title"), Entry.title)
    tags = func.coalesce(func.json_extract(Entry.edits, "$.tags"), Entry.tags)
    category = func.coalesce(func.json_extract(Entry.edits, "$.category"), Entry.category)
    body = library.effective_body()
    return title, searchable_body(category, body) if readable_only else body, tags, category


def _words(plan):
    return tuple(dict.fromkeys(library.lookup_terms(plan.query).split()))


def _literal(words, title, body, tags_table):
    labels = {
        word: or_(
            title.icontains(word, autoescape=True),
            select(1)
            .select_from(tags_table)
            .where(tags_table.c.value.icontains(word, autoescape=True))
            .correlate(Entry)
            .exists(),
        )
        for word in words
    }
    return {
        word: or_(label, body.icontains(word, autoescape=True)) for word, label in labels.items()
    }, labels


def _locator_hint(word):
    # A quantity may use either minus sign and optional unit spacing. Use
    # the matcher's necessary substring for SQL, not a second unit parser.
    if re.match(r"^[+−-]?\d", word):
        hints = prefixes(Plan(word, must=(word,)))
        if len(hints) == 1:
            return hints[0]
    return word


def _locators(db, owner, filters, source, words, title, body, tags_table):
    """Keep exact filename navigation separate from matching effective content."""
    hints = tuple(dict.fromkeys(map(_locator_hint, words)))
    scope = [Origin.owner_id == owner]
    if source:
        scope.append(Origin.kind == source)
    scope.append(or_(*(Origin.locator.icontains(word, autoescape=True) for word in hints)))
    positioned = select(Origin.entry_id).where(*scope)
    # A first real read also pins the deferred BEGIN before reading the entries.
    # Usually no file is named in the query; avoid compiling the full predicate then.
    if db.scalar(positioned.limit(1)) is None:
        return {}
    content, labels = _literal(hints, title, body, tags_table)
    # The shortened SQL hints alone cannot decide if a filename is needed.
    raw = content if hints == words else _literal(words, title, body, tags_table)[0]
    eligible = select(Entry.id).where(
        *filters,
        Entry.id.in_(positioned),
        ~and_(*raw.values()),
        provenance.matching_origin(owner, source, body, content, labels),
    )
    result = {}
    for key, digest, name in db.execute(
        select(Origin.entry_id, Origin.digest, Origin.locator).where(
            *scope, Origin.entry_id.in_(eligible)
        )
    ):
        result.setdefault(key, []).append((digest, name))
    return result


def _one_file(row, files, words, must, tags, source):
    # SQLite LIKE ignores unit case. Recheck literal boundaries on the SAME
    # qualified file, never on a concatenation of names, tags or body fields.
    def absent(fields):
        return [word for word in (*words, *must) if not any(literal_match(word, f) for f in fields)]

    missing = absent((row.title, *tags, row.body))
    if not missing:
        return False
    active = row.digest
    shared = None
    if row.category == "question":
        if row.original is not None and row.original != row.body:
            return False
    else:
        # A shortened hint can also occur in the text. Even in that case
        # a weak historical digest must never become a filename witness.
        active = report_digest(row.body)
        if row.original is None:
            if active != row.digest:
                return False
        elif not source and row.digest == report_digest(row.original):
            shared = absent((row.title, *tags, row.original))
    for digest, name in files:
        if not all(literal_match(word, name) for word in missing):
            continue
        if digest == active:
            return True
        if shared is not None and digest == row.digest and all(literal_match(w, name) for w in shared):
            return True
    return False


def _score(rank, plan, row, how, title, body, tags, category, missing):
    passage = rank(
        plan, title=title, body=body, tags=tags, category=category, missing=missing if not body else ""
    )
    checked = retrieval_recall.check_request(plan, body, passage)
    if passage.rejected or (passage.end and not checked.end):
        # A rejected condition is not a missing answer or a navigational hit.
        return None
    passage = checked
    enough, speakers = retrieval_coverage.target(plan, title, body, passage)
    return _Candidate(
        row.id,
        row.group_id,
        row.updated_at,
        "related" if passage.related else how,
        passage,
        retrieval_choice.variant(plan, title, body, passage),
        sufficient=enough,
        witnesses=speakers,
    )


def _source_scope(owner, source, filters):
    if not source:
        return filters
    proof = provenance.matching_origin(owner, source, library.effective_body(), {}, {})
    return [*filters, proof]


def _matching_rows(db, owner, plan, options, filters, tags_table, *, scoped=False, readable_only=False):
    title, body, tags, category = _text_fields(readable_only=readable_only)
    words = _words(plan)
    check = matcher(plan)
    expand = bool(plan.groups or plan.must)
    contextual = scoped and bool(plan.clarify) and not expand
    eligible = list(filters)
    locators = (
        {}
        if contextual
        else _locators(db, owner, filters, options.source, words, title, body, tags_table)
    )
    if not contextual:
        # This is a necessary substring only. Recheck every candidate with
        # the complete plan, including the hard model and quantity constraints.
        needles = prefixes(plan) if expand else words
        if needles:
            content, _ = _literal(needles, title, body, tags_table)
            narrow = or_(*content.values()) if expand else and_(*content.values())
            if locators:
                # SQLite bind limits must not cut off a large set of matching files.
                ids = func.json_each(json.dumps(list(locators))).table_valued("value")
                narrow = or_(narrow, Entry.id.in_(select(ids.c.value)))
            eligible.append(narrow)
    eligible = _source_scope(owner, options.source, eligible)

    original = (
        case((func.json_type(Entry.edits, "$.body").is_not(None), Entry.body)) if locators else null()
    )
    statement = select(
        Entry.id,
        Entry.group_id,
        Entry.updated_at,
        Entry.missing,
        Entry.digest,
        title.label("title"),
        body.label("body"),
        tags.label("tags"),
        category.label("category"),
        original.label("original"),
    ).where(*eligible)
    for row in db.execute(statement.execution_options(yield_per=32)):
        tag_values = tuple(row.tags)
        how = "literal" if contextual else check(title=row.title, body=row.body, tags=tag_values)
        if (
            not how
            and row.id in locators
            and _one_file(row, locators[row.id], words, plan.must, tag_values, options.source)
        ):
            how = "locator"
        if how:
            yield row, tag_values, how


def _additional(db, owner, plan, options, filters, query, skip, *, readable_only=False):
    # A second pass uses the very same owned WHERE clause and the effective fields.
    # Do not use tags, filenames or a previous edition as substitutes for missing text.
    title, body, _, category = _text_fields(readable_only=readable_only)
    conditions = _source_scope(owner, options.source, filters)

    def near(field, hint):
        if hint.isascii():
            return field.icontains(hint, autoescape=True)
        return func.instr(field, hint) > 0

    narrow = or_(*(near(f, hint) for hint in query.hints for f in (body, title)))
    stmt = select(
        Entry.id,
        Entry.group_id,
        Entry.updated_at,
        title.label("title"),
        body.label("body"),
        category.label("category"),
    ).where(*conditions, narrow)
    for row in db.execute(stmt.execution_options(yield_per=32)):
        if row.id not in skip and (
            item := _supplement(plan, query, row, row.title, row.body, row.category)
        ):
            yield item


def _supplement(plan, query, row, title, body, category):
    span = retrieval_recall.find(query, title, body, category)
    if not span or not span.end:
        return None
    enough, speakers = retrieval_coverage.target(plan, title, body, span)
    return _Candidate(
        row.id,
        row.group_id,
        row.updated_at,
        "related" if span.related else "semantic",
        span,
        None if span.related else retrieval_choice.variant(plan, title, body, span),
        sufficient=enough,
        witnesses=speakers,
    )


def _current(
    db,
    owner,
    plan,
    options,
    filters,
    tags_table,
    *,
    scoped=False,
    allow_leads=True,
    readable_only=False,
):
    topic, exact = retrieval_intent.evidence_plans(plan)
    rows = _matching_rows(
        db, owner, topic, options, filters, tags_table, scoped=scoped, readable_only=readable_only
    )
    seen = set()
    answered = False
    rank = retrieval_rank.for_search()
    # Evidence labels can be dropped during topic matching. A title-only
    # question must not appear to satisfy a request for its missing answer.
    proof_label = re.search(r"(?:证据|依据|原句)[？?。 ]*$", plan.query)
    for row, tags, how in rows:
        if (
            proof_label
            and not options.missing
            and not row.body
            and proof_label[0].rstrip("？?。 ") not in row.title
        ):
            continue
        item = _rank_reading(
            plan,
            topic,
            exact,
            row,
            how,
            row.title,
            row.body,
            tags,
            row.category,
            row.missing,
            rank=rank,
        )
        if item:
            seen.add(row.id)
            answered |= item.sufficient
            yield item
    if not answered and (query := retrieval_recall.prepare(plan)):
        for item in _additional(
            db, owner, plan, options, filters, query, seen, readable_only=readable_only
        ):
            if allow_leads or not item.passage.related:
                answered |= item.sufficient
                yield item
    if not answered and (retry := retrieval_paraphrase.prepare(plan)):
        reading = retry.plan
        for row, tags, how in _matching_rows(
            db, owner, reading, options, filters, tags_table, scoped=scoped, readable_only=readable_only
        ):
            item = _rank_reading(
                reading,
                reading,
                reading,
                row,
                how,
                row.title,
                row.body,
                tags,
                row.category,
                row.missing,
                rank=rank,
            )
            if (
                item
                and item.sufficient
                and retry.supports(row.body[item.passage.start : item.passage.end])
            ):
                yield item


def _rank_reading(
    plan, topic, exact, row, how, title, body, tags, category, missing, *, rank=retrieval_rank.rank
):
    # An unanswered question is a searchable gap, not an unrelated action.
    # When recall used a broader action, require the requested object in the title.
    if not body:
        if topic is not plan and not matcher(exact)(title=title, body=""):
            return None
        return _score(rank, exact, row, how, title, body, (), category, missing)
    if topic is exact or how == "locator":
        return _score(rank, plan, row, how, title, body, tags, category, missing)
    # Tags help find a document but cannot prove a specific assertion.
    item = _score(rank, exact, row, how, title, body, (), category, missing)
    if item and item.passage.end:
        return item
    related = _score(rank, topic, row, "related", title, body, tags, category, missing)
    if not related:
        return None
    span = related.passage
    if not span.end or span.kind == "plan":
        return None
    if topic is not plan and not retrieval_intent.generic_action_scope(
        title, body[span.start : span.end]
    ):
        return None
    # The quotation is real; its relevance to the requested object or
    # direction is uncertain. It cannot trigger an affirmative answer.
    related.passage = replace(span, score=min(32.0, span.score), kind="discussion")
    related.sufficient = False
    related.variant = None
    return related


def _order(matches, *, similar):
    ordered = sorted(
        matches,
        key=lambda item: (-item.covers.bit_count(), -item.passage.score, -item.updated, item.id),
    )
    groups, folds = {}, {}
    chosen = []
    for item in ordered:
        key = item.passage.fold if similar else ""
        primary = groups.get(item.group) or folds.get(key)
        if primary is None:
            primary = item
            chosen.append(item)
            if key:
                folds[key] = primary
        elif primary.id != item.id:
            primary.folded.append(item.id)
        if item.group:
            groups[item.group] = primary
    return chosen


def _combine(left, right):
    # Both passages belong to the same selected edition. Only return the actual
    # continuous slice between them, never concatenate text from distant sections.
    a, b = left.passage, right.passage
    lo, hi = min(a.start, b.start), max(a.end, b.end)
    if hi - lo > 320:
        return left if a.score >= b.score else right
    return replace(
        left,
        passage=replace(a, start=lo, end=hi, score=max(a.score, b.score)),
        match=left.match if left.match == right.match else "both",
        covers=3,
    )


def _search(
    db,
    owner,
    plan,
    options,
    filters,
    tags_table,
    *,
    similar,
    entry=None,
    edition=None,
    scoped=False,
    readable_only=False,
):
    def read(part):
        if edition:
            return _historical(db, owner, part, options, filters, entry, edition)
        return _current(
            db,
            owner,
            part,
            options,
            filters,
            tags_table,
            scoped=scoped,
            allow_leads=similar,
            readable_only=readable_only,
        )

    parts = retrieval_parts.split_question(plan)
    if not parts:
        matches = _order(read(plan), similar=similar)
        return matches, retrieval_coverage.prioritize(plan, matches)

    # A single entry can satisfy either or both parts. Whole-query navigation
    # remains available, but the two proof obligations are checked separately.
    entries = {item.id: item for item in read(plan)}
    for bit, part in enumerate(parts):
        for item in read(part):
            old = entries.get(item.id)
            if item.sufficient:
                item.covers = 1 << bit
                if old and old.covers:
                    item = _combine(old, item)
            elif old and (old.covers or old.passage.score >= item.passage.score):
                continue
            entries[item.id] = item

    matches = _order(entries.values(), similar=similar)
    if not matches:
        return matches, False
    first = matches[0].covers
    if first == 3:
        return matches, True
    if first:
        for i, item in enumerate(matches[1:], 1):
            if (item.covers | first) == 3:
                matches.insert(1, matches.pop(i))
                return matches, True
    return matches, False


def _window(db, owner, options, matches):
    window = matches[options.offset : options.offset + options.limit]
    if not window:
        return []
    rows = {
        row.id: row
        for row in db.scalars(
            select(Entry).where(Entry.owner_id == owner, Entry.id.in_([item.id for item in window]))
        )
    }
    return [(item, rows[item.id]) for item in window]


def ranked_page(db, owner, q, options, filters, tags_table, *, readable_only=False):
    """Legacy cards keep their exact shape and explicitly grouped count."""
    plan = _plan(db, owner, q, options)
    matches, _ = _search(
        db, owner, plan, options, filters, tags_table, similar=False, readable_only=readable_only
    )
    window = _window(db, owner, options, matches)
    cards = library.cards(
        db, owner, [row for _, row in window], _words(plan)[0], readable_only=readable_only
    )
    for card, (item, row) in zip(cards, window, strict=True):
        span = item.passage
        text = row.edits.get("body", row.body)
        if span.end and len(text) > 230 and not card.missing:
            card.excerpt = " ".join(text[span.start : span.end].split())
    return LibraryPage(
        items=cards,
        total=len(matches),
        offset=options.offset,
        available_tags=library.available_tags(db, owner, tags_table),
    )


def _historical(db, owner, plan, options, filters, entry, edition):
    if options.category and options.category != edition.category:
        return []
    if options.missing and (edition.category != "question" or edition.body):
        return []
    if db.scalar(select(Entry.id).where(*filters)) is None:
        return []
    if options.source:
        refs = provenance.evidence(db, owner, entry.id, edition_id=edition.id, version=options.version)
        if not any(
            ref.source == options.source and (ref.relation == "supports" or refs.body.kind == "missing")
            for ref in refs.sources
        ):
            return []
    topic, exact = retrieval_intent.evidence_plans(plan)
    # Current tags and collection labels are not text from an old edition.
    if not (plan.must or plan.groups) and (plan.clarify or _previous(plan)):
        how = "literal"
    else:
        how = matcher(topic)(title=edition.title, body=edition.body)
    if not how:
        query = retrieval_recall.prepare(plan)
        it = query and _supplement(plan, query, entry, edition.title, edition.body, edition.category)
        return [it] if it else []
    hit = _rank_reading(
        plan, topic, exact, entry, how, edition.title, edition.body, (), edition.category, ""
    )
    return [hit] if hit else []


def _hit(db, owner, options, item, row, edition):
    proof = provenance.evidence(db, owner, row.id, version=row.version, edition_id=options.edition_id)
    # Card.sources is history. Only disclose supporting traces in a retrieval hit.
    proof.sources = [
        source
        for source in proof.sources
        if source.relation == "supports" and (not options.source or source.source == options.source)
    ]
    span = item.passage
    title = edition.title if edition else row.edits.get("title", row.title)
    text = edition.body if edition else row.edits.get("body", row.body)
    if not proof.body.edition_id or not (
        0 <= span.start < span.end <= len(text) and span.end - span.start <= 320
    ):
        span = Passage(0, 0, 0.0, "missing")
    return Hit(
        id=row.id,
        version=row.version,
        title=title,
        edition_id=proof.body.edition_id,
        start=span.start,
        end=span.end,
        quote=text[span.start : span.end],
        kind=span.kind,
        evidence=proof,
        match=item.match,
        folded_ids=item.folded,
    )


def _versions(db, owner, keys):
    # Folded IDs can outnumber SQLite's bind slots; never check just the first page of them.
    ids = func.json_each(json.dumps(list(keys))).table_valued("value")
    return dict(
        db.execute(
            select(Entry.id, Entry.version).where(
                Entry.owner_id == owner, Entry.id.in_(select(ids.c.value))
            )
        ).all()
    )


def selected_versions(db, owner, options, page):
    """Capture the versions disclosed by this page, including choices and folded members."""
    versions = {item.id: item.version for item in page.items}
    versions.update((c.entry_id, c.version) for c in page.choices)
    versions.update((uid, version) for uid, version, _ in page._proofs)
    if options.entry_id:
        versions[options.entry_id] = options.version
    folded = [key for item in page.items for key in item.folded_ids]
    if folded:
        versions.update(_versions(db, owner, folded))
    return versions


def recheck(db, owner, versions, page):
    """A second snapshot may veto a response, never patch new facts into an old result."""
    current = _versions(db, owner, versions)
    if current.keys() != versions.keys():
        raise AppError("not_found", "找不到这条记录。", 404)
    if current != versions:
        raise AppError("stale_version", "资料已更新。请刷新后重新核对。", 409)
    references = {
        (hit.id, uid)
        for hit in page.items
        for uid in (
            hit.evidence.edition_id,
            hit.evidence.title.edition_id,
            hit.evidence.body.edition_id,
        )
        if uid
    }
    references.update((uid, edition) for uid, _, edition in page._proofs)
    if references:
        retained = db.execute(
            select(Edition.entry_id, Edition.id).where(
                Edition.owner_id == owner, Edition.id.in_([uid for _, uid in references])
            )
        )
        if set(retained) != references:
            raise AppError("not_found", "找不到这份原文。", 404)


# Reading an earlier edition needs an edition ID. The broader history
# intent also covers finding a previously read file, which needs no ID.
_AS_OF = re.compile(
    r"(上次|此前|之前|以前|当时|最初|原先)(?:核定|确定|确认|定下)?"
    r"(?=的(?!文件|文档|资料|报告|文章|稿件))"
)
_PREVIOUS = re.compile(
    r"历史版本|版本历史|旧版|旧稿|上一版|初版|(?:修订|修改|改动|更正)前"
    r"|第\s*(?:\d+|[零〇一二两三四五六七八九十百千万]+|[几N])\s*版"
    r"|(?:最初|原先)(?!的|查|看|读|找|搜)"
    r"|(?<![a-z])(?:original|previous|earlier)\s+version(?![a-z])",
    re.I,
)


def _previous(plan):
    if plan.intent != "history":
        return False
    # A literal filename can itself contain a word such as “旧稿”.
    text = " ".join(
        word for word in plan.query.split() if not word.lower().endswith(tuple(AI_EXTENSIONS))
    )
    return bool(_PREVIOUS.search(text) or _AS_OF.search(text))


def _choices(db, filters):
    return [
        Choice(entry_id=row.id, version=row.version, title=row.name)
        for row in db.execute(
            select(Entry.id, Entry.version, _text_fields()[0].label("name"))
            .where(*filters)
            .order_by(Entry.updated_at.desc(), Entry.id)
            .limit(5)
        )
    ]


def _choose_edition(db, owner, plan, options, filters, tags_table):
    # Use the current scope for navigation only. Never search, rank or quote
    # historical bodies until the caller names an edition in that directory.
    if not options.entry_id and (plan.groups or plan.must):
        matching = _matching_rows(db, owner, plan, options, filters, tags_table)
        keys = [row.id for row, _, _ in matching]
        ids = func.json_each(json.dumps(keys)).table_valued("value")
        filters = [Entry.owner_id == owner, Entry.id.in_(select(ids.c.value))]
    else:
        filters = _source_scope(owner, options.source, filters)
    earlier = (
        select(Edition.id)
        .where(Edition.owner_id == owner, Edition.entry_id == Entry.id)
        .offset(1)
        .limit(1)
        .exists()
    )
    choices = _choices(db, [*filters, earlier])
    question = ""
    if choices:
        status = "clarify"
        question = "请在“原文与修订记录”中选择要回看的版本。"
        if len(choices) > 1:
            question = "请先选一篇资料，再从“原文与修订记录”中选择版本。"
    else:
        known = db.scalar(select(Entry.id).where(*filters).limit(1))
        status = "no_evidence" if known else "empty"
    return Retrieved(
        status=status,
        intent=plan.intent,
        clarify=question,
        choices=choices,
        total=0,
        offset=options.offset,
    )


def _variant_choice(db, owner, options, plan, keys):
    choices = [
        Choice(entry_id=row.id, version=row.version, title=row.name)
        for row in db.execute(
            select(Entry.id, Entry.version, _text_fields()[0].label("name"))
            .where(Entry.owner_id == owner, Entry.id.in_(keys))
            .order_by(Entry.id)
        )
    ]
    return Retrieved(
        status="clarify",
        intent=plan.intent,
        clarify="不同型号或版本的结果不同，你想查哪一个？",
        choices=choices,
        total=0,
        offset=options.offset,
    )


def _multi(db, owner, plan, options, filters, tags_table, entry, edition, title, scoped):
    requests = retrieval_tasks.separate(plan)
    clarify = requests.clarify
    if not requests.questions and not clarify:
        return None
    plans = [_plan(db, owner, q, options, title) for q in requests.questions]
    if any(
        _previous(p) or p.clarify or p.intent not in ("lookup", "fact") or not (p.groups or p.must)
        for p in plans
    ):
        plans.clear()
        clarify = "请写明每一问对应的对象、条件或资料版本。"
    if not plans:
        return Retrieved(
            status="clarify", intent=plan.intent, clarify=clarify, total=0, offset=options.offset
        )

    ledger = retrieval_tasks.Ledger(len(plans))
    batches = []
    checked = {}

    def span_key(item):
        return item.id, item.passage.start, item.passage.end

    for i, part in enumerate(plans):
        matches, answered = _search(
            db,
            owner,
            part,
            options,
            filters,
            tags_table,
            similar=True,
            entry=entry,
            edition=edition,
            scoped=scoped,
        )
        if not entry and (keys := retrieval_choice.alternatives(matches)):
            return _variant_choice(db, owner, options, part, keys)
        # A shared-subject pair can require two spans. Keep both before
        # returning extra hits for earlier requests, even on a short page.
        needed = 2 if matches and matches[0].covers in (1, 2) else 1
        leading = matches[:needed] if answered else []
        proof = [
            _hit(db, owner, options, item, row, edition)
            for item, row in _window(
                db, owner, options.model_copy(update={"offset": 0, "limit": needed}), leading
            )
        ]
        ledger.check(i, answered, proof)
        checked.update((span_key(item), hit) for item, hit in zip(leading, proof, strict=True))
        batches.append((leading, matches[len(leading) :]))

    heads, tail = [], []
    incomplete = {i // 2 for i in ledger.pending} if requests.compare else set()
    for i, (leading, extras) in enumerate(batches):
        if i // 2 in incomplete:
            # A one-sided figure may be useful, but does not prove a difference.
            for item in leading + extras:
                checked.pop(span_key(item), None)
                item.passage = replace(item.passage, related=True, kind="discussion")
                item.match = "related"
                tail.append(item)
        else:
            heads.extend(leading)
            tail.extend(extras)

    # A document can contain separate answers more than 320 characters apart.
    # Never fabricate a merged quotation in order to return a single card.
    unique = {}
    for item in heads + tail:
        unique.setdefault(span_key(item), item)
    window = _window(db, owner, options, list(unique.values()))
    hits = [
        checked.get(span_key(item)) or _hit(db, owner, options, item, row, edition)
        for item, row in window
    ]
    missing = "、".join(str(i + 1) for i in ledger.pending)
    if incomplete:
        labels = "、".join(str(i + 1) for i in sorted(incomplete))
        missing_text = f"第 {labels} 问缺少可比较的双方原文。"
    else:
        missing_text = f"第 {missing} 问缺少可核对的原文。" if missing else ""
    page = Retrieved(
        status="clarify" if clarify else "empty" if not unique else "no_evidence" if missing else "ok",
        intent=plan.intent,
        total=len(unique),
        offset=options.offset,
        items=hits,
        clarify=clarify or missing_text,
    )
    page._proofs.update(
        (hit.id, hit.version, hit.edition_id) for hit in checked.values() if hit.edition_id
    )
    return page


def retrieve(db, owner, options):
    filters, tags_table = library.search_filters(db, owner, options, history=bool(options.edition_id))
    entry = edition = None
    if options.entry_id:
        entry = owned(db, Entry, owner, options.entry_id, options.version)
        filters.append(Entry.id == entry.id)
        if options.edition_id:
            edition = library.edition_body(db, owner, entry.id, options.edition_id)
    title = entry.edits.get("title", entry.title) if entry else None
    if edition:
        title = edition.title
    plan = _plan(db, owner, options.q, options, title)
    scoped = bool(options.entry_id or options.project_id)
    if _previous(plan):
        # The time qualifier selects a directory, not an extra word that
        # must occur in the text. Keep the raw question and hard limits.
        subject = _AS_OF.sub(r"\1", plan.query)
        if subject != plan.query:
            topic = _plan(db, owner, subject, options, title)
            if topic.must == plan.must:
                plan = replace(plan, groups=topic.groups)
        if not edition:
            return _choose_edition(db, owner, plan, options, filters, tags_table)
    if plan.clarify and not scoped:
        choices = _choices(db, _source_scope(owner, options.source, filters))
        if len(choices) != 1:
            return Retrieved(
                status="clarify" if choices else "empty",
                intent=plan.intent,
                clarify=plan.clarify if choices else "",
                choices=choices,
                total=0,
                offset=options.offset,
            )
        scoped = True
        filters.append(Entry.id == choices[0].entry_id)
    if (
        page := _multi(db, owner, plan, options, filters, tags_table, entry, edition, title, scoped)
    ) is not None:
        return page
    matches, answered = _search(
        db,
        owner,
        plan,
        options,
        filters,
        tags_table,
        similar=True,
        entry=entry,
        edition=edition,
        scoped=scoped,
    )
    if not entry and (keys := retrieval_choice.alternatives(matches)):
        return _variant_choice(db, owner, options, plan, keys)
    window = _window(db, owner, options, matches)
    hits = [_hit(db, owner, options, item, row, edition) for item, row in window]
    status = "empty" if not matches else "ok" if answered else "no_evidence"
    return Retrieved(
        status=status, intent=plan.intent, total=len(matches), offset=options.offset, items=hits
    )
