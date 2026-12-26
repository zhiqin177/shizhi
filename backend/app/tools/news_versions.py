"""Compare explicit daily-report versions without treating measurements as versions."""

import re
import unicodedata

NAMES = {
    "gpt": "GPT",
    "deepseek": "DeepSeek",
    "gemini": "Gemini",
    "claude": "Claude",
    "qwen": "Qwen",
    "弦音": "弦音",
    "星图": "星图",
    "grok": "Grok",
    "chatgpt": "ChatGPT",
    "orca": "Orca",
    "llama": "Llama",
    "kimi": "Kimi",
    "glm": "GLM",
    "minimax": "MiniMax",
    "mistral": "Mistral",
    "豆包": "豆包",
    "通义千问": "通义千问",
    "文心": "文心",
    "seedance": "Seedance",
}
# Keep point versions, sizes, dated snapshots and release channels. A bare family never inherits a score.
VARIANT = r"pro|mini|nano|flash|lite|thinking|instant|codex|max|preview|exp|plus|turbo|sonnet|opus|haiku|instruct|chat|fast|ultra|vision|audio|realtime|beta|\d+b"
MODEL = re.compile(
    r"(?<![a-z0-9])(?P<family>gpt|chatgpt|deepseek|gemini|claude|qwen|弦音|星图|grok|orca|llama|kimi|glm|minimax|mistral|豆包|通义千问|文心|seedance)[ -]*"
    r"(?P<version>(?:(?:opus|sonnet|haiku)[ -]+)?[vrkm]?\d+(?:\.\d+)*(?:[a-z](?![a-z]))?"
    r"(?:-[a-z0-9]+(?:\.[0-9]+)*| (?:" + VARIANT + r")(?![a-z0-9]))*)"
    r"(?![a-z0-9_-]|\.\d)",
    re.I,
)


def normalize_topic(value):
    return " ".join(unicodedata.normalize("NFKC", value).replace("‑", "-").replace("–", "-").split())


def _topics(text):
    names = set()
    for match in MODEL.finditer(text):
        family = NAMES[match["family"].casefold()]
        version = match["version"].lower().replace(" ", "-")
        if family == "DeepSeek" and version.startswith(("r", "v")):
            version = version[0].upper() + version[1:]
        names.add(f"{family}-{version}")
    return names


def topics(text):
    return _topics(normalize_topic(text))


# An unqualified number is not a model name. Compare complete components, never
# substrings (2.0 / 2.01, Pro / Mini). A field boundary ends the previous claim.
TOKEN = re.compile(
    rf"(?<![a-z0-9.])(?:{VARIANT}|[vrkm]?\d+(?:\.\d+)*(?:[a-z](?![a-z]))?)(?![a-z0-9]|\.\d)",
    re.I,
)
PARALLEL = r"\bvs\.?|\bversus|\band|和|与|及|、|/|对比|相比"
COMPARE = rf"{PARALLEL}|\bor|→|升到|升级到"
COMPARISON = re.compile(rf"(?:{COMPARE})\s*$", re.I)
# Full model names are always checked first. Only scan short names if the
# normalized text contains a comparison or a version/test qualifier.
JOIN = re.compile(COMPARE, re.I)
QUALIFIER = re.compile(r"版|只|仅|未|没有|v\d", re.I)
VERSION = re.compile(r"(?:(?:新|旧|老|原|当前|上一)版(?:本)?|版本号?)\s*[:为是]?\s*$")
EXCLUSIVE = re.compile(r"(?:只|仅)(?:适用于|针对|测(?:试|评)?了?|评测了?)\s*$")
MEASURE = re.compile(
    r"\s*(?:毫秒|微秒|秒|分钟?|小时|天|年|月|日|次|轮|组|个|条|段|倍|%|元|美元|帧|字|"
    r"ms|s|fps|tokens?|[kmg]b|[kmg]?hz)",
    re.I,
)
DATE = re.compile(r"\d{4}\.\d{1,2}(?:\.\d{1,2})?")
UNTESTED = r"\s*(?:尚|还|暂|并)?(?:未|没有)(?:进行)?(?:实测|测试|评测|验证|测)(?:过)?(?=$|[。.,!?、;:])"
NO_TARGET_TEST = re.compile(r"(?:新|本|该|此|当前)版(?:本)?" + UNTESTED)
NO_TEST = re.compile(r"\s*(?:版(?:本)?)?" + UNTESTED)
PAIR = re.compile(
    rf"(?<![a-z0-9])({VARIANT})\s*(?:版(?:本)?)?\s*"
    rf"(?:{PARALLEL})\s*({VARIANT})(?![a-z0-9])",
    re.I,
)
DEVICE = re.compile(
    r"(?:(?<![a-z0-9])(?:ipad|iphone|macbook|mac|pixel|surface|airpods)(?:\s*\d+)?|手机|平板|设备|机型)"
    r"\s*[:为]?\s*$",
    re.I,
)


def mixed_variants(text):
    for pair in PAIR.finditer(text):
        if pair[1].casefold() == pair[2].casefold() or DEVICE.search(text[: pair.start()]):
            continue
        if not NO_TEST.match(text, pair.end()):
            return True
    return False


def conflicts(topic, fields, *, benchmark):
    """Check source and submitted facts separately, against the same target."""
    text = normalize_topic("。".join(fields))
    if _topics(text) - {topic}:
        return True
    comparison = JOIN.search(text)
    if not comparison and not (benchmark and QUALIFIER.search(text)):
        return False
    if benchmark and (NO_TARGET_TEST.search(text) or (comparison and mixed_variants(text))):
        return True
    model = MODEL.fullmatch(topic)
    version = model["version"] if model else topic
    components = {part.removeprefix("v") for part in re.split("[ -]", version.casefold())}
    for token in TOKEN.finditer(text):
        value = token[0].casefold()
        after = text[token.end() :].lstrip()
        if DATE.fullmatch(value) or MEASURE.match(after) or value.endswith("s") and value[0].isdigit():
            continue
        same = value.removeprefix("v") in components
        if benchmark and NO_TEST.match(after):
            if same:
                return True
            continue
        if same:
            continue
        before = text[: token.start()]
        if DEVICE.search(before):
            continue
        if "." in value and COMPARISON.search(before):
            return True
        if benchmark and (
            after.startswith("版")
            or VERSION.search(before)
            or EXCLUSIVE.search(before)
            or re.match(r"v\d", value)
        ):
            return True
    return False
