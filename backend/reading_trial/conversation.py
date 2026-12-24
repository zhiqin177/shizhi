"""Reading context and local actions. This module cannot invoke a provider."""

import re
from dataclasses import asdict
from typing import Literal

from pydantic import Field, field_validator
from sqlalchemy import select

from app.core.config import secret_in
from app.core.errors import AppError, conflict
from app.repositories.owned import owned, writing
from app.schemas.contracts import Model, State
from app.services.research import digest
from app.tools.documents import private_text

from .materials import PAGES, PAPERS, PUBLICATIONS, SOURCES
from .model import Answer, checked_article, projection, question, version
from .storage import Exchange, Profile, Run

OBJECT = r"(?:这(?:一)?(?:句话|句|段话|段|个想法|个观点|个例子|个思路|条|篇|个)|它)"
ANSWER = r"(?:(?:你|刚才|刚刚|上面|上一条|这个|这条|这段)的?){0,2}(?:回答|答案|解释|回复)"
WRITE = re.compile(
    rf"^(?:麻烦|请|我想|我要)?(?:帮我|替我|给我)?(?:把|将)?(?:(?P<answer>{ANSWER})|{OBJECT})?"
    r"(?:记录一下|记录下来|记录下|记下来|记住|记一下|记下|记录|存一下|存下来|保存一下|保存|收藏|摘录|加入摘记|写下|做个笔记|记个笔记)[\s，,：:。]*"
)
GENERIC = re.compile(
    rf"^(?:{OBJECT}|(?:这|刚才|当前|上面|本)(?:一)?(?:句|句话|段话|段|条|篇文章|篇|个|些|个数字|里的内容)|原文|全文|一下)?"
    r"(?:(?:到|为|进)(?:我的)?(?:摘记|笔记)(?:里|中)?)?吧?[，。！! ]*$"
)
LAST_ANSWER = re.compile(rf"^{ANSWER}(?:吧|到摘记)?[。！! ]*$")
COMPARE = re.compile(r"上一篇|上一条|上篇|前一篇|刚才那篇|刚刚那篇")
LIMIT = re.compile(
    r"局限|边界|不能|不支持|没测|哪些情况|限制|风险|不足|缺点|问题在哪里|没覆盖|误差|不准|有哪些坑"
)
SUMMARY = re.compile(r"概括|总结|一句话|讲[了的]什么|大意|主旨|核心|主要|讲的啥|重点|说了什么|解决什么")
NUM = re.compile(r"多少|数据|数字|测试|提升|提高|结果|样本|命中|测了|准确|复核")
PLAIN = re.compile(
    r"这[里句段]|[什啥]么意思|解释|看不懂|通俗|简单点|没看懂|举个例|比如|例子|举例|具体呢|再说说"
)
QUESTION = re.compile(
    r"[?？]|吗[。！]?$|要不要|可不可以|是不是|如何|怎么|为什么|什么是|什么意思|我想知道|我想问"
)


class Confirmed(Model):
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def only_yes(cls, value):
        if value is not True:
            raise ValueError("explicit confirmation required")
        return True


class Decision(Confirmed):
    key: str = Field(min_length=1, max_length=48)
    action: Literal["active", "ignored", "pending"]
    version: int = Field(ge=1, strict=True)


class Undo(Confirmed):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")


class Talk(Model):
    request: str = Field(pattern=r"^[a-zA-Z0-9_-]{10,64}$")
    page: str = Field(min_length=1, max_length=24)
    article: str = Field(default="", max_length=24)
    version: str = Field(default="", max_length=64)
    paragraph: int = Field(default=0, ge=0, le=32, strict=True)
    quote: str = Field(default="", max_length=450)
    previous: str = Field(default="", max_length=24)
    text: str = Field(default="", max_length=700)
    example: int | None = Field(default=None, ge=0, le=12, strict=True)
    intent: Literal["auto", "note", "clip", "answer"] = "auto"
    reply_to: str = Field(default="", pattern=r"^(?:[a-f0-9]{32})?$")
    focus: str = Field(default="", pattern=r"^[a-z0-9-]{0,48}$")


class Reply(Model):
    id: str
    page: str
    article: str
    paragraph: int
    quote: str
    text: str
    answer: str
    kind: Literal["local", "model", "note", "clarify"]
    model: str = ""
    saved: bool
    note: str = ""
    time: int
    choice: int | None = None
    matched: str = ""
    from_answer: bool = False
    suggestion: int | None = None


