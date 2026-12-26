"""Local, bounded evidence retrieval for the workspace reading trial."""

import re
import unicodedata
from heapq import nlargest

from app.models.insights import Article
from app.services.research import INJECTION
from app.tools.documents import private_text
from workspace_trial.desk import (
    Paper,
    ReadingMark,
    annotation,
    articles,
    editorial,
    imported_paper,
    marks,
)

# Related vocabulary, independent of any specific paper, publisher or article id.
# Direct mentions outrank expansion. Project terms never qualify a candidate by themselves.
_NAMES = (
    "谷歌 google",
    "微软 microsoft",
    "千问 通义千问 qwen",
    "开放人工智能 openai",
    "github",
    "anthropic",
    "deepseek 深度求索",
    "copilot",
    "chatgpt",
    "notebooklm",
    "colpali",
)
_TASKS = (
    "知识库 rag 检索增强生成",
    "语境检索 contextualretrieval",
    "rag 检索增强生成 关键词索引 语义索引",
    "语义 向量 embedding embeddings",
    "召回 漏检 漏查 漏掉 漏找 找不全 找不到 recall",
    "重排 重排序 rerank reranking",
    "片段 切块 切分 分块 分段 chunk chunking",
    "检索 搜索 找回 找出 retrieval search",
    "图片 图像 截图 看图 视觉 多模态 image vision multimodal",
    "图表 表格 表头 扫描件 票据 读表 chart table",
    "流程图 图形 图文 页面检索 整页",
    "定位 坐标 边界框 框选 指回 grounding",
    "长文 长输入 长文本 资料太长",
    "上下文 长对话 长会话 跨会话 多次会话 context",
    "聊久 聊太久 对话太长 上下文满 上下文爆 跨会话 长任务 长输入",
    "中间内容 中间部分 长文中间 lostinthemiddle",
    "接手 接着做 交接 断点 中断 续接 续做 恢复 长任务 handoff",
    "编程智能体 编程助手 开发助手 代码助手 codingagent",
    "接到任务 任务分配 接单 指派 评审 合并请求",
    "智能体 代理 agent agents",
    "进度 进展 跟进 巡查 日志",
    "来源 引用 出处 原文",
    "笔记 摘记",
    "学习 学会 理解能力 掌握",
    "用户需求 需求 痛点 用户研究 消费者 用户想",
    "点击 点击率 点击量 ctr clicks",
    "增长 上升 提升 上涨 回落 增加 growth",
    "产品体验 好用 体验 可用性",
    "对照实验 ab测试 实验 验证试验",
)
_GROUPS = tuple(tuple(x.split()) for x in _NAMES + _TASKS)
_WORD = re.compile(r"[a-z][a-z0-9]*(?:[.\-@][a-z0-9]+)*|\d+(?:\.\d+)+|[一-鿿]+")
_FILLER = re.compile(
    r"有没有|怎么样|为什么|是什么|哪些|如何|怎么|怎样|哪里|多少|什么|是不是|能不能|能否|能做|"
    r"一下|帮我|请问|看看|找找|想知道|知道|关于|是否|可以|判断|代表|真的|就是|最近|相关|"
    r"今天|支持|准确|接到|参考|会不会|满了|告诉|应该|有用|需要|真正|最好|介绍|值得|不同|"
    r"研究|资料|产品|用户|开发|模型|数据|证据|方法|场景|技术|问题|能力|效果|使用|任务|"
    r"[了的得吗呢嘛吧我你它是有在从把为让中能会用做去找和与及要给对等来以看后还就更]"
)
_STOP = frozenset("ai llm how what do does is the a an for to can i in of and with about".split())
_UNVERIFIED = ("【热传待核】", "【热议待核】", "【存疑】", "【更正】")


def _compact(value):
    # The compound retrieval term must not satisfy a question about conversation history.
    text = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())
    return text.replace("上下文检索", "语境检索")


