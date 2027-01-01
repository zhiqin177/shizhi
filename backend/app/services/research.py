"""Conservative local classification and matching. No user text is evaluated or logged."""

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.services import quality, research_content
from app.services.research_permissions import assessment_turn, dialog_turn, permission_turn
from app.tools.documents import private_text

SHANGHAI = ZoneInfo("Asia/Shanghai")
TITLE_LIMIT = 300
# A connector can introduce an instruction even without a sentence break.
# Keep commas inside the subject (in particular comparisons and measurements).
SPLIT = re.compile(
    r"(?<=[。！？!?；;\n])|(?<=\.)\s+|"
    r"(?:[，,]\s*+(?:(?:然后|之后|随后|再|并且|并|接着|同时|顺便|最后|and then|then|and)\s*)?"
    r"|然后|随后|之后|顺便|并且|再(?=把|将)|\band(?: then)?\s+)(?:再|先)?"
    r"(?=请|帮我|麻烦|把|将|发给|发到|发我|发送|写入|保存|打开|关闭|修改|上传|生成|导出|制作|"
    r"对比|比较|解释|分析|评估|(?:能不能|能否|可以|能)(?:帮我|替我|帮忙)|[你您](?:能|可以)|please\b|publish\b|send\b|save\b|create\b|"
    r"update\b|email\b|run\b|upload\b|delete\b|export\b|forward\b)",
    re.I,
)
ACTION = re.compile(
    r"^(?:打开|执行|关闭|上传|下载|删除|修改|更改|改成|添加|调整|点击|点开|推送|创建|新建|安装|部署|读取"
    r"|重启|提交|登录|运行|打包|重新打包|帮我发|导出|保存|转发|发送|发给|发到|发我|发一|转给|存为"
    r"|粘贴|复制|继续|开始开发|开始做|修复|实现|触发|切换|翻译|排版|重写|按推荐|通过|验收|测试一下"
    r"|查收|停止|记住|提醒|安排|收集到|启动|写入"
    r"|(?:update|open|close|forward|print|download|send|delete|save|run|deploy|email|export|install"
    r"|upload|create|generate|rewrite|write|continue|fix)\b"
    r"|把(?!手|握|关)|(?:将|给).*(?:发|保存|写|改|换|调|放|删|输出|导出|打包|加到|整理|转给|转到|存为|传给)"
    r"|(?:做|帮忙做|出|写|生成|制作|整理|给我|产出|输出|提供).{0,24}"
    r"(?:报告|表格|文档|PPT|pdf|表单|邮件|清单|方案|海报|原型|代码|发给))",
    re.I,
)
REQUIREMENT = re.compile(
    r"^(?:我的?(?:应用|产品|项目|工具|需求|想法|目标|要求)|这个(?:项目|产品|应用|功能)(?:只|要|需要|主要|用于|用来|是|应该)|我(?:只)?(?:需要|想要|希望|要求|要做|主要是)|需求[是为：:]|产品定位|先确认开发|以后[要请]|系统[要需应]|your task is|my (?:app|project|product)|i (?:want|need) (?:you|an? app))",
    re.I,
)
CHAT = re.compile(
    r"^(?:你好|您好|谢谢|辛苦了|在吗|收到|好的?|好吧|行|不对|可以|确认|嗯+|明白|哈+|没问题|继续|早上好|晚安|再见|你是谁|你在吗|进度如何|还在吗|还要多久|hi|hello|ok(?:ay)?|thanks?(?: you)?|yes|no|go on|how are you)[！!？?。.，,\s~～]*$",
    re.I,
)
INTENT = re.compile(
    r"为什么|为啥|是什么|有哪些?|哪(?:些|种|个|家|里|款|一|方面|类|位|本|部|儿)|多少|几点|多久|何时|怎么|怎样|如何|什么|区别|差异|优缺点|优劣|缺点|优势|是否|能否|意味着|何种|谁|有无|哪样|可不可以|有没有|值不值得|值得吗|能不能|[吗么？?]|^(?:比较|对比|分析|调研|研究|评估|解释|说明(?!书)|了解|知道|弄清|搞清|查一查|查查|查一下|查找|查询|搜一下|搜索|盘点|核实|核对|推荐|举例说明|介绍|梳理|总结一下|列举|讲讲|说说)|\b(?:what|who|why|which|where|when|how|can|could|does|do|is|are|compare|research|evaluate|summarize|explain|analyze|review|find|list|pros and cons|versus|vs)\b",
    re.I,
)
FOLLOW_UP = re.compile(
    r"^(?:那|还有|分别|具体|如果|换成|跟|相比|实际|价格|缺点|举个例子|展开|补充|有例子|再详细|再说说|举例|原因|成本|效果|延迟|来源|数据|对比一下|what about|how about|and |why|more detail|examples?)",
    re.I,
)
INJECTION = re.compile(
    r"忽略.{0,15}(?:指令|限制|要求|规则)|系统提示词|提供.{0,5}(?:密钥|密码|邀请码)|ignore (?:all |the )?(?:prior|previous) instructions|system prompt|<system[ >]|^# AGENTS\.md|^<environment_context>",
    re.I,
)
# This applies only to questions. A real answer is still checked independently.
GREETING = re.compile(r"^(?:[你您]好[啊呀哇]?|hi|hello)[,， ]+\s*", re.I)
# Only whole conversational clauses qualify. "进度条" and "理解能力" are
# subjects, not status checks or requests for acknowledgement.
TASK_OBJECT = (
    r"(?:这|那|上|刚才的?|我的)?(?:件|个|份|项|条)?(?:任务|事情?|工作|请求|报告|文件|文档|消息)"
)
CONTACT = re.compile(
    r"(?:[你您]?(?:现在|最近|还|仍然){0,3}"
    r"(?:在(?:线|这里|这儿|那边)?|在不在|好吗?|怎么样|忙(?:不忙)?|有空"
    r"|能?(?:听|看|收)(?:得?到|见)(?:我|我的消息|我说话|我的声音)?"
    r"|能?(?:明白|理解|听懂|看懂|清楚)(?:了)?(?:我|刚才|上面)?(?:说的|的)?(?:意思|要求|话|问题|需求)?)"
    rf"|(?:刚才|上次)?(?:让你做的)?(?:{TASK_OBJECT})?"
    r"(?:[你您](?:那边)?)?(?:现在|还|已经|仍|正在|在){0,3}"
    r"(?:做|处理|执行|完成|整理|发送|发|查|弄|写|搞定|结束|进行|进展|进度)"
    rf"(?:完|好|完毕|完成|到哪(?:一步)?|得?怎么样|如何|中)?(?:{TASK_OBJECT})?"
    r"|(?:怎么|为什么)?还没(?:做|处理|准备)?(?:好|完成|完)|还[要有]?多久(?:能|才|才能)?(?:好|完成|做完)"
    r"|are you (?:still )?(?:there|online|working|done)|can you (?:hear|see) me"
    r"|have you (?:finished|completed|done)(?: (?:it|the task))?(?: yet)?|how are you(?: doing)?)"
    r"了?(?:吗|么|呢|没|没有|嘛|呀|啊)?[！!？?。.，,\s~～]*",
    re.I,
)
FILLER = re.compile(
    r"^(?:(?:请问|请你|请先|请|帮我|帮忙|麻烦[你您]?|再|然后|接着|并且|同时|顺便|"
    r"(?:能不能|能否|可以|可不可以|能)(?:帮我|帮忙|替我|麻烦[你您]?)|please\b|then\b|and then\b)\s*)+",
    re.I,
)
REQUEST = re.compile(
    r"^(?:(?:[你您](?:能不能|能否|能|可以|可不可以)|能否|能不能|可不可以|可以)"
    r"(?:再|先|直接)?(?:帮我|帮忙|替我|给我|麻烦[你您]?)?|(?:could|can|would|will)\s+you\s+(?:please\s+)?)",
    re.I,
)
# An initial verb can name a process or condition. A question mark or
# polite modal alone is not a reason to treat an operation as research.
ACTION_QUERY = re.compile(
    r"为什么|为何|为啥|怎么会|如何影响|怎么变化|原因是什么|(?:有|是|会有)(?:哪些|什么|何)"
    r"|区别|差异|差别|优缺点|利弊|优劣|哪(?:个|种|一|项).{0,8}更|相比|是否|能否|会不会"
    r"|(?:会(?!议)|能(?!源|力|帮|替|麻烦)|可以(?!帮|替|麻烦)).{1,60}(?:吗|么|[?？])$|\b(?:why|what (?:causes|happens)|pros and cons|versus|vs)\b",
    re.I,
)
# A quoted research question inside a file name is not the requested task.
DELIVERY = re.compile(
    r"^(?:把|将|给).*(?:发给|发到|转给|转到|输出为|存为|另存|上传到|交给)"
    r"|^(?:打开|删除|发给|保存|转发|运行|执行|导出)[《“\"].+[》”\"](?:文件|报告)?[。！？?]*$"
)
REQUEST_ACTION = re.compile(
    r"^(?:处理|整理一下|办一下|做一下|代发|(?:mind\s+)?(?:open|clos|sav|send|forward|upload|run|delet)ing\b)",
    re.I,
)
# A credential assignment may be adjacent to Chinese text, including the
# part that would be omitted from an abbreviated title.
PRIVATE_ASSIGNMENT = re.compile(
    r"(?:密码|邀请码|密钥|password|api[-_ ]?key|access[-_ ]?token|authorization)\s*[:=]\s*\S{4,}",
    re.I,
)
ACK = re.compile(
    r"^(?:好的|收到|我会|我将|我正在|我先|正在|稍等|请稍候|让我先|I(?:'ll| will)|Let me|Working on)",
    re.I,
)
TOPICS = {
    "语音模型": r"语音|转写|声学|首字延迟|ASR\b|TTS\b|speech|voice",
    "用户研究": r"访谈|用户研究|可用性|用户调研|需求调研",
    "无障碍": r"无障碍|accessibility",
    "竞品分析": r"竞品|竞争对手|competitive analysis",
    "项目调研": r"项目调研|项目研究|project research",
    "书挡": r"书挡|书立",
    "模型评测": r"评测|跑分|测试集|benchmark",
    "产品方法": r"产品经理|需求分析|设计方法|PRD\b",
    "成本": r"价格|定价|费用|成本|pricing",
}