class TrialState(Model):
    scope: str
    revision: int
    sources: list[dict]
    articles: list[dict]
    turns: list[Reply]
    notes: list[Reply]
    available: dict[str, list[int]]
    unfinished: list[dict]
    interrupted: list[str]
    live: bool


def present(row):
    return Reply(id=row.id, page=row.page, time=row.created_at, saved=row.saved, **row.data)


def visible(profile, article):
    return not article.extra or profile.sources.get(article.extra) == "active"


def state(db, owner, live):
    profile = db.get(Profile, owner)
    sources = [dict(row, state=profile.sources.get(row["key"], "pending")) for row in SOURCES.values()]
    topics = {s["topic"] for s in sources if s["kind"] == "project" and s["state"] == "active"}
    papers = sorted(
        [p for p in PUBLICATIONS if visible(profile, p)],
        key=lambda p: (p.topic not in topics, not bool(p.extra)),
    )
    keys = {p.key for p in papers}
    articles = [{**asdict(p), "version": p.version, "questions": p.questions} for p in papers]
    history = (
        select(Exchange)
        .where(Exchange.owner_id == owner, Exchange.page.in_(keys | PAGES))
        .order_by(Exchange.created_at.desc(), Exchange.id.desc())
    )

    def allowed(row):
        return not row.data["article"] or row.data["article"] in keys

    turns = [present(row) for row in db.scalars(history.limit(150)) if allowed(row)]
    notes = [
        present(row) for row in db.scalars(history.where(Exchange.saved.is_(True))) if allowed(row)
    ]
    available = {k: set() for k in keys}
    unfinished = []
    interrupted = []
    for run in db.scalars(
        select(Run)
        .where(
            Run.article.in_(keys),
            (Run.owner_id == owner) | (Run.showcase.is_(True)),
            Run.state.in_([State.DONE, State.QUEUED, State.RUNNING, State.FALLBACK]),
        )
        .order_by(Run.created_at.desc())
    ):
        if run.version != version(run.article, run.choice):
            continue
        if run.state == State.DONE:
            available[run.article].add(run.choice)
        if run.owner_id == owner and run.state in (State.QUEUED, State.RUNNING):
            unfinished.append({"article": run.article, "id": run.id, "choice": run.choice})
        if run.owner_id == owner and run.state == State.FALLBACK and run.code == "interrupted":
            interrupted.append(run.id)
    return TrialState(
        scope=digest("reading-25", owner)[:20],
        revision=profile.revision,
        sources=sources,
        articles=articles,
        turns=turns[::-1],
        notes=notes,
        available={k: sorted(v) for k, v in available.items()},
        unfinished=unfinished,
        interrupted=interrupted,
        live=live,
    )


def decide(factory, owner, d, live):
    if d.key not in SOURCES or SOURCES[d.key]["kind"] == "unavailable":
        raise AppError("unavailable", "没有可授权的试读资料。", 422)
    with writing(factory) as db:
        user = db.get(Profile, owner)
        if user.revision != d.version:
            raise conflict()
        user.sources = {**user.sources, d.key: d.action}
        user.revision += 1
        db.flush()
        return state(db, owner, live)


def undo(factory, owner, d, live):
    with writing(factory) as db:
        row = owned(db, Exchange, owner, d.id)
        if not row.saved:
            raise conflict()
        row.saved = False
        row.data = {**row.data, "note": "", "answer": "已撤销这条摘记。"}
        db.flush()
        return state(db, owner, live)


def focused(db, owner, q):
    if not q.focus:
        return None
    src = SOURCES.get(q.focus)
    if q.page == "sources" and src:
        return src
    if q.page == "notes":
        if (
            src
            and src["kind"] == "research"
            and db.get(Profile, owner).sources.get(q.focus) == "active"
        ):
            return src
        item = owned(db, Exchange, owner, q.focus)
        if item.saved:
            if item.data.get("article"):
                checked_article(db, owner, item.data["article"])
            return item.data
    raise AppError("unavailable", "当前条目已经变化，请重新选择。", 409)


def resolve(db, owner, q):
    if bool(q.reply_to) != (q.intent == "answer"):
        raise AppError("unavailable", "请选择当前对话中的一条回答。", 422)
    if q.focus:
        focused(db, owner, q)
    if q.page not in PAGES:
        checked_article(db, owner, q.page)
    if not q.article:
        if q.quote or q.paragraph or q.version or q.example is not None:
            raise AppError("no_context", "请从当前页面选一段内容。", 422)
        return None
    if q.page not in ("home", q.article):
        raise AppError("different_page", "引用和当前页面不一致。", 422)
    paper = checked_article(db, owner, q.article)
    if q.version != paper.version:
        raise conflict()
    if q.paragraph > len(paper.paragraphs) or (
        q.quote and (not q.paragraph or q.quote not in paper.paragraphs[q.paragraph - 1])
    ):
        raise AppError("invalid_quote", "选文与当前段落不符，请重新选择。", 422)
    return paper


