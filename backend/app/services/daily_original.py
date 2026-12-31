"""Verify individual delivery receipts before any separate reader projections."""

import re
from collections import OrderedDict, defaultdict
from itertools import count

from sqlalchemy import and_, bindparam, case, func, literal_column, or_, select, tuple_

from app.models.insights import Article, ArticleOrigin
from app.models.library import Edition, Entry, Origin, Source
from app.schemas.reading_feed import DailyOriginal, DailyReport
from app.services import news, quality
from app.services.daily_evidence import exact_key, legacy_key
from app.services.report_identity import ReportIdentity
from app.services.research import digest
from app.tools import daily
from app.tools.documents import private_text

# Historical JSON deliveries rendered summary, excerpt and text in exactly the
# same column. Without a retained explicit original label we cannot distinguish
# those values. Never promote the stored Article.excerpt to full text either.
_STRUCTURED = re.compile(r"^【[^】]+】｜")
_SUMMARY = re.compile(r"^(?:内容)?(?:摘要|简介|摘录|提要|概述|概要|summary|excerpt)\s*[:：]", re.I)
_ORIGINAL = re.compile(r"^(?:原文|正文|原文内容)\s*[:：]\s*\S")
_SOURCE = re.compile(r"^(?:来源|原文链接|出处|链接|参考链接|查看原文|原文)\s*[:：]?\s*(?:以及|和|、)?$")
_MISSING = re.compile(
    r"^(?:(?:原文|正文)\s*[:：]?\s*)?(?:原文缺失|暂无原文|暂缺|缺失|未提供|未收录|待补充|暂无|无|n/a)[。.!！]?$",
    re.I,
)
_DIVIDER = re.compile(r"^(?:-{3,}|—{2,}|_{3,}|\*{3,})$")
_MAX_REPORTS = 10
_search_tickets = count()
# Separate search outcomes from the hexadecimal hashes of confirmed text.
_SKIP = "unsupported"
_UNPROVEN = "unverified"
_FIELD = "field"


def _key(row, fingerprint):
    return exact_key(fingerprint, row.title, row.excerpt), row.title, row.excerpt, row.url, row.channel


def _body(plain, item):
    label, fields = daily.labeled(plain)
    values = [v.strip() for v in re.split(r"[｜|]", fields) if v.strip()]
    paragraphs = []
    heading = False
    summary = bool(_STRUCTURED.match(plain))
    for value in values:
        if quality.noise(value) or quality.coordination(value):
            return "ambiguous", ""
        if _SOURCE.fullmatch(value) or _DIVIDER.fullmatch(value) or _MISSING.fullmatch(value):
            continue
        date = value.removeprefix("发布时间：").removeprefix("发布日期：")
        if daily.DATE.fullmatch(date) or daily.CLOCK.fullmatch(date):
            continue
        title = f"【{label}】{value}" if label in daily.REVIEW else value
        if not heading and title[:200] == item.title:
            if len(title) > 200:
                return "ambiguous", ""
            heading = True
            continue
        if _SUMMARY.match(value):
            summary = True
            continue
        if _ORIGINAL.match(value):
            summary = False
        if not summary:
            paragraphs.append(value)
    if not heading:
        return "ambiguous", ""
    if not paragraphs:
        return "missing", ""
    return "available", "\n".join(paragraphs)


def _fragments(body, published, received, wanted=None):
    """No fuzzy title matches. An old receipt may predate the minute parser."""
    lines = body.splitlines()
    # A partly numbered delivery can fall back to parsing its sub-bullets
    # independently. Do not merge fragments or guess where an item ends.
    mixed = (
        any(daily.NUMBERED_TOPIC.match(line) for line in lines)
        and any(daily.SUBPOINT.match(line) for line in lines)
        and not daily.grouped_topics(lines)
    )
    for position, plain, item in daily.resolved_parts(body, published, received):
        for candidate in (item, item.prior_time):
            if candidate is None:
                continue
            key = _key(candidate, legacy_key(candidate))
            if wanted is not None and key not in wanted:
                continue
            state, text = ("ambiguous", "") if mixed else _body(plain, item)
            yield key, state, text, position, item.url


