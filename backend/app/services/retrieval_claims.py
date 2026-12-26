"""Keep the requested actor and predicate together within a cited passage."""

import re
from dataclasses import replace

from app.services import retrieval_parts
from app.services.retrieval_speech import request_body
from app.services.retrieval_types import Passage, Plan

_CLAUSE = re.compile(r"[。；！\n，;]|,(?!\d)")
_CAPABILITY = re.compile(r"(?:是否)?支持(?P<verb>[\w ]{2,16})吗$")
_CONTINUATION = re.compile(
    r"^(?:实测|本次|当前|目前|平均|最高|最低|也|还|仅|并|且|但|可以|暂不|不|未|已|则|仍|却|同时|官方|实际|通常|此外|其中|而且|该[机款])"
)
_FOREIGN = re.compile(r"^(?:而|但是|但|另外)?[\w .+-]{2,28}$")
_PRICE = re.compile(r"票价|租金|运费|费用|价格|月费|年费|服务费")
_DAY_PRICE = re.compile(
    r"(?:工作日|平日|节假日|周末|假期|周[一二三四五六日天])(?:期间)?的?(?:票价|租金|运费|费用|价格|月费|年费|服务费)"
)
_DAY = re.compile(r"工作日|平日|节假日|周末|假期|周[一二三四五六日天]")
_NEG = r"(?:暂时|暂|尚)?(?:不|未)"


def _split_actor(text, actor, field, action):
    """Veto an explicit switch. A subjectless continuation can still qualify a claim."""
    conflicting = False
    for part in _CLAUSE.split(text):
        if not (clause := part.strip()) or field not in clause:
            continue
        if action:
            # “仅 X 支持” is an explicit exclusion, never the assertion
            # “X 支持” borrowed from a different subject's clause.
            if re.search(r"(?:仅|只有|仅限)[\w .+-]{2,16}支持", clause):
                continue
            cue = re.search(rf"(?:{_NEG})?支持", clause)
            if not cue or cue.start() > clause.index(field):
                continue
            head = clause[: cue.start()]
        else:
            head = clause[: clause.index(field)].rstrip().removesuffix("的")
        # A section heading may name the family, while the evidence line
        # repeats just the requested edition. Other editions remain ineligible.
        head = head.strip()
        if actor in head or (
            len(head) >= 2
            and (head.endswith(("版", "代", "型", "款")) or actor.endswith(" " + head))
            and actor.endswith(head)
            and "\n" in text
        ):
            return False
        while prefix := _CONTINUATION.match(head):
            head = head[prefix.end() :].strip()
        if _FOREIGN.fullmatch(head):
            conflicting = True
    return conflicting


def bind(plan: Plan, body: str, span: Passage) -> Passage:
    if span.kind != "result" or plan.intent not in ("fact", "lookup"):
        return span
    start, end = span.start, span.end
    quote = body[start:end]
    if _PRICE.search(plan.query) and _DAY_PRICE.search(quote) and not _DAY.search(plan.query):
        return replace(span, related=True, kind="discussion", score=min(span.score, 32.0))
    if "支持" not in plan.query and not _CLAUSE.search(quote.rstrip("。；！\n，; ")):
        return span
    question = request_body(plan.query).rstrip("？?！!。 ")
    if "支持" not in question:
        question = re.sub(
            r"^([\w .+-]{2,24}?)(?:可以|能够|能)([\w ]{2,16})吗$", r"\1支持\2吗", question
        )
    capability = _CAPABILITY.search(question)
    if not capability and not _CLAUSE.search(quote):
        return span
    actor = retrieval_parts.explicit_subject(question)
    if not actor or actor not in quote:
        return span
    if capability:
        field = capability["verb"]
    else:
        field = retrieval_parts.metric_name(question)
    if field and _split_actor(quote, actor, field, capability):
        return Passage(0, 0, 0.0, "missing")
    if capability and field and end < len(body):
        # Only expose the adjacent contradiction when both statements explicitly
        # name the same actor and capability. No joining or invented suffixes.
        name = re.escape(actor)
        verb = re.escape(field)
        direct = rf"{name}\s*(?P<neg>{_NEG})?支持{verb}[。；;！!]"
        first = re.fullmatch(direct, quote.strip())
        if first and (next_claim := re.match(r"\s*" + direct, body[end : start + 320])):
            if bool(first["neg"]) != bool(next_claim["neg"]):
                return replace(span, end=end + next_claim.end())
    return span
