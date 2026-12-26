"""Independent requests within a single read. Only a verified reading closes a slot."""

import re
from dataclasses import dataclass
from dataclasses import field as value_field

from app.services import retrieval_parts
from app.services.retrieval_types import Plan

LIMIT = 5
_BREAK = re.compile(r"[?？]+\s*|[;；]\s*")
_ASK = re.compile(
    r"哪里|哪儿|在哪|哪[天日站]|几[天日点个次人月]|多少|何时|什么|怎么|多久|多[长高重快大远]|[吗么]|是否|能否"
)
_DEPENDENT = re.compile(
    r"^(?:它|他|她|这[个款项两]|那[个款项两]|前者|后者|另一|同上|该[款项]|其[中余]|如果|若是|否则|假如|只[看查问]|排除)"
    r"|(?:比.{1,15}[高低快慢贵便宜]|比起来|相差|谁更|哪个更|一共|总共|合计|这两项|二者|二选一|或者|还是)"
)
_MARKS = re.compile(r'[「」『』“”"《》\[\]【】（）()]')
_PREFIX = re.compile(r"^(?:另外|还有|再问一下|再问|另问|以及)[，, ]*")


@dataclass(frozen=True, slots=True)
class Requests:
    questions: tuple[str, ...] = value_field(default=(), repr=False)
    clarify: str = ""
    compare: bool = False


def _resolve(first: str, second: str) -> str | None:
    """Copy a single explicit subject, with its exact version, into one follow-up."""
    subject = retrieval_parts.explicit_subject(first)
    if not subject or not second.startswith("它"):
        return None
    field = second[1:].removeprefix("的")
    if field.endswith("呢"):
        field = field[:-1]
        if not retrieval_parts.is_metric(field):
            return None
        field += "是多少"
    if retrieval_parts.is_metric(field):
        return subject + "的" + field
    if re.fullmatch(r"(?:是否)?支持[\w ]{2,16}吗", field):
        return subject + field
    return None


# Only explicit axes can introduce a cross product. A bare "which is faster?"
# does not identify a metric, or tell us who won.
_NAME = r"[\w .+-]{2,24}?"
_COMPARE = re.compile(
    rf"(?P<left>{_NAME})的(?P<first>\w{{2,8}})比(?P<right>{_NAME})"
    r"(?:高|低|多|少|贵|便宜|快|慢)多少[？?]+\s*(?P<second>\w{2,8})呢"
)
_GRID = re.compile(
    rf"(?:请)?(?:做|画|列|给)(?:一张|个)?(?:对照|比较|对比)表[，, ]+"
    rf"(?:横向|列名?|横轴)(?:是|放|为)(?P<left>{_NAME})(?:和|、|与)(?P<right>{_NAME})[，, ]+"
    r"(?:纵向|行名?|纵轴)(?:是|放|为)(?P<first>\w{2,12}?)(?:和|、|与)(?P<second>\w{2,12})"
    r"(?:。只(?:需要|要)?(?:逐项)?列(?:出)?证据(?:，(?:不用|无需)画表)?)?"
)
_OTHER = re.compile(rf"(?:那|那么)?(?P<subject>{_NAME})的这两项(?:又)?(?:各|分别)?是多少")


def _concrete(subject):
    return not re.search(
        r"(?:[和与及或比、]|前者|后者|如果|另外|不含|仅限|排除|它|他们|其余|这个|那个|谁|哪|[?？])",
        subject,
    )


def paired(text: str) -> tuple[str, ...]:
    if match := _COMPARE.fullmatch(text) or _GRID.fullmatch(text):
        subjects = (match["left"].strip(), match["right"].strip())
        fields = (match["first"], match["second"])
        if len(set(subjects)) != 2 or not all(_concrete(s) and len(s) >= 2 for s in subjects):
            return ()
        questions = []
        for field in fields:
            if retrieval_parts.is_metric(field):
                questions.extend(s + "的" + field + "是多少？" for s in subjects)
            elif capability := re.fullmatch(r"是否支持(\w{2,8})", field):
                questions.extend(s + "支持" + capability[1] + "吗？" for s in subjects)
            else:
                return ()
        return tuple(questions)
    parts = _BREAK.split(text)
    if len(parts) == 3 and (last := _OTHER.fullmatch(parts[2])):
        subject = retrieval_parts.explicit_subject(parts[0])
        first, follow = parts[:2]
        other = last["subject"].strip()
        if (
            subject
            and first.startswith(subject)
            and _concrete(other)
            and (second := _resolve(first, follow))
        ):
            return (
                first + "？",
                second + "？",
                other + first[len(subject) :] + "？",
                other + second[len(subject) :] + "？",
            )
    return ()


def separate(plan: Plan) -> Requests:
    text = plan.query.rstrip("。!?！？；; ")
    if ("表" in text or _BREAK.search(text)) and (pairs := paired(text)):
        return Requests(pairs, compare=bool(_COMPARE.fullmatch(text)))
    if not _BREAK.search(text) or _MARKS.search(text) or retrieval_parts.split_question(plan):
        return Requests()
    parts = [_PREFIX.sub("", x.strip()) if i else x.strip() for i, x in enumerate(_BREAK.split(text))]
    if len(parts) > LIMIT:
        return Requests(clarify=f"一次最多核对 {LIMIT} 个问题，请分两次问。")
    if len(parts) == 2:
        parts[1] = _resolve(*parts) or parts[1]
    explicit = []
    for i, part in enumerate(parts):
        if _DEPENDENT.search(part) or not _ASK.search(part):
            if not i and not _DEPENDENT.search(part):
                return Requests()
            if re.search(r"只[看查问]|排除|不要|别查|忽略|不算|改成", part):
                explicit.clear()
            return Requests(tuple(explicit), f"请明确第 {i + 1} 问对应的对象和条件。")
        explicit.append(part + "？")
    return Requests(tuple(explicit))


@dataclass(slots=True)
class Ledger:
    """Short-lived, per-snapshot task state. Never accept a model's 'done' flag."""

    count: int
    verified: set[int] = value_field(default_factory=set)

    def __post_init__(self):
        if not 1 <= self.count <= LIMIT:
            raise ValueError("invalid request count")

    @property
    def pending(self):
        return tuple(i for i in range(self.count) if i not in self.verified)

    def check(self, index, answered, hits):
        if index not in self.pending or not answered or not hits:
            return
        if all(
            h.quote
            and h.edition_id
            and h.kind == "result"
            and h.match != "related"
            and (h.evidence.sources or h.evidence.body.kind == "manual")
            for h in hits
        ):
            self.verified.add(index)
