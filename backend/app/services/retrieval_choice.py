"""Resolve edition families or an explicit pointer to conflicting, self-named versions."""

import re
from decimal import Decimal, InvalidOperation

from app.services.retrieval_intent import asks_all_variants
from app.services.retrieval_terms import NUMBER_PATTERN, UNIT_PATTERN
from app.services.retrieval_types import Passage, Plan

# family, edition, kind of comparison, normalised value
Outcome = bool | tuple[str, Decimal]
# An unresolved pointer can identify documents without proving a shared product.
Variant = tuple[str | None, str, str, Outcome]

_CHANNEL = r"(?:零售|团购|批发|直销|分销|直营|经销|门店|线上|线下|电商)"
_VARIANT = re.compile(
    r"(?:[甲乙丙丁戊己庚辛壬癸一二三四五六七八九十]|[A-Za-z]\d*|\d+)(?:型|款|版(?!本)|代)"
    rf"|{_CHANNEL}(?:版|渠道)"
    r"|(?:基础|标准|专业|企业|个人|增强|免费|付费|旗舰|教育|轻量|桌面|移动)版"
    r"|(?<![a-z0-9])(?:mini|pro|max|plus|ultra|v\d+(?:\.\d+)*)(?![a-z0-9])",
    re.I,
)
_ORDINAL = re.compile(r"(?:第|上|下|前|这|那|同)\s*[\d零〇一二两三四五六七八九十百千万]*\s*$")
_CAPABILITY = re.compile(
    r"(?P<negative>不再|尚未|暂未|仍未|暂不|并不|不能|无法|没有|不|未)?"
    r"(?:支持|允许|兼容|提供|具备|开放|可以|能够)"
    r"|(?P<blocked>不能|无法|禁止|不可|未能)"
    r"|(?:(?<![功性技智潜本可])能|(?<![认许])可)(?!能|否)"
)
_DIRECT = re.compile(
    rf"(?:[本该](?:版本?|渠道))?(?:用户)?(?:{_CAPABILITY.pattern})(?P<action>[\w ]{{2,}})[。.]?"
)
_QUALIFIED = re.compile(r"(?:(?<!模)拟|计划|预计|将|或许|可能|未必|不一定|是否|并非|不会|不|未)\s*$")
_REQUIRED = re.compile(r"(不再需要|无需|不需要|不必|不用|无须|并非必须)|需要|必须")
_COMPARE = re.compile(
    r"分别|哪一?[些款个种版型]|各(?:个?版(?!本)|款)|对比|比较|区别|差异|同时|都能|均可|实验|研究|实测"
)
_MEASUREMENT = re.compile(
    rf"(?<![a-zA-Z0-9+−-])(?<!\d[.,])({NUMBER_PATTERN})[^\S\r\n]*({UNIT_PATTERN})(?![a-zA-Z0-9/])"
)
_SIZE_QUESTION = re.compile(r"多少|多大|几[个份次台秒分天人]|多长|多久|多高|多快|上限|下限|多重")
_REQUIREMENT = re.compile(r"需要|必须|用不用|要不要|必需")

# A title delimiter can establish a new label without a catalog of channels.
# Parse the label at a boundary before interpreting 版 in a product name.
_BOUNDARY = r"[\s|｜·:：/／()（）【】\[\]—–-]"
_TAG = r"[\u3400-\u9fffA-Za-z0-9]{2,12}(?:版|渠道)"
_TAIL = r"[)）】\]]?\s*(?:(?:使用|产品|功能|服务)?(?:指南|说明书?|须知|规则|手册|指引|条款|介绍))?"
_SUFFIX = re.compile(rf"{_BOUNDARY}+(?P<tag>{_TAG}){_TAIL}$")
_PREFIX = re.compile(rf"^(?P<tag>{_TAG}){_BOUNDARY}+")
_COMPACT = re.compile(
    r"^.+(?:支付|钱包|通行证|账户|平台|系统|软件|应用|卡|券)"
    rf"(?P<tag>\w{{1,4}}(?:(?:店|柜台|站|厅|端|商|门市)版|渠道)){_TAIL}$"
)
_LOCAL_TAG = re.compile(rf"^(?P<tag>{_TAG})(?=[:：\s]|用户|顾客|客户|{_CAPABILITY.pattern})")
_DOCUMENT = re.compile(
    r"对照|对比|比较|报告|评测|测评|实验室|研究|调研|机构|团队|作者|编写|草稿|初稿|更新|修订|修正|校正|"
    r"原始|历史|最初|排版|重印|再版|改版|定稿|最终|早期版|最新版|"
    r"第\s*[零〇一二三四五六七八九十几Nn\d]+\s*版|[上下前]一版"
)
_HEAD = re.compile(
    r"(?:本|这|该|此)个?(?:版本?|渠道|产品|服务|应用|系统)|它|(?:用户|顾客|客户)|"
    r"(?:目前|现在|现已|暂时|当前|暂|仍然?|已|也|但(?:是)?|且|则|还)"
)