def positive_record(text):
    match = WRITE.match(text)
    if not match or re.search("不要|不用|别记|取消|不想记录|先不", text[:10]):
        return None
    rest = text[match.end() :].strip()
    if QUESTION.search(text) and not re.match(r"^.*?(?:记下|记录|保存|记一下)[：:]", text):
        return None
    return "" if GENERIC.fullmatch(rest) else rest


def earlier(db, owner, q):
    """Resolve pronouns only against a response on this page and this article."""
    history = db.scalars(
        select(Exchange)
        .where(Exchange.owner_id == owner, Exchange.page == q.page)
        .order_by(Exchange.created_at.desc(), Exchange.id.desc())
        .limit(30)
    )
    return next(
        (
            row.data
            for row in history
            if row.data["article"] == q.article
            and row.data["kind"] in {"model", "local"}
            and row.data["paragraph"]
        ),
        None,
    )


def match_sample(paper, q, msg):
    """Look up a prepared answer locally. Never pass the incoming text to an LLM."""

    def clean(s):
        return re.sub(r"^(?:我想知道|我想问一下|我想问)", "", re.sub(r"[\s？?。！!,，、“”‘’]", "", s))

    exact = next((i for i, s in enumerate(paper.questions) if clean(msg) == clean(s)), None)
    if exact is not None:
        return exact
    if COMPARE.search(msg) or len(msg) > 38:
        return None
    if re.fullmatch(
        r"那?(?:这篇|它|这个|这|这次|这项测试|测试|这个方法)?还?有?(?:什么|哪些|啥)?(?:限制|局限性?|风险|不足|没测|没覆盖)(?:呢|吗)?",
        clean(msg),
    ):
        return 2
    if re.fullmatch(
        r"(?:帮我|请|给我)?(?:用)?(?:一句话)?(?:总结|概括|讲清楚|说说)(?:一下)?(?:本文|这篇|这篇文章)?",
        clean(msg),
    ):
        return 0
    if paper.key == "memory" and "周五也可以" in msg and re.search(r"确定|算|改期|确认|改到|更改", msg):
        return 1
    if q.paragraph and re.fullmatch(
        r"(?:请|帮我)?(?:解释一下|解释|讲讲|说说|简单讲讲|用大白话讲讲)?(?:这一?段话?|这里|这一?句话?)(?:是?(?:什么|啥)意思|说的是什么|的意思|怎么理解|呢)?",
        clean(msg),
    ):
        return q.paragraph + 2
    return None


def overlap(q, raw):
    chars = re.sub(r"[\s，。！、？,!?：:的了吗呢]", "", q.casefold())
    return sum(1 for i in range(len(chars) - 1) if chars[i : i + 2] in raw.casefold())