def _proofs(report, received, wanted):
    sectioned = daily.sectioned(report.body)
    for key, state, text, position, url in _fragments(
        report.body, report.published_at, received, wanted
    ):
        yield (
            wanted[key],
            DailyOriginal(
                state=state,
                text=text,
                url=daily.public_link(url),
                report=DailyReport(
                    id=report.id,
                    version=report.version,
                    title=report.title,
                    position=position,
                    sectioned=sectioned,
                ),
            ),
        )


def _retained(title, body, fingerprint):
    return (
        fingerprint in ReportIdentity(body).removal_keys
        and not private_text(title)
        and not quality.noise(title)
    )


def receipt_kinds(db, owner, originals, at):
    # Origin.kind is a legacy receipt tag shared by all delivery methods.
    # Only attribute the exact, already verified report selected for each item.
    reports = {(o.report.id, o.report.version) for o in originals.values() if o.report}
    kinds = _report_kinds(db, owner, reports, at)
    return {
        uid: kinds[o.report.id] for uid, o in originals.items() if o.report and o.report.id in kinds
    }


def _report_kinds(db, owner, reports, at):
    if not reports:
        return {}
    kinds = defaultdict(set)
    for eid, kind in db.execute(
        select(Entry.id, Source.kind)
        .select_from(Entry)
        .join(Origin, Origin.entry_id == Entry.id)
        .join(Source, Source.id == Origin.source_id)
        .where(
            Entry.owner_id == owner,
            tuple_(Entry.id, Entry.version).in_(reports),
            Origin.owner_id == owner,
            Origin.kind == "grok_daily",
            Origin.digest == Entry.digest,
            Origin.observed_at <= at if at is not None else True,
            Source.owner_id == owner,
            Source.kind.in_(daily.KINDS),
        )
        .distinct()
    ):
        kinds[eid].add(kind)
    return kinds


def attributed(db, owner, articles, at=None):
    """Use all matching receipts for attribution, even when their public text agrees."""
    proven = defaultdict(set)
    originals = visible(db, owner, articles, at, proven=proven)
    reports = {ref for uid, refs in proven.items() if originals[uid].report for ref in refs}
    kinds = _report_kinds(db, owner, reports, at)
    labels = {}
    for uid, copy in originals.items():
        names = (
            {kind for eid, _ in proven[uid] for kind in kinds.get(eid, ())} if copy.report else set()
        )
        labels[uid] = daily.CHANNEL_NAMES[names.pop()] if len(names) == 1 else daily.DEFAULT_TITLE
    return originals, labels


def _earlier_citation(db, owner, article, copy, published, received, at):
    # An in-place append advances the receipt clock. The later masthead
    # alone cannot establish a citation for an issue already closed.
    prior = db.execute(
        select(Edition.title, Edition.body, Edition.digest)
        .where(
            Edition.owner_id == owner,
            Edition.entry_id == copy.report.id,
            Edition.reason.in_(("import", "update")),
            Edition.observed_at.between(received, at),
        )
        .order_by(Edition.observed_at.desc(), literal_column("rowid").desc())
        .limit(1)
    ).first()
    if (
        not prior
        or prior.title != copy.report.title
        or not prior.body.startswith("# " + prior.title + "\n")
        or not _retained(*prior)
    ):
        return False
    wanted = {_key(article, article.fingerprint)}
    matches = [
        (state, text, url)
        for _, state, text, _, url in _fragments(prior.body, published, received, wanted)
    ]
    return matches == [(copy.state, copy.text, copy.url)]