def _labels(text):
    for match in _VARIANT.finditer(text):
        word = match[0].casefold()
        # 第十二版 and 上一版 refer to revision history, not two offers.
        if re.fullmatch(r"[\d一二三四五六七八九十]+版", word) and _ORDINAL.search(
            text[: match.start()]
        ):
            continue
        if word.endswith("渠道"):
            family = "渠道"
        elif word[-1] in "型款版代":
            family = word[-1]
        elif word.startswith("v"):
            family = "version"
        else:
            family = "edition"
        yield match, family, word


def _edition_labels(text):
    for _, family, name in _labels(text):
        yield family, name


def requested_editions(query: str) -> dict[str, str]:
    """An explicit model name restricts evidence, including names split into tokens."""
    labels = {}
    for family, name in _edition_labels(query):
        labels.setdefault(family, set()).add(name)
    return {key: next(iter(values)) for key, values in labels.items() if len(values) == 1}


def agrees_with_editions(expected: dict[str, str], text: str, context: str) -> bool:
    """A local variant overrides an umbrella title. Check the closest section first."""
    pending = expected.copy()
    for field in (text, *reversed(context.splitlines())):
        seen = {}
        for family, name in _edition_labels(field):
            if family in pending:
                seen.setdefault(family, set()).add(name)
        for family, names in seen.items():
            if pending.pop(family) not in names:
                return False
        if not pending:
            break
    return True


def _outcome(query: str, excerpt: str, groups=()) -> tuple[str, Outcome] | None:
    """Do not infer a single quantity from a range or several measurements."""
    if _SIZE_QUESTION.search(query):
        values = _MEASUREMENT.findall(excerpt)
        if len(values) != 1:
            return None
        number, unit = values[0]
        try:
            amount = Decimal(number.replace(",", "").replace("−", "-"))
        except InvalidOperation:
            return None
        # Preserve unit case in the result. A measurement from a different
        # dimension cannot be compared merely because the numbers differ.
        return "unit:" + unit.casefold(), (unit, amount)
    if _REQUIREMENT.search(query):
        outcomes = {bool(m[1]) for m in _REQUIRED.finditer(excerpt)}
        if len(outcomes) == 1:
            return "requirement", outcomes.pop()
    # A verdict about a different action in the same passage cannot decide
    # this question. Keep the operation as part of the comparison key.
    outcomes = set()
    query = query.casefold()
    for clause in re.split(r"[，,。！？!?；;\n]", excerpt):
        for match in _CAPABILITY.finditer(clause):
            if _QUALIFIED.search(clause[: match.start()]):
                continue
            action = clause[match.end() :].strip(" ：:.").removesuffix("功能").strip().casefold()
            if len(action) >= 2 and action in query:
                # Supporting the object alone does not assert the whole requested action.
                if any(action in g[0].casefold() and len(g[0]) > len(action) for g in groups if g):
                    continue
                blocked = bool(match["negative"] or match["blocked"])
                outcomes.add(("capability:" + action, blocked))
    if len(outcomes) == 1:
        return outcomes.pop()
    return None


def _named_offer(title: str, excerpt: str):
    """Return the exact name span only when its product boundary is recoverable."""
    if m := _SUFFIX.search(title) or _PREFIX.match(title):
        tag = m["tag"]
        if tag.count("版") + tag.count("渠道") == 1:
            return m.span("tag")
        return None
    if title.count("版") + title.count("渠道") != 1:
        return None
    # A separately named local subject can segment an otherwise opaque title.
    if m := _LOCAL_TAG.match(excerpt):
        tag = m["tag"]
        start = title.rfind(tag)
        if start > 0 and re.fullmatch(_TAIL, title[start + len(tag) :]):
            return start, start + len(tag)
    # Without visible boundaries require both a product noun and a channel
    # noun. A shared string prefix alone does not identify a product.
    if m := _COMPACT.match(title):
        return m.span("tag")
    return None


