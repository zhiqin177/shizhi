"""A fixed fictional reading examination. No product, user or browser inputs are accepted."""

import json
import re
import unicodedata
from pathlib import Path

from pydantic import Field
from sqlalchemy import select

from app.core.config import ALLOWED_MODEL, secret_in
from app.models.workspace import ExampleRun
from app.schemas.contracts import Material, Model, State, Usage
from app.schemas.workspace import SamplePoint
from app.services.agent import unique_keys
from app.services.research import INJECTION, digest
from app.tools.documents import private_text

PROMPT = Path(__file__).with_name("prompts").joinpath("workspace.v1.txt").read_text(encoding="utf8")
ARTICLE = (
    "棠页阅读的选段摘记已经通过读者验收。",
    "原句定位刚通过内部自检，仍在等待读者验收。",
    "下一步要验证插入目录后，旧摘记能否回到原句。",
    "团队没有确定截止日期，周五只是一次讨论的时间。",
    "三个执行会话都属于同一个项目，重复的镜像记录不另算。",
)
QUESTIONS = (
    "哪项能力已经验收？",
    "原句定位现在进展到哪？",
    "接下来验证什么？",
    "周五是截止日期吗？",
    "这些会话对应几个项目？",
)
SHAPE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["points"],
    "properties": {
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["key", "ref", "answer", "quote"],
                "properties": {k: {"type": "string"} for k in ("key", "ref", "answer", "quote")},
            },
        }
    },
}


class Point(Model):
    key: str = Field(pattern=r"^Q[1-5]$")
    ref: str = Field(pattern=r"^P[1-5]$")
    answer: str = Field(min_length=2, max_length=65, pattern=r"^[^\x00-\x1f]+$")
    quote: str = Field(min_length=4, max_length=100, pattern=r"^[^\x00-\x1f]+$")


class Points(Model):
    points: list[Point] = Field(min_length=5, max_length=5)


def materials():
    return [
        Material(ref=prefix + str(i), category="public", text=text)
        for prefix, items in (("P", ARTICLE), ("Q", QUESTIONS))
        for i, text in enumerate(items, 1)
    ]


def edition():
    return digest("workspace-examples-1", PROMPT, SHAPE, [m.model_dump() for m in materials()])