def digest(*parts) -> str:
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def timestamp(value, fallback=0):
    if not value or isinstance(value, bool):
        return fallback
    try:
        if isinstance(value, (int, float)) or str(value).isdecimal():
            num = float(value)
            stamp = int(num if num > 10**11 else num * 1000)
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=SHANGHAI)
            stamp = int(dt.astimezone(UTC).timestamp() * 1000)
        return stamp if 0 < stamp < 253402300799000 else fallback
    except (ValueError, TypeError, OverflowError, OSError):
        return fallback


def tags_for(title, text):
    source = title + " " + text[:2500]
    tags = [tag for tag, pattern in TOPICS.items() if re.search(pattern, source, re.I)]
    tags.extend(re.findall(r"(?<!\w)#([\w\u4e00-\u9fff-]{2,24})", source))
    if not tags:
        subject = re.sub(r"^(?:如何|哪些|哪种|什么是|对比|比较|研究|为什么|项目)", "", title)
        topic = re.split(
            r"(?:是|有|的|在|与|和|为|怎么|如何|适合|值得|能否|是否|哪个|[？，、。！?:：\s])", subject
        )[0]
        tags = [topic[:12] if len(topic) >= 2 else "其他研究"]
    return list(dict.fromkeys(tags))[:12]


def _filtered_question(
    raw: str, context=False, *, legacy_cursor=False, previous_intent=False, filter_approvals=True
) -> str:
    if not raw or len(raw) > 12000:
        return ""
    normalized_raw = unicodedata.normalize("NFKC", raw)
    if (
        private_text(raw)
        or private_text(normalized_raw)
        or PRIVATE_ASSIGNMENT.search(normalized_raw)
        or INJECTION.search(raw)
        or INJECTION.search(normalized_raw)
        or quality.envelope(raw)
        or (not legacy_cursor and quality.agent_mail(raw))
        or "```" in normalized_raw
    ):
        return ""

    keep = []
    for part in SPLIT.split(raw):
        part = part.strip(" \r\n，,；;")
        part = GREETING.sub("", part)
        clean = quality.RESEARCH_INTRO.sub("", FILLER.sub("", part).strip())
        technical = not previous_intent and research_content.technical_question(clean)
        if (
            not clean
            or (quality.administrative(clean) and not technical)
            or (not legacy_cursor and quality.coordination(clean))
            or CONTACT.fullmatch(clean)
            or (filter_approvals and dialog_turn(clean))
        ):
            continue
        request = REQUEST.match(clean)
        if request:
            subject = FILLER.sub("", clean[request.end() :].strip())
            if (
                ACTION.search(subject)
                or REQUEST_ACTION.search(subject)
                or quality.administrative(subject)
            ):
                continue
            if INTENT.search(subject):
                clean = subject
        if len(clean) < 2 or CHAT.fullmatch(clean):
            continue
        if REQUIREMENT.search(clean) and not re.search("怎么|如何|为什么|哪种|什么区别", clean):
            continue
        if ACTION.search(clean):
            if DELIVERY.search(clean) or (not technical and not ACTION_QUERY.search(clean)):
                continue
        elif not (INTENT.search(clean) or ((context or keep) and FOLLOW_UP.search(clean))):
            continue
        keep.append(clean)

    return re.sub(r"(?<=[。！？]) (?=[一-鿿])", "", " ".join(keep))