def cited(db, owner, articles, at=None):
    """Keep desktop publication citations separate from import channels and mobile permissions."""
    if not articles:
        return {}, {}
    originals, channels = attributed(db, owner, articles, at)
    citations = channels.copy()
    # Only the known publication name can be abbreviated. A filename, a
    # mention in the story or the old generated heading cannot supply it.
    candidates = {
        uid: copy.report
        for uid, copy in originals.items()
        if copy.report
        and channels[uid] != daily.CHANNEL_NAMES["grok_daily"]
        and copy.report.title.startswith("Grok Bot ")
    }
    if not candidates:
        return channels, citations
    # Briefs and methods have no individual receipt ID. Do not choose between
    # multiple receipts, even after one is superseded. Check the sole report
    # and version against the verified item and its original heading.
    query = (
        select(
            ArticleOrigin.article_id,
            ArticleOrigin.created_at,
            Entry.id,
            Entry.version,
            Entry.published_at,
            func.substr(Entry.body, 1, 155),
            Origin.observed_at,
            Source.kind,
            Source.created_at,
        )
        .join_from(ArticleOrigin, Entry, ArticleOrigin.entry_id == Entry.id)
        .join(Origin, Origin.entry_id == Entry.id)
        .outerjoin(Source, (Source.id == Origin.source_id) & (Source.owner_id == owner))
        .where(
            ArticleOrigin.owner_id == owner,
            ArticleOrigin.article_id.in_(candidates),
            Entry.owner_id == owner,
            Origin.owner_id == owner,
            Origin.kind == "grok_daily",
        )
    )
    if at is not None:
        query = query.where(ArticleOrigin.created_at <= at)
    rows = {row.id: row for row in articles}
    seen = set()
    for uid, received, eid, version, published, prefix, observed, kind, granted in db.execute(query):
        report = candidates[uid]
        if uid in seen:
            citations[uid] = channels[uid]
            continue
        seen.add(uid)
        if (
            kind not in ("grok_file", "grok_folder")
            or (eid, version) != (report.id, report.version)
            or not prefix.startswith("# " + report.title + "\n")
        ):
            continue
        # Preserve the established short citation for a dated or undated
        # masthead. This is never used to grant access or mark a delivery native.
        suffix = " · " + daily.day(published)
        title = report.title.removesuffix(suffix)
        # The old JSON importer synthesized the bare default. Only the exact,
        # dated masthead in the source can distinguish this publication.
        dated = report.title == daily.LEGACY_TITLE + suffix
        if title not in ("Grok Bot 日报", "Grok Bot AI 日报") and not dated:
            continue
        if (
            at is not None
            and observed > at
            and (
                granted > at
                or not _earlier_citation(db, owner, rows[uid], originals[uid], published, received, at)
            )
        ):
            continue
        citations[uid] = daily.CHANNEL_NAMES["grok_daily"]
    return channels, citations


def _receipt(owner):
    # Unlike an excerpt, a full text needs a receipt for an authorized source.
    receipt = (
        select(Origin.id)
        .join(Source, Source.id == Origin.source_id)
        .where(
            Origin.owner_id == owner,
            Origin.entry_id == Entry.id,
            Origin.digest == Entry.digest,
            Origin.kind == "grok_daily",
            Source.owner_id == owner,
            Source.kind.in_(daily.KINDS),
        )
        .correlate(Entry)
    )
    return receipt.exists()


def _receipts(db, owner, ids, at):
    recent = (
        select(
            ArticleOrigin.article_id,
            ArticleOrigin.entry_id,
            ArticleOrigin.created_at,
            func.row_number()
            .over(
                partition_by=ArticleOrigin.article_id,
                order_by=(ArticleOrigin.created_at.desc(), ArticleOrigin.id.desc()),
            )
            .label("rank"),
        )
        .select_from(ArticleOrigin)
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .join(Article, Article.id == ArticleOrigin.article_id)
        .where(
            Article.id.in_(ids),
            ArticleOrigin.created_at <= at if at is not None else True,
            _receipt(owner),
            news.public_origin(owner, verify=True),
        )
        .subquery()
    )
    return db.execute(select(recent).where(recent.c.rank <= _MAX_REPORTS + 1))


def visible(db, owner, articles, at, *, proven=None):
    """Retain one source per item, never choose between conflicting long tails."""
    rows = {row.id: row for row in articles}
    results = {uid: DailyOriginal(state="missing") for uid in rows}
    receipts = defaultdict(lambda: defaultdict(dict))
    uncertain = set()
    for uid, eid, received, rank in _receipts(db, owner, rows.keys(), at):
        if rank > _MAX_REPORTS:
            uncertain.add(uid)
            continue
        article = rows[uid]
        receipts[eid][received][_key(article, article.fingerprint)] = uid
    if not receipts:
        return results

    # Fetch each enclosing text once. Its retained digest covers the portion
    # beyond the excerpt too. A personal edit cannot supply a missing original.
    reports = select(
        Entry.id, Entry.version, Entry.title, Entry.digest, Entry.published_at, Entry.body
    ).where(Entry.owner_id == owner, Entry.id.in_(receipts.keys()))
    latest = {}
    for report in db.execute(reports.execution_options(yield_per=4)):
        if not _retained(report.title, report.body, report.digest):
            continue
        for received, wanted in receipts[report.id].items():
            for uid, original in _proofs(report, received, wanted):
                if proven is not None:
                    proven[uid].add((report.id, report.version))
                if uid in latest:
                    old = results[uid]
                    if (old.state, old.text) != (original.state, original.text):
                        uncertain.add(uid)
                    if latest[uid] >= (received, report.id):
                        continue
                results[uid] = original
                latest[uid] = (received, report.id)
    for uid in uncertain:
        results[uid] = DailyOriginal(state="ambiguous")
    return results