def _product(heading: str) -> str:
    """Keep the subject, excluding a document suffix or a second edition label."""
    name = re.sub(rf"^{_BOUNDARY}+|{_BOUNDARY}+$", "", heading)
    name = re.sub(
        rf"(?:{_BOUNDARY}+(?:版本|渠道)|的?(?:版本|使用|操作)?(?:指南|说明书?|手册))$", "", name
    )
    if re.search(rf"(?:版|渠道)(?:{_BOUNDARY}|与|及|和|或|$)", name):
        return ""
    return name


def _pointer(plan: Plan, title: str, excerpt: str) -> Variant | None:
    """Only an explicit pointer can make two independently named documents choices."""
    if not re.search(r"[这那](?:一?个)?版", plan.query) or not (m := _LOCAL_TAG.match(excerpt)):
        return None
    tag = m["tag"]
    # The complete designation in the quoted assertion must identify its
    # own heading. Never infer a common product by trimming a shared prefix.
    if (
        not tag.endswith("版")
        or tag.count("版") != 1
        or tag.casefold() in plan.query.casefold()
        or re.search(r"[旧新前后初原老]版$", tag)
    ):
        return None
    if title != tag:
        stem = tag[:-1]
        tail = title.removeprefix(stem).lstrip(" ·｜|—-")
        # Require the full self-designation at the start of the title. The
        # remaining descriptive heading cannot supply another offer, scope
        # or time qualification. Never strip a shared prefix from two titles.
        if (
            tail == title
            or not title.startswith(stem)
            or not re.fullmatch(r"[\u3400-\u9fff]{2,6}", tail)
        ):
            return None
        if re.search(
            r"[和与或及将仅限在于]|对照|其他|别的|旧稿|版本|旧版|新版|前|后|时期|期间|期$|时$|会员|免费|收费|周[一二三四五六日末]|须|禁",
            tail,
        ) or _CAPABILITY.search(tail):
            return None
    claim = excerpt[m.end() :].strip(" ：:")
    if not _DIRECT.fullmatch(claim):
        return None
    if outcome := _outcome(plan.query, claim, plan.groups):
        return None, tag.casefold(), *outcome
    return None


def _local_claims(excerpt: str, title: str, product: str, tag: str, query: str):
    """Only an assertion under this heading or naming this offer can disambiguate."""
    names = (title, product + tag, product + "的" + tag, tag + product, tag, product)
    # A heading may add a feature description between a name and its tag.
    # Keep the full heading for grouping. Only the repeated tag can bind it.
    if product.endswith(("能力", "功能", "参数", "权限")) and (local := _LOCAL_TAG.match(excerpt)):
        subject = local["tag"]
        if (
            subject.endswith(tag)
            and len(subject) >= len(tag) + 2
            and product.startswith(subject[: -len(tag)])
        ):
            names = (subject, *names)
    for sentence in re.split(r"[。；;\n]", excerpt):
        if "?" in sentence or "？" in sentence:
            continue
        for clause in re.split(r"[，,]", sentence):
            clause = clause.strip()
            for name in names:
                if clause.startswith("在" + name + "中"):
                    clause = clause[2 + len(name) :].lstrip(" ：:")
                    break
                if clause.startswith(name):
                    clause = clause[len(name) :].lstrip(" ：:").removeprefix("的")
                    break
            while prefix := _HEAD.match(clause):
                clause = clause[prefix.end() :].lstrip()
            if not clause:
                continue
            # A condition can be part of the user's own question, not a
            # licence to compare two unrelated conditions.
            if not _CAPABILITY.match(clause):
                condition = re.match(r"\w{1,16}?(?:时|后|前|下|用户|商户|会员|持卡人)", clause)
                if condition and condition[0] in query:
                    clause = clause[condition.end() :]
            if _CAPABILITY.match(clause):
                yield clause
            else:
                # A new subject also governs a following subjectless clause.
                break


