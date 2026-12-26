"""Secondary reads only over the effective, scoped edition.

SQL needles admit candidates, never evidence. Recover local search terms from a
single sentence, then score the complete document so that section headings,
questions, subsequent corrections and adjacent qualifications are not lost.
"""

import re
from dataclasses import dataclass, replace

from app.services import retrieval_claims, retrieval_direction, retrieval_paraphrase, retrieval_rank
from app.services import retrieval_segments as segments
from app.services.retrieval_types import Passage, Plan


@dataclass(frozen=True, slots=True, repr=False)
class Request:
    source: Plan
    segment: segments.Probe | None
    hints: tuple[str, ...]


def prepare(plan: Plan) -> Request | None:
    probe = segments.probe(plan)
    if probe and probe.hints:
        return Request(plan, probe, probe.hints)
    return None


_TIMED = re.compile(
    r"几|多少|[前后]|周|星期|礼拜|月|多久|多长时间|[零〇一二三四五六七八九十两0-9](?:个?工作日|天|周|年|个月|秒|小时|分钟)"
)
_SENTENCE = re.compile(r"[^。！？；!?;\r\n]+[。！？；!?;]?")


def check_request(plan: Plan, body: str, span: Passage) -> Passage:
    question = plan.query
    if plan.intent == "history":
        question = re.sub(r"(?:修订|修改|改动|更正)前", " ", question)
    if span.kind not in ("result", "discussion") or plan.intent == "outline":
        return span
    quote = body[span.start : span.end]
    if (
        retrieval_paraphrase.disavowed(quote)
        or not retrieval_direction.fits(question, quote)
        or (_TIMED.search(question) and not segments.time_fits(question, quote))
    ):
        return Passage(0, 0, 0.0, "missing")
    return retrieval_claims.bind(plan, body, span)


def _bind(req: Request, title: str, sentence: str):
    if req.segment and (reading := segments.bind(req.segment, sentence)):
        return *reading, 0.0
    return None


def _readings(req: Request, title: str, body: str):
    # Never crop a sentence to make a qualifier disappear. The primary
    # retriever still covers long windows, spanning paragraphs and tables.
    all_ascii = any(h.isascii() for h in req.hints)
    seen = set()
    for match in _SENTENCE.finditer(body):
        if match.end() - match.start() > 320:
            continue
        line = match[0]
        if not all_ascii and not any(h in line or h in title for h in req.hints):
            continue
        local = _bind(req, title, line)
        if local and local not in seen:
            seen.add(local)
            yield local


def _witness(req: Request, title: str, quote: str, plan: Plan):
    # A leading title or following restriction can be in the quote. Every
    # core term must still have a witness within the same source sentence.
    for reading in _readings(req, title, quote):
        if reading[0] == plan:
            return reading
    return None


def find(req: Request, title: str, body: str, category: str) -> Passage | None:
    if not body:
        return None
    best = None
    for local, _, _ in _readings(req, title, body):
        span = retrieval_rank.rank(local, title=title, body=body, tags=(), category=category)
        span = check_request(req.source, body, span)
        if not span.end or span.kind in ("missing", "plan"):
            continue
        verified = _witness(req, title, body[span.start : span.end], local)
        if not verified:
            continue
        _, partial, _ = verified
        if partial or span.related:
            span = replace(span, kind="discussion", score=min(32.0, span.score), related=True)
        if best is None or span.score > best.score:
            best = span
    return best