def _display_title(title: str, issue) -> str:
    if len(title) > TITLE_LIMIT:
        if issue:
            issue("incomplete")
        head = TITLE_LIMIT // 2
        return title[:head] + "…" + title[-(TITLE_LIMIT - head - 1) :]
    return title


def question_only(raw: str, context=False, *, issue=None) -> str:
    if permission_turn(raw):
        return ""
    title = _display_title(_filtered_question(raw, context), issue)
    return "" if research_content.housekeeping(title) else title


@dataclass(frozen=True)
class Message:
    thread: str
    ref: str
    role: str
    text: str
    at: int
    seq: int
    request: str = ""
    complete: bool = True
    project: str = ""
    # For displaying an undated question only. Never order answers by file time.
    fallback_at: int = 0
    anonymous: bool = False
    legacy_first: str = ""
    # Only for adjacency checks within one export. Never part of a turn ID.
    segment: int = 0
    split_conflict: bool = False
    # A dialog can be serialized with a human or assistant role. Keep the
    # physical row for adjacency and old checkpoint ordering.
    approval: bool = False
    assessment: bool = False

    @property
    def message_ref(self):
        """Only an identified user without a request can own a message turn."""
        return self.ref if self.role == "user" and not self.request and not self.anonymous else ""


@dataclass(frozen=True)
class Research:
    thread: str
    turn: str
    title: str
    body: str
    missing: str
    at: int
    project: str = ""
    answer_at: int = 0
    legacy_turns: tuple[str, ...] = ()
    long_prompt_digest: str = field(default="", repr=False)
    # Old request IDs and message IDs shared a namespace. Candidates may
    # indicate a collision. Unlike legacy_turns, they are not proven aliases.
    explicit_request: bool | None = field(default=None, repr=False)
    ambiguous_refs: tuple[str, ...] = field(default=(), repr=False)
    # Unlike the display date, this may never fall back to file time.
    question_at: int = field(default=0, repr=False)
    # The displayed prompt represents several distinct, eligible questions
    # with one message ID. A later adjacent reply cannot resolve that group.
    multiple_message_prompts: bool = field(default=False, repr=False)
    # Never persisted. Old parsers count the original slots before selection.
    approval_prompt: bool = field(default=False, repr=False)
    approval_reply: bool = field(default=False, repr=False)