def local_answer(db, owner, q, paper, utterance):
    profile = db.get(Profile, owner)
    active = [v for k, v in SOURCES.items() if profile.sources.get(k) == "active"]
    aimed = focused(db, owner, q)
    if q.page == "notes" and aimed and not re.search("最近|一共|多少条", utterance):
        if aimed["kind"] == "research":
            return aimed["nameplate"] + aimed["content"], 0
        if aimed["article"]:
            pos = f"第 {aimed['paragraph']} 段" if aimed["paragraph"] else ""
            source = f"来自《{PAPERS[aimed['article']].title}》{pos}。"
            if aimed["quote"] and re.search("哪|来源|原句|原文|引用|出处", utterance):
                return source + aimed["quote"], 0
            return "当时记下的是“" + aimed["note"] + "”。" + source, 0
        return "这是单独记录的想法，没有关联文章。" + aimed["note"], 0
    if q.page == "sources" and aimed and not re.search("合并|几个项目|一共|总共|确认了几", utterance):
        if aimed["kind"] == "unavailable":
            return f"只发现安装了{aimed['name']}，没有可读取的资料。确认安装不会授予聊天权限。", 0
        status = {"active": "已确认", "ignored": "已忽略"}.get(profile.sources.get(q.focus), "待你确认")
        if aimed["kind"] == "project":
            if re.search("阶段|进度|下一步|做到", utterance):
                return (
                    f"{aimed['name']}（{status}）处在{aimed['nameplate']}阶段。下一步是{aimed['content']}。",
                    0,
                )
        if not re.search("项目进度|项目下一步", utterance):
            return (
                f"{aimed['name']}（{status}）归入{aimed['label']}。{aimed['detail']}。{aimed['evidence']}。{aimed['effect']}。",
                0,
            )
    if (
        q.page == "sources"
        or (not paper and re.search("来源|项目|资料|识别|权限|同步", utterance))
        or re.search("我的项目|跟进的项目|项目下一步|项目进度", utterance)
    ):
        projects = [v for v in active if v["kind"] == "project"]
        if re.search("进度|项目|下一步", utterance):
            if projects:
                p = projects[0]
                if paper and re.search("有关|关联|联系|关系|帮助", utterance):
                    if paper.topic == p["topic"]:
                        return (
                            f"{p['name']}接下来要{p['content']}。这篇同样关注{p['topic']}。{paper.paragraphs[0]}",
                            1,
                        )
                    return (
                        f"这篇关注{paper.topic}。{p['name']}接下来要{p['content']}。文中没有直接提到这个任务。",
                        0,
                    )
                return f"{p['name']}目前处在{p['nameplate']}阶段。下一步是{p['content']}。", 0
            return "当前没有确认跟进的项目。来源里可以先核对自动归并的执行记录。", 0
        if "为什么" in utterance or "合并" in utterance:
            return (
                "同一工作区的记录还要指向同一产品才合并。开发环境和执行器记录的同一次活动只算一次。",
                0,
            )
        return f"这组虚构资料里，你已确认 {len(active)} 项。仅发现安装的应用不会读取内容。", 0
    if q.page == "notes":
        if re.search("研究|豆包|导入", utterance):
            results = [v for v in active if v["kind"] == "research"]
            if results:
                return "。".join(v["nameplate"] + v["content"] for v in results), 0
            return "还没有确认收录的研究。可以在「来源」核对示例问答。", 0
        notes = db.scalars(
            select(Exchange)
            .where(Exchange.owner_id == owner, Exchange.saved.is_(True))
            .order_by(Exchange.created_at.desc())
        ).all()
        notes = [
            r for r in notes if not r.data["article"] or visible(profile, PAPERS[r.data["article"]])
        ]
        if notes:
            return f"你有 {len(notes)} 条摘记。最近一条是“{notes[0].data['note']}”。", 0
        return "还没有摘记。在文章里选一句话，说“记下这句”就可以了。", 0
    if not paper:
        if q.page == "home":
            names = [a.title for a in PUBLICATIONS if visible(profile, a)]
            return "本期有" + str(len(names)) + "篇。" + "、".join(
                names
            ) + "。点开一篇或挑一段，我可以接着找。", 0
        return "已关闭文章引用。点选段落后再问，或直接说“记下”并写出自己的想法。", 0
    paras = paper.paragraphs
    if COMPARE.search(utterance):
        if q.previous and q.previous != q.article:
            other = checked_article(db, owner, q.previous)
            return (
                f"上一篇关注{other.topic}。{other.paragraphs[0]}\n这篇关注{paper.topic}。{paras[0]}",
                1,
            )
        return "还没有明确的上一篇。先回到选读打开另一篇，再对照两篇看。", 0
    if LIMIT.search(utterance):
        return paras[-1], len(paras)
    if NUM.search(utterance):
        p = next((i for i, s in enumerate(paras, 1) if re.search(r"\d", s)), 0)
        if p:
            return paras[p - 1], p
        return "文章没有给出可核对的评测数字。" + paras[-1], len(paras)
    if SUMMARY.search(utterance):
        return paras[0], 1
    if "举例" in utterance or "例子" in utterance or "比如" in utterance:
        return paras[2], 3
    if re.fullmatch(
        r"(?:那|再)?(?:下一段|下面呢|往下呢|再来一段|看下一段|再看一段|还有呢|然后呢)[呢。？? ]*",
        utterance,
    ):
        last = earlier(db, owner, q)
        base = last["paragraph"] if last else q.paragraph or 1
        if base >= len(paras):
            return "已经到文章最后一段了。可以回到原文，或换一篇对照。", 0
        pos = base + 1
        return paras[pos - 1], pos
    scores = [overlap(utterance, p) for p in paras]
    if max(scores) > 0:
        i = scores.index(max(scores)) + 1
        if q.paragraph and scores[q.paragraph - 1] == max(scores):
            i = q.paragraph
        return paras[i - 1], i
    if PLAIN.search(utterance) or "为什么" in utterance:
        idx = q.paragraph or 1
        return paras[idx - 1], idx
    return "我在这篇文章里没有找到直接依据。可以选中原句再问，或试试下方的示例问题。", 0