def _query(question):
    raw = unicodedata.normalize("NFKC", question).casefold()
    raw = re.sub("用户.{0,7}需要", "用户需求", raw)
    compact = _compact(raw)
    concepts, names = [], []
    for index, group in enumerate(_GROUPS):
        direct = tuple(
            word
            for word in group
            if word in compact
            and (
                not word.isascii()
                or word == compact
                or re.search(r"(?<![a-z])" + word + r"(?![a-z])", raw)
            )
        )
        if direct:
            (names if index < len(_NAMES) else concepts).append((direct, group))
    # Preserve versioned identifiers, e.g. Qwen2.5-VL, even when the family also matches.
    terms, versions = set(), set()
    for token in _WORD.findall(raw):
        if token.isascii() and any(c.isdigit() for c in token):
            versions.add(_compact(token))
        if token in _STOP:
            continue
        for piece in _FILLER.split(token):
            if len(piece) > 1:
                terms.add(_compact(piece))
    terms.difference_update(word for direct, _ in names + concepts for word in direct)
    return names, concepts, terms, versions


def _weight(fields, terms):
    for weight, text in fields:
        if any(t in text for t in terms):
            return weight
    return 0


def _rank(fields, query, focus):
    names, concepts, terms, versions = query
    if versions and not all(
        any(re.search(re.escape(v) + r"(?!\d)", text) for w, text in fields if w >= 4) for v in versions
    ):
        return 0
    named = sum(_weight(fields, group) for _, group in names)
    if names and not named:
        return 0
    specific = sum(_weight(fields, (term,)) for term in terms)
    semantic = sum(
        max(_weight(fields, direct), 0.75 * _weight(fields, expanded)) for direct, expanded in concepts
    )
    if specific + semantic + named < 3:
        return 0
    if named and not semantic and not specific and terms and not versions:
        # A vendor name by itself cannot substantiate an unrelated claim about it.
        return 0
    score = specific + semantic + named
    return score + min(1.5, _weight(fields, focus) / 6)


def _candidates(db, person, query, focus):
    for p in editorial().values():
        fields = (
            (10, _compact(p.title)),
            (8, _compact(" ".join([p.source, *p.tags]))),
            (6, _compact(p.scan + " " + p.lead)),
            (4, _compact(p.evidence)),
            (2, _compact(p.limit)),
        )
        if score := _rank(fields, query, focus):
            yield score, p
    # Only active origins explicitly pasted by this owner. Stream short fields, never the
    # original reports. Do not page before ranking: the last eligible hit may be the best.
    stmt = (
        articles(person)
        .where(
            Article.stated_date.is_(True),
            Article.url != "",
            *(~Article.title.startswith(label) for label in _UNVERIFIED),
        )
        .execution_options(yield_per=128)
    )
    for row in db.scalars(stmt):
        fields = (
            (10, _compact(row.title)),
            (8, _compact(row.topic)),
            (6, _compact(row.excerpt)),
            (4, _compact(" ".join(row.facts.values()))),
        )
        if score := _rank(fields, query, focus):
            yield score, imported_paper(row)


def lookup(db, person: str, question: str, focus: list[str], limit: int = 3) -> list[Paper]:
    """Find reading candidates. Imported items remain leads, never citable statements."""
    if limit < 1 or not question.strip() or private_text(question) or INJECTION.search(question):
        return []
    query = _query(question)
    if not any(query):
        return []
    hints = tuple(w for w in map(_compact, focus[:12]) if len(w) > 1)
    best = nlargest(
        min(limit, 5), _candidates(db, person, query, hints), key=lambda x: (x[0], x[1].date, x[1].id)
    )
    if not best:
        return []
    selected = [p for score, p in best if score >= best[0][0] * 0.5]
    note_rows = db.scalars(marks(person).where(ReadingMark.subject.in_([p.id for p in selected])))
    notes = {r.subject: r for r in note_rows}
    return [
        p.model_copy(deep=True, update={"mark": annotation(notes.get(p.id)), "original": ""})
        for p in selected
    ]