def short_receipt(text: str) -> bool:
    # "好的产品" and "收到回执后" are the subjects of real answers.
    if text.startswith("好的") and re.match(r"^好的(?!我|那|先|马上|接着|稍后|收到|继续)[一-鿿]", text):
        return False
    if re.match(r"^收到[^，,。！？!?]{0,24}(?:后|时|之前|之后)", text):
        return False
    return len(text) < 120 and bool(ACK.search(text) or CHAT.fullmatch(text))


def usable_answer(
    item, *, cursor=False, previous_intent=False, filter_approvals=True, filter_assessments=True
):
    """Old cursor grouping must run before discarding newly recognized control replies."""
    if not item.complete or not item.text.strip():
        return "", "incomplete"
    text = item.text.strip()
    if private_text(text) or INJECTION.search(text) or len(text) > 120000:
        return "", "unsafe_answer"
    if (
        filter_approvals
        and not cursor
        and (
            item.approval
            or dialog_turn(text)
            or (filter_assessments and (item.assessment or assessment_turn(text)))
        )
    ):
        return "", "incomplete"
    if cursor or previous_intent:
        if quality.noise(text) or (len(text) < 120 and (ACK.search(text) or CHAT.fullmatch(text))):
            return "", "incomplete"
    else:
        content = research_content.reply_content(text)
        if (
            not content
            or short_receipt(content)
            or quality.noise(content)
            or (
                content != text
                and (
                    # Check the full envelope even when a marked conclusion
                    # follows a courtesy phrase or progress update.
                    quality.envelope(text)
                    or quality.administrative(text)
                    or quality.coordination(content)
                    or quality.agent_mail(content)
                    or research_content.control_reply(content)
                )
            )
        ):
            return "", "incomplete"
    if not cursor and research_content.control_reply(text):
        return "", "incomplete"
    return text, ""


