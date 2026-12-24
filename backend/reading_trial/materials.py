"""Immutable, entirely fictional proof set. No OS discovery or library import here."""

from dataclasses import dataclass

from app.core.errors import AppError
from app.services.research import digest

PROMPT_VERSION = "companion-1"


@dataclass(frozen=True)
class Article:
    key: str
    title: str
    tag: str
    source: str
    date: str
    paragraphs: tuple[str, ...]
    topic: str
    question: str
    extra: str = ""

    @property
    def version(self):
        return digest(PROMPT_VERSION, self.key, self.title, self.question, self.paragraphs)

    @property
    def questions(self):
        return ("用一句话讲清楚", self.question, "还有哪些局限？")


PUBLICATIONS = (
    Article(
        "memory",
        "青帙让助手分清新旧决定",
        "智能体",
        "青帙研究组",
        "12 月 24 日",
        (
            "一个会议先定在周三，后来改到了周五。青帙把两条消息都保留下来，但当你问下次何时开会，它只会回答周五。",
            "检索时，助手先找到同一件事的历史说法，再判断新消息是在补充信息，还是在替换旧决定。只有明确改期，原日期才会失效。",
            "比如有人说“周五也可以”，助手会把它标成备选。等负责人说“确定改到周五”，它才会更新当前日期，周三的记录依然可以回查。",
            "研究组用同一批 60 段虚构对话测试。加入版本判断前，助手答对了 41 题，加入后答对了 52 题。两轮使用了同一款模型。",
            "测试只覆盖文字里的明确变更。两人给出冲突结论或缺少最终确认时，系统会要求核对，研究组尚未公布这类场景的准确率。",
        ),
        "记忆",
        "周五也可以，算改期了吗？",
    ),
    Article(
        "anchor",
        "页松开源段落定位工具",
        "开源",
        "页松版本日志",
        "12 月 24 日",
        (
            "页松发布了开源的阅读定位工具。报告重新排版后，读者可以从旧摘记跳回原句，即便它已经不在原来的页码上。",
            "保存摘记时，工具同时记录章节路径、被选中的句子和前后相邻的文字。再次打开文档时，它先按章节找，再对照原句和上下文。",
            "例如，在报告开头插入一页目录，后面的正文整体后移。只要原句和相邻文字还在，旧摘记就能指到新的位置。",
            "项目维护者用 40 份重新排版的文档测试，有 35 份能直接定位。其余 5 份包含多处相同的引文，工具列出候选，由读者点选。",
            "当前版本只支持带文字层的文档。扫描件、删除了原句的修订版，以及跨语言改写都没有经过验证。",
        ),
        "阅读",
        "两处出现同一句话怎么办？",
    ),
    Article(
        "news",
        "点墨把十篇转载合为一条",
        "技术",
        "点墨实验室",
        "12 月 23 日",
        (
            "点墨试验了一套资讯去重方法。即使十篇文章换了标题、改了措辞，只要都来自同一份公告，阅读列表就只留一个入口。",
            "它先比对发布者、版本和原始链接，再拆出每篇报道里的数字、条件与结论。只有措辞变化的文章会并入原事件。",
            "独立实验室对同一个版本给出相反结果时，读者会在原事件下看到新增的实测。测试条件与原始公告分别保留。",
            "团队在 80 组中文报道上测试，人工复核发现 6 组被错误合并，其中多数是不同地区分批开放的功能。",
            "这组测试还没有覆盖跨语言转载。原文链接缺失、版本不明时，系统会保留两条线索等待核对。",
        ),
        "去重",
        "独立实测也会被折叠吗？",
    ),
    Article(
        "thread",
        "苔页把追问留在原文旁",
        "交互",
        "苔页产品日志",
        "12 月 23 日",
        (
            "苔页把对话入口放在阅读页底部。用户点一句话就能问“这里指什么”，回答收起后，刚才的文字仍停在原位。",
            "输入第一行文字时，应用固定引用。读者临时往上翻，不会把写到一半的问题关联到另一段。",
            "读者主动点选新句子才能替换引用。没有选中文字时，助手优先参考屏幕中正在阅读的段落，输入框上方会标出范围。",
            "试用者只能检索当前文档和自己主动保存的摘记。未打开的文件与其他应用里的内容不会进入这次回答。",
            "团队只公开了手机端的交互流程，还没有公布大规模用户测试或节省阅读时间的数据。",
        ),
        "阅读",
        "打字时往上翻会换引用吗？",
    ),
    Article(
        "recheck",
        "白榆给摘要补上出处",
        "应用",
        "白榆更新说明",
        "12 月 24 日",
        (
            "白榆把长报告中的关键结论和出处绑在一起。读者点摘要中的数字，就能看到它在原始材料中的位置。",
            "来源文件修改后，系统先核对原文片段。如果数字或单位变了，摘要会挂起，等读者核对后才恢复显示。",
            "例如，一份报告把统计范围从试点城市改成全国，即使数字不变，旧摘要也会被标为需要复查。",
            "试验只覆盖可检索的中文文档，暂时没有图表数字的核对结果。",
        ),
        "阅读",
        "来源修改后会怎样？",
        "digest",
    ),
)
PAPERS = {a.key: a for a in PUBLICATIONS}
PAGES = {"home", "sources", "notes"}
TRIAL_EVENTS = (
    # An ADE mirror and the original runtime refer to the same event.
    dict(
        app="Orca",
        workspace="garden",
        product="leaf",
        kind="activity",
        session="a",
        runner="Codex",
        name="棠页阅读",
        goal="阅读",
        event="e1",
    ),
    dict(
        app="Codex",
        workspace="garden",
        product="leaf",
        kind="activity",
        session="a",
        runner="Codex",
        name="棠页阅读",
        goal="阅读",
        event="e1",
    ),
    dict(
        app="Orca",
        workspace="garden",
        product="leaf",
        kind="activity",
        session="b",
        runner="Codex",
        name="棠页阅读",
        goal="阅读",
        event="e2",
    ),
    dict(
        app="Orca",
        workspace="garden",
        product="leaf",
        kind="activity",
        session="c",
        runner="DeepSeek Harness",
        name="棠页阅读",
        goal="阅读",
        event="e3",
    ),
    dict(
        app="Orca",
        workspace="garden",
        product="leaf",
        kind="status",
        name="棠页阅读",
        stage="试读验证",
        next="测试修改文档后还能否找回旧摘记",
        goal="阅读",
    ),
    dict(app="Grok Bot", kind="delivery", document="recheck", original=True),
    dict(
        app="豆包",
        kind="export",
        question="正文很长时，怎样验证返回位置？",
        answer="先记住段落和段内偏移，再测试字体变大后是否仍回到同一句。",
    ),
    dict(app="DeepSeek", kind="installed"),
    dict(app="Orca", kind="activity", session="detached", runner="Codex"),
    dict(app="豆包", kind="export", question="启动一下", answer=""),
)


