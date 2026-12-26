"""Remove a single spoken request preamble, never words inside the subject."""

import re

_REQUEST = re.compile(
    r"^\s*(?:我记不清了[，,]\s*|"
    r"(?:(?:我(?:就)?|就)?想(?:问问?|查查|了解|知道|看看|弄清楚|核对|复核|确认)|"
    r"(?:请(?:帮忙|帮我)?|麻烦(?:你|您)?(?:帮忙|帮我)?|劳烦|帮忙|帮我)"
    r"(?:问问?|查查|看看|找找?|说说|核对|复核|确认)|借问)"
    r"(?:一下|下(?!午|周|月|年|班|单|车|次|降|载|线|架|雨|雪|个|半|旬|一|游|方|楼|限))?[，,、]?\s*)"
)


def request_body(text: str) -> str:
    """Only call this for the first, unquoted and unprotected query fragment."""
    match = _REQUEST.match(text)
    if not match:
        return text
    return text[match.end() :]