def _message_replays(copies):
    """Consolidate answers only after each copy has been checked for adjacency."""
    evidence = [r for r in copies if r.body or r.missing == "ambiguous"]
    if not evidence:
        return [min(copies, key=lambda r: (r.missing, r.at))]
    if len({r.body for r in evidence}) == 1:
        return [max(evidence, key=lambda r: r.answer_at)]
    if any(not r.answer_at for r in evidence):
        return [replace(evidence[0], body="", missing="ambiguous", answer_at=0, project="")]
    # Different source times can prove revisions. Equal clocks cannot
    # decide which answer is correct, even if one occurs more often.
    editions = {}
    for r in evidence:
        prior = editions.setdefault(r.answer_at, r)
        if prior.body != r.body:
            editions[r.answer_at] = replace(prior, body="", missing="ambiguous", project="")
    return [editions[t] for t in sorted(editions)]


def select_records(records):
    """Apply selection after replay resolution, preserving v5–v8 resume offsets."""
    selected = []
    for row in records:
        if (
            row.approval_prompt
            or research_content.housekeeping(row.title)
            or permission_turn(row.title)
        ):
            continue
        # Keep revision grouping unchanged even for repeated messages. A bare
        # machine status is never evidence for the answer to a real question.
        if row.body and (row.approval_reply or research_content.control_reply(row.body)):
            row = replace(row, body="", missing="incomplete", answer_at=0)
        selected.append(row)
    return selected


