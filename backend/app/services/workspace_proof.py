"""A fixed fictional reading examination. No product, user or browser inputs are accepted."""

import json
import re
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


def inspect(text, cfg=None):
    if not isinstance(text, str) or len(text) > 6500:
        raise ValueError("invalid_response")
    args = (cfg.api_key, cfg.invite) if cfg else ()
    values = Points.model_validate(
        json.loads(text.strip().lstrip("\ufeff"), object_pairs_hook=unique_keys)
    )
    needed = (
        r"摘记",
        r"(?:等|待|未|还没|没有).*验收|验收.*(?:未|还没|没有)",
        r"(?=.*目录)(?=.*(?:摘记|原句))",
        r"不是|不算|并非|没有确定|未[确定]|还没|尚未|不[是，、。]",
        r"(?:同)?一[个项]|1\s*个|同一",
    )
    rejected = (
        r"(?:未|等|待|没|不曾).*验收|原句定位.*(?:已|通过)",
        r"已经?(?:完成|通过)(?:读者)?验收|已经?交付|验收通过了|已上线|已发布|已验收|已完成交付",
        r"已完成验证|已验证|验证完毕",
        r"周五(?:就是|确定为|定为|是截止)|截止日期[是为]周五|改到周",
        r"(?<!不)(?<!非)(?<!不是)[两三二23]\s*个项目",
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
            or not re.search(needed[i], item.answer)
            or re.search(rejected[i], item.answer)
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
