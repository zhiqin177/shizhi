"""Local first-pass evidence and a bounded, per-question supplement for review."""

import heapq
import re
from itertools import zip_longest

from app.schemas import library_ask as spec
from app.schemas.retrieval import Retrieve
from app.services import ask_passages, library_ask, retrieval
from app.tools import sentence_vectors

LIMIT = 6
_WORDS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
_FILLERS = (
    "一二三四五六七八九十点的了是在和与有为这那从我你把各几多少个什么哪要到能就还呢吗它而后也上下请着"
)


def _tokens(text):
    chars, grams = set(), set()
    for part in _WORDS.findall(ask_passages.STOP.sub(" ", text.casefold())):
        if part.isascii():
            grams.add(part)
        else:
            chars.update(part)
            grams.update(part[i : i + n] for n in (2, 3) for i in range(len(part) - n + 1))
    chars.difference_update(_FILLERS)
    return chars, grams - ask_passages.BORING


def _overlaps(items, key, start, end):
    return any(c.id == key and c.start < end and start < c.end for c in items)


def _leads(db, owner, options, items):
    q = options.q
    queries = [_tokens(s) for s in dict.fromkeys([q, *ask_passages.questions(q)[:5]])]
    heaps = [[] for _ in queries]
    for key, version, updated, body in db.execute(ask_passages.corpus(db, owner, options)):
        # One lead per source and clause. A repetitive long article cannot use
        # up an entire heap, but two distinct questions may hit different spans.
        best = [None] * len(queries)
        for start, end in ask_passages._spans(body):
            if _overlaps(items, key, start, end):
                continue
            chars, grams = _tokens(body[start:end])
            for i, (q_chars, q_grams) in enumerate(queries):
                shared = len(chars & q_chars)
                matched = grams & q_grams
                if not matched and shared < 2:
                    continue
                score = shared + sum(len(g) * 2 for g in matched)
                if best[i] is None or score > best[i][0]:
                    best[i] = (score, updated, key, version, start, end)
        for heap, hit in zip(heaps, best, strict=True):
            if hit is not None:
                if len(heap) < LIMIT:
                    heapq.heappush(heap, hit)
                else:
                    heapq.heappushpop(heap, hit)

    # Round robin across the whole question and each subquestion, never
    # holding a list of document bodies beyond the current database batch.
    for rank in zip_longest(*(sorted(h, reverse=True) for h in heaps)):
        for hit in rank:
            if hit is not None:
                yield hit


def rank_locally(ask: spec.Ask, answer: spec.Answer) -> spec.Answer:
    """Use the same evidence as the answer. Never remove a dissenting passage."""
    queries = [_tokens(x) for x in dict.fromkeys([ask.q, *ask_passages.questions(ask.q)[:5]])]

    def relevance(item):
        chars, grams = _tokens(item.quote)
        scores = [len(chars & c) + sum(len(g) * 2 for g in grams & terms) for c, terms in queries]
        return max(scores), sum(scores)

    return answer.model_copy(update={"items": sorted(answer.items, key=relevance, reverse=True)})


def _semantic_leads(db, owner, options, leads, capability):
    # At most six leads per clause, for at most six clauses. Resolve the
    # current owner and edition again before reading each exact source span.
    rows = []
    texts = []
    seen = set()
    for hit in leads:
        _, _, key, version, start, end = hit
        identity = (key, version, start, end)
        if identity in seen:
            continue
        seen.add(identity)
        found = library_ask._original(db, owner, key, version, options.project_id)
        if found is None:
            continue
        text = found[0].body[start:end]
        if not text.strip():
            continue
        rows.append(hit)
        texts.append(text)
    if not rows:
        return []
    distances = sentence_vectors.distances(capability, options.q, texts)
    return [rows[i] for i in sorted(range(len(rows)), key=distances.__getitem__)]


def rank_semantically(ask, answer, capability):
    distances = sentence_vectors.distances(capability, ask.q, [item.quote for item in answer.items])
    items = [answer.items[i] for i in sorted(range(len(answer.items)), key=distances.__getitem__)]
    return answer.model_copy(update={"items": items})


def expand(db, owner, ask: spec.Ask, answer: spec.Answer, *, vectors=None) -> spec.Answer:
    """Build a review slate from _answer in its original read snapshot."""
    options = Retrieve(q=ask.q, project_id=ask.project_id, limit=16)
    if answer.status == "clarify" and retrieval.retrieve(db, owner, options).choices:
        # Never silently choose an unresolved edition or product variant.
        return answer

    items = list(answer.items)
    if len(items) < LIMIT:
        leads = _leads(db, owner, options, items)
        if vectors is not None:
            leads = _semantic_leads(db, owner, options, leads, vectors)
        for _, _, key, version, start, end in leads:
            if _overlaps(items, key, start, end):
                continue
            found = library_ask._original(db, owner, key, version, ask.project_id)
            if found is None:
                continue
            edition, title = found
            items.append(
                spec.Citation(
                    id=key,
                    version=version,
                    edition_id=edition.id,
                    project_id=ask.project_id,
                    title=title,
                    start=start,
                    end=end,
                    quote=edition.body[start:end],
                )
            )
            if len(items) == LIMIT:
                break
    if not items:
        return answer
    return spec.Answer(
        status="partial",
        message="这些原文可能相关，还没有逐项核对。",
        queries=answer.queries,
        items=items,
        truncated=answer.truncated,
    )