def variant(plan: Plan, title: str, body: str, passage: Passage) -> Variant | None:
    if plan.intent != "fact" or passage.related or passage.kind not in ("result", "discussion"):
        return None
    if _COMPARE.search(plan.query) or asks_all_variants(plan.query) or any(_labels(plan.query)):
        return None
    excerpt = body[passage.start : passage.end].strip().removeprefix("# " + title).strip()
    capability = not (_SIZE_QUESTION.search(plan.query) or _REQUIREMENT.search(plan.query))
    if capability and _DOCUMENT.search(title):
        return None
    if capability and (span := _named_offer(title, excerpt)):
        start, end = span
        tag = title[start:end]
        before, after = title[:start], title[end:]
        dimension = "渠道" if tag.endswith("渠道") else "版"
        edition = tag.casefold()
        product = _product(before or after)
        if (
            not product
            or (len(product) == 1 and not excerpt.startswith((product + tag, tag)))
            or product in {"通用", "产品", "说明", "版本", "渠道", "服务", "功能", "应用", "系统"}
            or edition in plan.query.casefold()
        ):
            return None
        before, after = product, ""
    elif len(labels := list(_labels(title))) == 1:
        match, dimension, edition = labels[0]
        tag = match[0]
        before, after = title[: match.start()], title[match.end() :]
        product = "".join(ch for ch in before + after if ch.isalnum())
    else:
        return _pointer(plan, title, excerpt) if capability and not labels else None
    if not product or re.fullmatch(
        r"(?:通用|功能|产品|服务|版本|渠道|使用|测试|实测)?(?:说明|报告|指南|规则|记录)", product
    ):
        return None
    if capability and dimension in ("版", "渠道"):
        if re.search(
            r"[，,；;。]\s*(?:但是?|且|并)?(?:仅限|只限|限于|前提是|条件是|只有|除非|需先)", excerpt
        ):
            return None
        # Do not discard the second half of an explicit comparison.
        if re.search(r"[，,。；;\n]\s*\S", excerpt) and not _outcome(plan.query, excerpt, plan.groups):
            return None
        excerpt = "。".join(_local_claims(excerpt, title, product, tag, plan.query))
        if not excerpt:
            return None
    if any(name != edition for family, name in _edition_labels(excerpt) if family == dimension):
        return None
    if passage.kind == "discussion":
        # A short declarative 可/不可 can be ranked as discussion. Only the
        # exact assertion may prompt a choice; never upgrade its evidence.
        claim = excerpt.removeprefix(title).removeprefix(tag).lstrip(" ：:")
        short = _DIRECT.fullmatch(claim)
        if not short or short["action"].casefold() not in plan.query.casefold():
            return None
        excerpt = claim
    outcome = _outcome(plan.query, excerpt, plan.groups)
    if outcome is None:
        return None
    family = f"{before}{{{dimension}}}{after}".casefold()
    return family, edition, *outcome


def alternatives(matches):
    families = {}
    for item in matches:
        if item.variant:
            family, edition, comparison, value = item.variant
            variants = families.setdefault((family, comparison), {})
            variants.setdefault(edition, {}).setdefault(value, item.id)
    for variants in families.values():
        # Naming a single edition cannot resolve conflicts within that edition.
        if any(len(outcomes) != 1 for outcomes in variants.values()):
            continue
        if len({next(iter(outcomes)) for outcomes in variants.values()}) > 1:
            return [next(iter(outcomes.values())) for outcomes in variants.values()]
    return []


# Keep document revisions (第二版) and model generations (第二代) distinct.
# A label in an unrelated clause, e.g. 国际版另有说明, cannot change a local claim.
_MARKET_OR_GENERATION = re.compile(
    r"(?:(?:第\s*)?[零〇一二三四五六七八九十百\d]{1,4}\s*代(?!表|理|码|替|人)"
    r"|(?:海外|国际|全球|国内|大陆|中国大陆|中国|国行|港澳|香港|台湾|日本|北美|欧洲|美|日|港|台|欧)版(?!本号))"
)
_LABEL_SEP = " \t的·｜|：:—-（(【[）)】]"
_ONLY = re.compile(r"(?:仅限于?|仅适用于|只限于?|限于|仅|只适用于|仅对|仅在)\s*$")


def narrower_subject(plan: Plan, text: str, context: str = "") -> bool:
    """Check the named family, a subordinate heading and an explicit restriction."""
    if plan.intent not in ("fact", "lookup"):
        return False
    if not any("代" in field or "版" in field for field in (text, context)):
        return False
    if asks_all_variants(plan.query) or re.search(r"(?:各|每一?|不同)代", plan.query):
        return False
    terms = (*plan.must, *(g[0] for g in plan.groups if g))
    subjects = tuple(w.casefold() for w in terms if len(w) >= 2 and w in plan.query)
    if not subjects:
        return False
    for field in (text, *reversed(context.splitlines())):
        for label in _MARKET_OR_GENERATION.finditer(field):
            if label[0] in plan.query:
                continue
            prefix = field[: label.start()].rstrip(_LABEL_SEP).casefold()
            suffix = field[label.end() :].lstrip(_LABEL_SEP).casefold()
            if prefix.endswith(subjects) or suffix.startswith(subjects) or _ONLY.search(prefix):
                return True
            if not prefix.strip("# ") and (not suffix or _CAPABILITY.match(suffix)):
                return True
    return False
