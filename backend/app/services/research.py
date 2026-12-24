"""Conservative local classification and matching. No user text is evaluated or logged."""

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from app.services import quality
from app.tools.documents import private_text

SHANGHAI = ZoneInfo("Asia/Shanghai")
SPLIT = re.compile(
    r"(?<=[。！？!?；;\n])|(?<=[.])\s+|[，,]\s*(?=(?:(?:然后|再|并且|并|接着|同时|顺便|最后|and then|then|and)\s*)?(?:请|帮我|把|将|发给|发送|写入|保存|打开|修改|上传|生成|导出|制作|publish|send|save|create|update|email|run|upload|delete|export))",
    re.I,
)
ACTION = re.compile(
    r"^(?:打开|执行|关闭|上传|下载|删除|修改|更改|改成|添加|调整|点击|点开|推送|创建|新建|安装|部署|读取|重启|提交|登录|运行|打包|重新打包|帮我发|导出|保存|转发|发送|发给|粘贴|复制|继续|开始开发|开始做|修复|实现|触发|切换|翻译|排版|重写|按推荐|通过|验收|测试一下|查收|停止|记住|提醒|安排|收集到|启动|写入|update\b|open\b|close\b|please run\b|send\b|delete\b|save\b|run\b|deploy\b|email\b|export\b|install\b|upload\b|create\b|generate\b|rewrite\b|write\b|continue\b|fix\b)|^(?:把|将|给).{0,120}(?:发|保存|写|改|放|删|输出|打包|加到|整理成)|^(?:做|帮忙做|出|写|生成|制作|整理|给我|产出|输出|提供).{0,24}(?:报告|表格|文档|PPT|pdf|表单|邮件|清单|方案|海报|原型|代码|发给)",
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
    r"为什么|为啥|是什么|有哪些?|哪(?:些|种|个|家|里|款|一|方面|类|位|本|部|儿)|多少|几点|多久|何时|怎么|怎样|如何|什么|区别|差异|优缺点|优劣|缺点|优势|是否|能否|意味着|何种|谁|有无|哪样|可不可以|有没有|值不值得|值得吗|能不能|[吗么？?]|^(?:比较|对比|分析|调研|研究|评估|解释|了解|知道|弄清|搞清|查一查|查查|查一下|查找|查询|搜一下|搜索|盘点|核实|核对|推荐|举例说明|介绍|梳理|总结一下|列举|讲讲|说说)|\b(?:what|who|why|which|where|when|how|can|could|does|do|is|are|compare|research|evaluate|summarize|explain|analyze|review|find|list|pros and cons|versus|vs)\b",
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
ACTION_TAIL = re.compile(
    r"(?:，|,|并且|然后|再把|顺便|\s+and\s+)\s*(?:并|再|然后|请|帮我|把|将|发我|发送|导出|写入|保存|send|save|export|email|upload).*$",
    re.I,
)
FILLER = re.compile(
    r"^(?:(?:请(?:问)?|帮我|麻烦你?|能不能帮我|可以帮我|再|然后|请你|接着|并且|同时|顺便|please\b|then\b|and then\b)\s*)+",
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


def question_only(raw: str, context=False) -> str:
    if (
        not raw
        or len(raw) > 12000
        or private_text(raw)
        or INJECTION.search(raw)
        or quality.envelope(raw)
        or "\x60\x60\x60" in raw
    ):
        return ""
    keep = []
    for part in SPLIT.split(raw):
        part = part.strip(" \r\n，,；;")
        clean = FILLER.sub("", part).strip()
        clean = quality.RESEARCH_INTRO.sub("", clean)
        if not clean or CHAT.fullmatch(clean) or ACTION.search(clean) or quality.administrative(clean):
            continue
        if REQUIREMENT.search(clean) and not re.search("怎么|如何|为什么|哪种|什么区别", clean):
            continue
        clean = ACTION_TAIL.sub("", clean).strip(" ，,")
        if len(clean) < 2:
            continue
        if (
            INTENT.search(clean) or ((context or keep) and FOLLOW_UP.search(clean))
        ) and not CHAT.fullmatch(clean):
            keep.append(clean)
    return re.sub(r"(?<=[。！？]) (?=[一-鿿])", "", " ".join(keep))[:300]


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


def usable_answer(item):
    if not item.complete or not item.text.strip():
        return "", "incomplete"
    text = item.text.strip()
    if private_text(text) or INJECTION.search(text) or len(text) > 120000:
        return "", "unsafe_answer"
    if quality.noise(text) or (len(text) < 120 and (ACK.search(text) or CHAT.fullmatch(text))):
        return "", "incomplete"
    return text, ""


def pair(messages: list[Message], origin: str):
    """Exact request joins first. Legacy Orca permits one unambiguous adjacent answer."""
    by_thread = defaultdict(list)
    seen = set()
    for m in messages:
        if m.role not in ("user", "assistant") or not m.thread:
            continue
        key = (m.thread, m.role, m.ref, m.text, m.complete)
        if key not in seen:
            seen.add(key)
            by_thread[m.thread].append(m)
    results = []
    filtered = 0
    unmatched = 0
    for thread, raw in by_thread.items():
        rows = sorted(raw, key=lambda m: (m.seq, m.at, m.role != "user"))
        keyed = defaultdict(list)
        users = defaultdict(list)
        for m in rows:
            if m.request:
                (users if m.role == "user" else keyed)[m.request].append(m)
        context = False
        previous_unanswered = False
        for index, m in enumerate(rows):
            if m.role != "user":
                continue
            title = question_only(m.text, context)
            context = bool(title)
            following = []
            for pos in range(index + 1, len(rows)):
                other = rows[pos]
                if other.role == "user":
                    break
                if not other.request:
                    following.append(other)
            uncertain = previous_unanswered
            previous_unanswered = not m.request and not following
            if not title or not m.complete:
                filtered += 1
                continue
            missing = "no_answer"
            if m.request and len(users[m.request]) == 1:
                candidates = keyed[m.request]
            elif m.request or origin == "grok" or uncertain:
                missing = "unlinked"
                candidates = []
            else:
                candidates = following
            answers = []
            for candidate in candidates:
                if m.at and candidate.at and candidate.at < m.at:
                    missing = "unlinked"
                    continue
                text, reason = usable_answer(candidate)
                if text:
                    answers.append((text, candidate.at))
                else:
                    missing = reason
            body, answer_at = "", 0
            if len(set(t for t, _ in answers)) == 1:
                body, answer_at = answers[-1]
                missing = ""
            elif answers:
                missing = "ambiguous"
            if missing in ("unlinked", "ambiguous"):
                unmatched += 1
            turn = m.request if m.request and len(users[m.request]) == 1 else m.ref
            results.append(Research(thread, turn, title, body, missing, m.at, m.project, answer_at))
    return results, filtered, unmatched