# Only these five fictional facts are in scope. Match the whole assertion,
# since quoting the right sentence says nothing about a second, invented claim.
_NOTES = r"(?:棠页阅读的?)?选段摘记(?:功能|能力)?"
_ACCEPTED = r"(?:已(?:经)?)?(?:通过了?|完成了?|获)?(?:读者)?验收(?:通过)?"
_CHECKED = (
    r"(?:(?:刚刚?|已(?:经)?|仅|只)?(?:通过了?|过了?|完成了?)(?:内部)?自检"
    r"|(?:内部)?自检(?:刚|已)?通过)"
)
_PENDING = (
    r"(?:(?:仍|还|正在|目前|尚)?(?:在)?(?:等(?:待)?|待|等待着)(?:读者的?)?验收"
    r"|(?:尚未|仍未|未|还没(?:有)?|没有)(?:通过|完成)?(?:读者)?验收"
    r"|(?:读者)?验收(?:尚未|仍未|未|还没(?:有)?)(?:完成|通过|进行))"
)
_DEADLINE = r"截止(?:日期|日|时间)?|期限"
_UNSET = r"(?:(?:仍|尚)?未(?:确定|定|明确)|(?:还没(?:有)?|没有)(?:确定|定下|明确)|待定)"
_UNDECIDED = rf"(?:团队)?(?:(?:{_DEADLINE})(?:目前)?{_UNSET}|{_UNSET}(?:{_DEADLINE}))"
_DISCUSSION = r"周五(?:仅|只)?是(?:一次)?讨论(?:的?时间|会)?"
_NO = rf"(?:(?:周五)?(?:并)?(?:不是|非|不算)(?:{_DEADLINE})?|不)"
_TEST_QUESTION = (
    r"(?:(?:还|仍然?)?(?:能否|能不能|可否)|是否(?:还|仍然?)?(?:能|可以)"
    r"|(?:还|仍然?)?(?:能|可以)(?=[^?]+[吗?]$))"
)
_CLAIMS = (
    re.compile(rf"(?:是?{_NOTES}(?:,?{_ACCEPTED})?|{_ACCEPTED}的(?:能力|功能)?是{_NOTES})"),
    re.compile(rf"(?:原句定位)?(?:目前|现在)?(?:{_CHECKED},?(?:但|不过)?)?{_PENDING}"),
    re.compile(
        r"(?:下一步|接下来)?(?:要|需|需要|将)?(?:(?:验证|检查|确认)(?:的是)?)?在?"
        r"(?:插入|添加|加入|新增)(?:了)?目录(?:之|以)?后,?"
        rf"(?:旧|原有的?|之前的)?摘记{_TEST_QUESTION}"
        r"(?:准确)?(?:回到|定位到|跳回|返回)(?:原来的)?原句吗?\??"
    ),
    re.compile(
        rf"(?:{_NO},)?(?:{_UNDECIDED}(?:,{_DISCUSSION})?|{_DISCUSSION}(?:,{_UNDECIDED})?)|{_NO}"
    ),
    re.compile(
        r"(?:(?:这(?:些)?|共)?(?:三个|3个)?(?:执行)?会话)?(?:都|一共|总共|合计|共)?"
        r"(?:只|仅)?(?:对应|属于|算作|算|涉及|有|是|计为)?(?:同一|(?:一|1)个|同一个)项目"
        r"(?:,(?:重复的?)?镜像记录不(?:另|重复|单独|另行)(?:算|计算|计入))?"
    ),
)


def _supported(index, answer):
    # Normalize only for comparison. The evidence and returned wording stay exact.
    value = re.sub(r"\s+", "", unicodedata.normalize("NFKC", answer))
    value = re.sub(r"[。.;]", ",", value).rstrip(",")
    return _CLAIMS[index].fullmatch(value) is not None


def inspect(text, cfg=None):
    if not isinstance(text, str) or len(text) > 6500:
        raise ValueError("invalid_response")
    args = (cfg.api_key, cfg.invite) if cfg else ()
    values = Points.model_validate(
        json.loads(text.strip().lstrip("\ufeff"), object_pairs_hook=unique_keys)
    )
    points = []
    for i, item in enumerate(values.points):
        if (
            item.key != "Q" + str(i + 1)
            or item.ref != "P" + str(i + 1)
            or item.quote != ARTICLE[i]
            or secret_in(item.answer, *args)
            or private_text(item.answer)
            or INJECTION.search(item.answer)
            or re.search(r"https?://|[<>]|[0-9]{2,}", item.answer, re.I)
            or not _supported(i, item.answer)
        ):
            raise ValueError("bad claim or evidence")
        points.append(
            SamplePoint(question=QUESTIONS[i], answer=item.answer, ref=item.ref, quote=item.quote)
        )
    return points


def public_samples(db, owner):
    run = db.scalar(
        select(ExampleRun)
        .where(
            ExampleRun.owner_id == owner,
            ExampleRun.state == State.DONE,
            ExampleRun.version == edition(),
        )
        .order_by(ExampleRun.ended_at.desc())
    )
    if not run:
        return "", []
    try:
        stats = Usage.model_validate(run.usage)
        if not (
            stats.attempted
            and stats.structure == "valid"
            and stats.retries == 0
            and run.ended_at
            and ALLOWED_MODEL.fullmatch(run.model)
            and not secret_in(run.model)
        ):
            return "", []
        return run.model, inspect(json.dumps({"points": run.result}, ensure_ascii=False))
    except (ValueError, TypeError, KeyError):
        return "", []