def discover(events=TRIAL_EVENTS):
    """Map by available evidence, not by application name or number of conversations."""
    groups, found, covered = {}, {}, set()
    for e in events:
        kind, app = e["kind"], e["app"]
        if kind in {"status", "activity"} and e.get("product") and e.get("workspace") and e.get("name"):
            key = "p-" + digest(e["workspace"], e["product"])[:18]
            group = groups.setdefault(
                key, {"apps": [], "runs": set(), "events": set(), "status": set(), "first": e}
            )
            if e.get("event") and e["event"] in group["events"]:
                continue
            for name in (app, e.get("runner")):
                if name and name not in group["apps"]:
                    group["apps"].append(name)
            group["events"].add(e.get("event"))
            if kind == "activity" and e.get("session"):
                group["runs"].add((e.get("runner"), e["session"]))
            if kind == "status":
                group["status"].add((e.get("stage", ""), e.get("next", "")))
            covered.add(app)
        elif kind == "delivery" and e.get("original") and e.get("document") in PAPERS:
            article = PAPERS[e["document"]]
            if article.extra:
                found[article.extra] = dict(
                    key=article.extra,
                    kind="news",
                    name=app,
                    label="行业资讯",
                    detail="已识别一份带原始出处的日报",
                    evidence="只接收日报，不读取普通聊天",
                    effect="首页增加一条虚构资讯",
                    nameplate=article.title,
                )
                covered.add(app)
        elif kind == "export" and e.get("question") and e.get("answer"):
            key = "q-" + digest(app, e["question"])[:18]
            found[key] = dict(
                key=key,
                kind="research",
                name=app,
                label="个人研究",
                detail="已识别一组完整问答",
                evidence="来自已提供的示例导出文件",
                nameplate=e["question"],
                content=e["answer"],
                effect="可在摘记中回看，不混入资讯",
            )
            covered.add(app)
    projects = []
    for key, group in groups.items():
        first = group["first"]
        facts = group["status"]
        stage, step = next(iter(facts)) if len(facts) == 1 else ("进度待核对", "")
        projects.append(
            dict(
                key=key,
                kind="project",
                name=first["name"],
                label="项目进度",
                detail=f"{len(group['runs'])} 个会话归入同一项目",
                evidence=" · ".join(group["apps"]),
                nameplate=stage,
                content=step,
                effect="优先展示相关资讯",
                topic=first.get("goal", ""),
            )
        )
    missing = [
        dict(
            key="m-" + digest(e["app"])[:18],
            name=e["app"],
            label="仅发现安装",
            kind="unavailable",
            detail="没有可读的本机资料。提供导出后再识别。",
        )
        for e in events
        if e["kind"] == "installed" and e["app"] not in covered
    ]
    return [*projects, *found.values(), *missing]


SOURCES = {row["key"]: row for row in discover()}


def by_key(key: str):
    if key not in PAPERS:
        raise AppError("unknown_article", "找不到这篇试读文章。", 404)
    return PAPERS[key]