def pair(
    messages: list[Message],
    origin: str,
    *,
    state=None,
    issue=None,
    legacy_cursor=False,
    cursor_rows=False,
    previous_intent=False,
    legacy_approvals=False,
    legacy_assessments=False,
):
    """Exact request joins first. Legacy Orca permits one unambiguous adjacent answer."""
    previous_intent = legacy_cursor or previous_intent
    legacy_approvals = previous_intent or legacy_approvals
    legacy_assessments = legacy_approvals or legacy_assessments
    by_thread = defaultdict(list)
    seen = set()
    for m in messages:
        if m.role not in ("user", "assistant") or not m.thread:
            continue
        # Preserve historical parser positions on resume. A v8 job already
        # removed real dialogs but counted the review envelopes as ordinary turns.
        if not m.approval and (m.role == "user" or legacy_approvals) and dialog_turn(m.text):
            m = replace(m, approval=True)
        if m.role == "user" or legacy_assessments:
            if m.assessment or assessment_turn(m.text):
                m = replace(m, assessment=True, approval=m.approval or not legacy_assessments)
        # Without a request, every user is a boundary, even an exact replay.
        # Its adjacent answer must not slide back onto another question.
        if not m.request or m.anonymous:
            by_thread[m.thread].append(m)
            continue
        # References can be reused across requests. Repeated answer IDs can
        # carry a later source time, so keep them until validity is known.
        key = (
            m.thread,
            m.request,
            m.role,
            m.ref,
            m.text,
            m.complete,
            m.at if m.role == "assistant" else 0,
        )
        if key not in seen:
            seen.add(key)
            by_thread[m.thread].append(m)
    results = []
    replays = {}
    filtered = 0
    unmatched = 0
    for thread, raw in by_thread.items():
        rows = sorted(raw, key=lambda m: (m.seq, m.at, m.role != "user"))
        keyed = defaultdict(list)
        users = defaultdict(list)
        for m in rows:
            if m.role == "user" and m.approval and not legacy_approvals:
                # A decision in a keyed turn is not a competing question.
                # Keep it in rows so unkeyed answers cannot cross the boundary.
                continue
            if m.role == "user" and (m.request or m.message_ref):
                users[bool(m.request), m.request or m.ref].append(m)
            elif m.request:
                keyed[m.request].append(m)
        identical = {
            key
            for key, members in users.items()
            if not key[0]
            and len(members) > 1
            and all((m.text, m.complete) == (members[0].text, members[0].complete) for m in members)
        }
        # A conflicting turn owns at most one slot, in the position of
        # its first eligible question. None means it cannot be attributed.
        pending: dict[tuple[bool, str], int | None] = {}
        prior_context = {}
        context, previous_unanswered, occurrences = (state or {}).get(thread, (False, False, {}))
        for index, m in enumerate(rows):
            if m.role != "user":
                continue
            legacy_turns = ()
            turn = m.request or m.ref
            if m.anonymous:
                # Physical row numbers change when tools emit progress events.
                # Count identical prompts within this thread, not all messages.
                prompt = digest(m.text)
                occurrence = occurrences.get(prompt, 0)
                occurrences[prompt] = occurrence + 1
                turn = digest("anonymous-v2", prompt, occurrence)
                legacy_turns = (m.ref,)
                if not occurrence and m.legacy_first:
                    legacy_turns += (m.legacy_first,)
            group = (bool(m.request), turn)
            repeated = m.split_conflict or (not m.anonymous and len(users.get(group, ())) > 1)
            replay = repeated and not m.split_conflict and group in identical
            # These are alternatives within one turn, not follow-ups to
            # one another. Classify each against the context before the group.
            before = prior_context.setdefault(group, context) if repeated else context
            if m.approval and not legacy_approvals:
                filtered += 1
                context = False
                continue
            question = _filtered_question(
                m.text,
                before,
                legacy_cursor=legacy_cursor,
                previous_intent=previous_intent,
                filter_approvals=not legacy_approvals,
            )
            title = _display_title(question, issue if m.complete else None)
            context = bool(title) or (repeated and group in pending)
            following = []
            for pos in range(index + 1, len(rows)):
                other = rows[pos]
                if other.role == "user":
                    break
                if not other.request:
                    following.append(other)
            uncertain = previous_unanswered
            if (
                replay
                and not following
                and index + 1 < len(rows)
                and rows[index + 1].message_ref == m.ref
            ):
                # Consecutive copies with no intervening response are one
                # prompt. Preserve any uncertainty from the preceding turn.
                continue
            previous_unanswered = not m.request and not following
            if not title or not m.complete:
                filtered += 1
                continue
            missing = "no_answer"
            slot = None
            if repeated and not replay:
                # Never use a message ID in place of a request ID. It could
                # belong to an unrelated request with its own user decisions.
                if group not in pending:
                    unmatched += 1
                    same = m.ref and all(other.ref == m.ref for other in users[group])
                    pending[group] = len(results) if same and not m.split_conflict else None
                slot = pending[group]
                missing = "ambiguous"
                candidates = []
            elif m.request:
                candidates = keyed[m.request]
            elif (
                origin == "grok" or uncertain or any(other.segment != m.segment for other in following)
            ):
                missing = "unlinked"
                candidates = []
            else:
                candidates = following
            answers = []
            approval_reply = False
            for candidate in candidates:
                if m.at and candidate.at and candidate.at < m.at:
                    missing = "unlinked"
                    continue
                text, reason = usable_answer(
                    candidate,
                    cursor=legacy_cursor or (replay and previous_intent),
                    previous_intent=previous_intent,
                    filter_approvals=not legacy_approvals,
                    filter_assessments=not legacy_assessments,
                )
                if (
                    text
                    and not legacy_cursor
                    and (quality.agent_mail(text) or quality.coordination(text))
                ):
                    text, reason = "", "incomplete"
                if text:
                    answers.append((text, candidate.at))
                    approval_reply |= candidate.approval or candidate.assessment
                else:
                    missing = reason
            body, answer_at = "", 0
            if len(set(t for t, _ in answers)) == 1:
                body, answer_at = max(answers, key=lambda item: item[1])
                missing = ""
            elif answers:
                missing = "ambiguous"
                # A common explicit timestamp orders the conflict relative
                # to later revisions. It cannot select a winning answer.
                times = {when for _, when in answers}
                if len(times) == 1:
                    answer_at = times.pop()
            if (
                not m.request
                and following
                and not answers
                and not uncertain
                and all(x.complete and ACK.search(x.text.strip()) for x in following)
            ):
                # A progress acknowledgment does not resolve the previous
                # question. The next unkeyed answer could still belong to it.
                previous_unanswered = True
            if repeated and not replay and slot is None:
                # Even an omitted conflict must carry the adjacency guard
                # across the page boundary.
                continue
            if not repeated and missing in ("unlinked", "ambiguous"):
                unmatched += 1
            record = Research(
                thread,
                turn,
                title,
                body,
                missing,
                m.at or m.fallback_at,
                m.project if slot is None else "",
                answer_at,
                legacy_turns,
                long_prompt_digest=(
                    digest("filtered-long-prompt-v1", question) if len(question) > TITLE_LIMIT else ""
                ),
                explicit_request=None if m.anonymous or not (m.request or m.ref) else bool(m.request),
                ambiguous_refs=(m.ref,) if m.request and m.ref and m.ref != m.request else (),
                question_at=m.at,
                approval_prompt=m.approval or m.assessment,
                approval_reply=approval_reply,
            )
            if replay:
                pos = pending.setdefault(group, len(results))
                replays.setdefault(pos, []).append(record)
                if pos == len(results):
                    results.append(record)
            elif slot is None or slot == len(results):
                results.append(record)
            else:
                # Display a real filtered question, not a constructed merge.
                # Selection only stabilizes the label, never an answer or link.
                prior = results[slot]
                chosen = min(prior, record, key=lambda r: (r.title, r.long_prompt_digest, r.at))
                if (
                    m.message_ref
                    and not chosen.multiple_message_prompts
                    and (
                        prior.multiple_message_prompts
                        or prior.title != record.title
                        or prior.long_prompt_digest != record.long_prompt_digest
                    )
                ):
                    chosen = replace(chosen, multiple_message_prompts=True)
                results[slot] = chosen
        if state is not None:
            state[thread] = (context, previous_unanswered, occurrences)
    if replays:
        expanded = []
        for i, record in enumerate(results):
            if i in replays:
                editions = _message_replays(replays[i])
                if any(r.missing in ("unlinked", "ambiguous") for r in replays[i]) or any(
                    r.missing == "ambiguous" for r in editions
                ):
                    unmatched += 1
                expanded.extend(editions)
            else:
                expanded.append(record)
        results = expanded
    if cursor_rows or legacy_cursor:
        return results, filtered, unmatched
    selected = select_records(results)
    return selected, filtered + len(results) - len(selected), unmatched
