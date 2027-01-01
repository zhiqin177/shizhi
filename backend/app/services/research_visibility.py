"""Read-only research selection for briefs and continuous reading.

Every stored version remains discoverable in the library. Filter before slicing,
so totals, anchors, date groups and both neighbors describe the same items.
"""

from sqlalchemy import case, func, true

from app.services import quality, research_content
from app.services.research import (
    ACTION,
    ACTION_QUERY,
    CHAT,
    CONTACT,
    DELIVERY,
    FILLER,
    REQUEST,
    REQUEST_ACTION,
    short_receipt,
)
from app.services.research_permissions import permission_turn

HEAD = 400


def readable(title, answer_head):
    """Pure SQLite predicate. No row identities, source material or caches retained."""
    if not isinstance(title, str):
        return False
    title = title.strip()
    clean = FILLER.sub("", title).strip()
    request = REQUEST.match(clean)
    subject = FILLER.sub("", clean[request.end() :].strip()) if request else clean
    conditional = research_content.technical_question(subject)
    if (
        not clean
        or research_content.housekeeping(clean)
        or permission_turn(clean)
        or research_content.CONTEXT_ONLY.fullmatch(clean)
        or CHAT.fullmatch(clean)
        or CONTACT.fullmatch(clean)
        or quality.envelope(clean)
        or quality.interim(clean)
        or quality.agent_mail(clean)
        or quality.work_request(clean)
        or DELIVERY.search(subject)
        or (request and REQUEST_ACTION.search(subject))
        or (quality.administrative(clean) and not conditional)
        or (ACTION.search(subject) and not conditional and not ACTION_QUERY.search(subject))
    ):
        return False
    if not answer_head:
        return True
    if not isinstance(answer_head, str) or quality.agent_mail(answer_head):
        return False
    if len(answer_head) > HEAD:
        # A progress preamble may precede a substantive conclusion. Never
        # classify the entire reply as an update from a truncated prefix.
        return True
    if permission_turn(answer_head):
        return True
    answer = research_content.reply_content(answer_head.strip())
    return not (
        not answer
        or quality.noise(answer)
        or quality.work_request(answer)
        or CONTACT.fullmatch(answer)
        or DELIVERY.search(FILLER.sub("", answer))
        or short_receipt(answer)
    )


def searchable_body(category, body):
    """Hide absent replies before matching, ranking or paginating a reading search."""
    return case(
        (category != "question", body),
        (func.research_placeholder(func.substr(body, 1, research_content.REPLY_WINDOW)) == 1, ""),
        else_=body,
    )


def eligible(category, title, body):
    # SQLite's lazy CASE avoids evaluating or transferring text for reports.
    # For questions, inspect at most a bounded head instead of loading whole
    # answers for every candidate. This rule is not a source permission check.
    return case(
        (
            category == "question",
            func.research_readable(title, func.substr(body, 1, HEAD + 1)),
        ),
        else_=true(),
    )
