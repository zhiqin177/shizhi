"""Read-only questions with current-edition evidence, no provider access."""

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.library import Entry, ProjectLink
from app.repositories.owned import owned
from app.schemas import library_ask as spec
from app.schemas.retrieval import Retrieve
from app.services import ask_passages as passages
from app.services import library, model_choices, provenance, retrieval
from app.services.research_permissions import permission_turn


def _original(db, owner, key, version, project):
    row = owned(db, Entry, owner, key, version)
    if row.missing or "body" in row.edits or not row.body:
        return None
    if row.category == "question" and (
        permission_turn(row.edits.get("title", row.title)) or permission_turn(row.body)
    ):
        return None
    if project is not None:
        link = db.scalar(
            select(ProjectLink.id).where(
                ProjectLink.owner_id == owner,
                ProjectLink.entry_id == key,
                ProjectLink.project_id == project,
            )
        )
        if not link:
            return None
    proof = provenance.evidence(db, owner, key, version=version)
    if (
        proof.body.kind != "original"
        or not proof.body.edition_id
        or not any(s.relation == "supports" for s in proof.sources)
    ):
        return None
    edition = library.edition_body(db, owner, key, proof.body.edition_id)
    if edition.body != row.body:
        return None
    return edition, row.edits.get("title", row.title)


def _resolve(db, owner, item):
    found = _original(db, owner, item.id, item.version, item.project_id)
    if not found:
        raise conflict()
    edition, title = found
    if (
        edition.id != item.edition_id
        or title != item.title
        or item.end > len(edition.body)
        or edition.body[item.start : item.end] != item.quote
        or not item.quote.strip()
    ):
        raise conflict()
    return edition.body


def _answer(db, owner, ask):
    options = Retrieve(q=ask.q, project_id=ask.project_id, limit=16)
    first = retrieval.retrieve(db, owner, options)
    queries = [ask.q]
    if (
        first.status == "clarify"
        and not first.items
        and (first.choices or len(passages.questions(ask.q)) < 2)
    ):
        return spec.Answer(
            status="clarify",
            message=first.clarify or "请写明要查的对象或版本。",
            queries=queries,
            items=[],
        )
    stmt = passages.corpus(db, owner, options)
    words = passages.terms(db, stmt, ask.q) if passages.needs_search(first) else []
    queries.extend(w for w in words if w != ask.q.lower())
    ranked = passages.candidates(db, stmt, ask.q, words, first)
    refs = []
    cache = {}
    covered = set()
    best = {}
    truncated = False
    clue = None
    # Give each question fragment a chance before filling unused space.
    for round_no in (0, 1):
        for span in ranked:
            if not round_no and covered.issuperset(span.terms):
                continue
            if span.key not in cache:
                cache[span.key] = _original(db, owner, span.key, span.version, ask.project_id)
            original = cache[span.key]
            if original is None:
                continue
            edition, title = original
            if not passages.accepts(ask.q, edition.body, span):
                if clue is None and passages.context_only(ask.q, edition.body, span):
                    clue = spec.Citation(
                        id=span.key,
                        version=span.version,
                        edition_id=edition.id,
                        project_id=ask.project_id,
                        title=title,
                        start=span.start,
                        end=span.end,
                        quote=edition.body[span.start : span.end],
                    )
                continue
            if any(r.id == span.key and r.start < span.end and span.start < r.end for r in refs):
                continue
            if (
                len(span.terms) == 1
                and best.get(span.key, 0) > span.score + 2
                and not set(passages.SCOPE.findall(ask.q)).intersection(
                    passages.SCOPE.findall(edition.body[span.start : span.end])
                )
            ):
                continue
            if len(refs) == 6:
                truncated = True
                break
            quote = edition.body[span.start : span.end]
            if not quote.strip():
                continue
            refs.append(
                spec.Citation(
                    id=span.key,
                    version=span.version,
                    edition_id=edition.id,
                    project_id=ask.project_id,
                    title=title,
                    start=span.start,
                    end=span.end,
                    quote=quote,
                )
            )
            covered.update(span.terms)
            best.setdefault(span.key, span.score)
    refs.sort(key=lambda r: (r.title, r.id, r.start))
    if not refs and clue is not None:
        refs.append(clue)
        status, message = "partial", "这里只提到了相关事项，原文还没有给出你问的具体信息。"
    elif not refs:
        status, message = "empty", "没有找到可核对的原文。可以补充资料名、对象或时间。"
    elif passages.differs(ask.q, refs):
        status, message = "conflict", "几处记录的说法不同。请先核对时间和范围，暂时无法确定采用哪一个。"
    elif truncated or passages.incomplete(ask.q, refs):
        status, message = "partial", "这里只找到部分依据。请先看原文，缺少的信息暂时无法确认。"
    else:
        status, message = "evidence", "找到了相关原文，点开引文可以核对上下文。"
    return spec.Answer(status=status, message=message, queries=queries, items=refs, truncated=truncated)


def ask(factory, owner, data):
    # The default stays local. A saved local choice enables the bounded supplementary
    # pass or the relevance ordering without implying permission to send the question.
    from app.services import ask_candidates

    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        prior = model_choices.choice_stamp(db, owner, "retrieval", "rerank")
        answer = _answer(db, owner, data)
        supplement = answer.status in ("partial", "empty") and len(answer.items) < ask_candidates.LIMIT
        choices = {task: key for task, _, key, _ in prior}
        tasks = set()
        if supplement:
            tasks.add("retrieval")
        if len(answer.items) > 1 or (supplement and choices.get("retrieval") in ("local", "embedding")):
            tasks.add("rerank")
        vectors = model_choices.checked_vectors(prior, tasks)
        if supplement and (
            choices.get("retrieval") == "embedding"
            or model_choices.local_selected(db, owner, "retrieval")
        ):
            if choices.get("retrieval") == "embedding":
                expanded = ask_candidates.expand(db, owner, data, answer, vectors=vectors)
            else:
                expanded = ask_candidates.expand(db, owner, data, answer)
            if len(expanded.items) > len(answer.items):
                answer = expanded
        if len(answer.items) > 1:
            if choices.get("rerank") == "embedding":
                answer = ask_candidates.rank_semantically(data, answer, vectors)
            elif model_choices.local_selected(db, owner, "rerank"):
                answer = ask_candidates.rank_locally(data, answer)
    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        if model_choices.choice_stamp(db, owner, "retrieval", "rerank") != prior:
            raise conflict()
        for item in answer.items:
            _resolve(db, owner, item)
    return answer


def reference(factory, owner, item):
    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        body = _resolve(db, owner, item)
    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        if body != _resolve(db, owner, item):
            raise AppError("stale_version", "原文已变化，请重新查找。", 409)
    return spec.Reference(**item.model_dump(), body=body)