def respond(db, owner, q, paper):
    if q.example is not None and (q.text or q.intent != "auto"):
        raise AppError("mixed", "自由输入和固定示例不能合并提交。", 422)
    msg = question(paper, q.example) if q.example is not None else q.text.strip()
    if (
        not msg
        or secret_in(msg)
        or private_text(msg)
        or any(ord(c) < 32 and c not in "\n\t" for c in msg)
    ):
        raise AppError("unsafe_text", "请写下问题或想法，勿包含凭据和敏感内容。", 422)
    data = dict(
        page=q.page,
        article=q.article,
        paragraph=q.paragraph,
        quote=q.quote,
        text=msg,
        answer="",
        kind="local",
        model="",
        note="",
        choice=None,
    )
    thought = positive_record(msg)
    if q.intent == "answer":
        target = owned(db, Exchange, owner, q.reply_to)
        prior = target.data
        if (
            not paper
            or target.page != q.page
            or prior["article"] != q.article
            or prior["kind"] != "model"
            or not prior["paragraph"]
        ):
            raise conflict()
        return answer_note(data, prior)
    if q.intent == "note":
        thought = msg
    elif q.intent == "clip":
        thought = ""
    if thought is not None:
        match = WRITE.match(msg) if q.intent == "auto" else None
        if match and (match.group("answer") or LAST_ANSWER.fullmatch(thought)):
            last = earlier(db, owner, q)
            if not last:
                return dict(data, answer="这一页还没有可摘录的回答。可以先问我一句。")
            return answer_note(data, last)
        if not thought:
            if not paper:
                return dict(data, answer="想记下什么？写下想法，或在文章里选中一句再记。")
            index = q.paragraph or 1
            thought = q.quote or paper.paragraphs[index - 1]
            data.update(paragraph=index, quote=thought)
        elif paper and q.paragraph and not q.quote:
            data["quote"] = paper.paragraphs[q.paragraph - 1]
        return dict(
            data,
            kind="note",
            note=thought,
            answer="已记到「摘记」" + ("，附上了原文位置。" if paper else "。"),
        )
    if re.search(r"不要记|不用记|别记|不记录|别保存|不要保存|暂时不记", msg):
        return dict(data, paragraph=0, quote="", answer="没有保存新摘记。")
    if re.search(r"我觉得|我想|想法是|可以试试|我认为|我在想", msg) and not QUESTION.search(msg):
        return dict(data, kind="clarify", answer="要把这条想法留下来吗？")
    if paper:
        choice = q.example
        if choice is None:
            choice = match_sample(paper, q, msg)
        if choice is not None:
            run = projection(db, owner, paper.key, choice)
            if run:
                info = Answer.model_validate(run.answer)
                return dict(
                    data,
                    kind="model",
                    model=run.model,
                    answer=info.answer,
                    paragraph=int(info.ref[1:]),
                    quote=info.quote,
                    choice=choice,
                    matched=question(paper, choice) if msg != question(paper, choice) else "",
                )
            if q.example is not None:
                raise AppError("no_result", "还没有该示例的有效结果。", 409)
            data["suggestion"] = choice
            if choice >= 3:
                target = paper.paragraphs[choice - 3]
                return dict(data, answer=target, paragraph=choice - 2, quote=target)
    answer, idx = local_answer(db, owner, q, paper, msg)
    return dict(
        data, answer=answer, paragraph=idx, quote=paper.paragraphs[idx - 1] if paper and idx else ""
    )


def answer_note(data, prior):
    return dict(
        data,
        kind="note",
        model=prior.get("model", ""),
        paragraph=prior["paragraph"],
        quote=prior["quote"],
        note=prior["answer"],
        from_answer=True,
        answer="已记下这条回答，并附上原文位置。",
    )


def talk(factory, owner, q):
    fp = digest(q.model_dump())
    with writing(factory) as db:
        paper = resolve(db, owner, q)
        existing = db.scalar(
            select(Exchange).where(Exchange.owner_id == owner, Exchange.request == q.request)
        )
        if existing:
            if existing.fingerprint != fp:
                raise conflict()
            return present(existing)
        data = respond(db, owner, q, paper)
        row = Exchange(
            owner_id=owner,
            request=q.request,
            fingerprint=fp,
            page=q.page,
            data={k: v for k, v in data.items() if k != "page"},
            saved=data["kind"] == "note",
        )
        db.add(row)
        db.flush()
        return present(row)