def _search_index(body, published, received, query):
    """Retain hashes only. Distinct versions, even two hits, never agree."""
    term = query.casefold()
    results = {}
    for key, state, text, _, _ in _fragments(body, published, received):
        identity = digest(*key)
        hit = digest(text) if state == "available" and term in text.casefold() else ""
        if results.setdefault(identity, hit) != hit:
            results[identity] = ""
    return results


def search_reader(index, encoding, capacity=32768):
    """Per connection, look up one item's verdict without retaining the query or any text."""
    cache = OrderedDict()
    statement = None
    size = 0

    def read(ticket, owner, eid, published, received, key, title, excerpt, url, channel, *payload):
        nonlocal statement, size
        if ticket != statement:
            cache.clear()
            statement, size = ticket, 0
        report = eid, published, received
        if report not in cache:
            if not payload:
                return None  # COALESCE requests the original just once per delivery.
            heading, body, fingerprint, query = payload
            # Reuse the full evidence check once per receipt. A fast plain-text
            # projection alone cannot validate a story identity or a long tail.
            proofs = index(owner, body, published, received, encoding)
            hits = None
            if proofs and _retained(heading, body, fingerprint):
                # Removing markup may join words that are not adjacent in the
                # delivery. Only use individual visible characters to rule it out.
                folded, term = body.casefold(), query.casefold()
                hits = {}
                if term and term[0] in folded and term[-1] in folded:
                    hits = _search_index(body, published, received, query)
            cache[report] = proofs, hits
            size += 1 + len(proofs) + len(hits or {})
            while len(cache) > 1 and (size > capacity or len(cache) > 128):
                _, stale = cache.popitem(last=False)
                size -= 1 + len(stale[0]) + len(stale[1] or {})
        cache.move_to_end(report)
        proofs, hits = cache[report]
        identity = digest(exact_key(key, title, excerpt), title, excerpt, url, channel)
        if bytes.fromhex(identity) not in proofs:
            return _SKIP
        if hits is None:
            return _UNPROVEN
        return hits.get(identity, "")

    return read


def matches(owner, query, at, *, direct=False):
    """Search exactly the original that can be opened within this snapshot."""
    ticket = bindparam(None, callable_=_search_tickets.__next__)
    args = (
        ticket,
        Entry.owner_id,
        Entry.id,
        Entry.published_at,
        ArticleOrigin.created_at,
        Article.fingerprint,
        Article.title,
        Article.excerpt,
        Article.url,
        Article.channel,
    )
    token = func.coalesce(
        func.daily_search(*args),
        func.daily_search(*args, Entry.title, Entry.body, Entry.digest, query),
    )
    # A whole delivery may contain several articles. Compare only this article's
    # matching text hashes across its current receipts before the list is sliced.
    # Use one publication check for both fields and full text. Alternating
    # independent checks would reload an entire report for every article.
    result = case((direct, _FIELD), (_receipt(owner), token), else_=_SKIP)
    candidates = (
        select(result.label("hit"))
        .select_from(ArticleOrigin)
        .join(Entry, Entry.id == ArticleOrigin.entry_id)
        .where(
            ArticleOrigin.article_id == Article.id,
            ArticleOrigin.created_at <= at,
            news.public_origin(owner),
        )
        .correlate(Article)
        .subquery()
    )
    checks = (
        select(func.nullif(candidates.c.hit, _UNPROVEN).label("hit"))
        .where(candidates.c.hit != _SKIP)
        .limit(_MAX_REPORTS + 1)
        .subquery()
    )
    return select(
        or_(
            func.max(checks.c.hit) == _FIELD,
            and_(
                func.count() <= _MAX_REPORTS,
                func.min(checks.c.hit) != "",
                func.min(checks.c.hit) == func.max(checks.c.hit),
            ),
        )
    ).scalar_subquery()
