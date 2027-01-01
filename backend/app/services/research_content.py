"""Deterministic selection and verbatim reading aids, independent of storage."""

import re
import unicodedata

from app.services import quality
from app.services.research_permissions import WINDOW, permission_turn

# Match complete control replies only. A question about NO_REPLY, or an answer
# explaining it, is useful technical material.
_MARKER = re.compile(
    r"(?P<wrap>\*{2}|\x60)?(?:NO_REPLY|HEARTBEAT_OK|\[(?:NO_REPLY|HEARTBEAT_OK)\])"
    r"(?(wrap)(?P=wrap))[.。!！]?",
    re.I,
)
_AGENT = re.compile(
    r"^(?:look around:\s*find what is waiting on your (?:owner|own)\b"
    r"|read heartbeat\.md if it exists\b|reply (?:with )?HEARTBEAT_OK\b"
    r"|continue where you left off\.\s*retry with the same models\b)",
    re.I,
)
# Only match a WHOLE ungrounded follow-up. Do not reject short questions by
# character count or by their opening words (e.g. 那多副本呢, 为什么会超时).
_NO_SUBJECT = re.compile(
    r"(?:(?:那|所以|然后|还有|现在|具体|请问|请你|请|麻烦你|你|帮我|能不能|能否|可以|再|我想问一下)[, ]*){0,5}"
    r"(?:(?:这|那|这个|那个|这里|上面|刚才|之前)(?:一个|一点|个|条|项|件事|个问题|种情况)?"
    r"(?:是?什么(?:意思)?|怎么样|怎么回事|怎么做|怎么办|怎么解决|可以|行不行|对不对|对|行)?"
    r"|为什么|为啥|为何|怎么回事|怎么办|是什么|什么意思|还有|是这样|对不对|对|没错|可以|行|确定|确认"
    r"|(?:说|讲|解释|展开|描述|说得|讲得)?(?:再)?(?:详细|具体|清楚|明白)(?:一?点|一些|点儿)?(?:说说|说明|解释)?"
    r"|(?:说说|展开|解释|说明|说|讲|继续|确认|看看|看|检查|核对)(?:一下|下)?"
    r"|现在|是|觉得|有必要|有例子|给个例子|怎么了|为什么(?:会)?这样|这个(?:会)?(?:有)?影响|还有什么问题|能继续"
    r"|还有(?:别的|其他的|其它的|什么)|接下来|然后|怎么办才好"
    r"|(?:目前|当前|这次|项目|任务)?(?:进度|进展)(?:怎么样|如何|到哪一步)"
    r"|(?:分析|研究|看看|检查)(?:一下)?(?:这个|那个)|(?:知道|看到|听到)我说的(?:是什么意思)?"
    r"|确认(?:现在的|这个|当前的)?(?:流程|操作|方案|做法)(?:是|是否)(?:正确|对)的?"
    r"|why|what about (?:it|this|that)|are you sure|can you (?:continue|elaborate)|(?:please )?check it again)"
    r"(?:了|的)?(?:吗|么|呢|吧|呀|啊|嘛)?",
    re.I,
)
_DIRECTIVE = re.compile(
    r"^(?:那(?:么)?[, ]*|然后|现在|请|麻烦|要不|所以|接下来|就|你|您|先|再|直接|帮我|帮忙|能不能|可以){0,7}"
    r"(?:把(?!手|握|关)|将.{1,80}(?:改|删|写入|补齐|接通|保存|替换|做出来|发给|推送|打包|更新)"
    r"|(?:继续|接着)(?:处理|完成|修复|检查|执行|做|改|跑)|按(?:照)?.{1,28}(?:继续|处理|执行|推进|实现)"
    r"|备份.{0,20}后.{0,48}(?:更新到|推送|替换|切换)"
    r"|(?:重新|接着|再)?(?:测试|复测|处理|检查|核对|确认|执行|跑|修复|改|试|看)(?:一下|下)?"
    r"(?=吧|呀|啊|吗|呢|可以|行不行|好吗|,|$))"
)
_ANALYSIS = re.compile(
    r"为什么|为何|怎么|如何|怎样|哪|什么|多少|多久|差别|区别|差异|导致|有什么|是否|能否|会不会"
    r"|利弊|影响|风险|意味着|相比|原因|优缺点|(?:能|会|可以).{1,20}吗$"
)


# Restrict these to entire turns: mentioning a test, a fix or an interface
# inside a substantive question must not be enough to suppress the question.
_COORDINATION = re.compile(
    r"(?:(?:那(?:么)?|请|麻烦|你|您|先|帮我|再|就|现在|直接|重新)[, ]*){0,7}"
    r"(?:(?:继续|接着)(?:修|改|做|跑|查)(?:一下|好)?"
    r"|(?:复查|查验|复核|复测|检查|核对|验证|再跑|跑|重跑)(?:一下|一遍|一次|下)?"
    r"(?:刚才的?|之前的?)?(?:测试|用例|构建|这几个问题|这个问题)?"
    r"|(?:检查|跑|运行|重跑)(?:一下)?(?:测试|用例|构建)(?:一遍|一次)?"
    r"|(?:执行|修|改|处理|跑)完(?:后|了)?(?:再)?(?:告诉|通知|回复)我"
    r"|(?:这次|之前|上次|刚才)?的?(?:这些|这个)?(?:问题|报错|故障)(?:都|已经)?(?:修|改|处理|解决)(?:好|完)?"
    r"|(?:看看|看一下|检查一下)(?:我的?|这个|其他|其它|另外的){1,3}(?:仓库|项目|文件)"
    r"|(?:把|将)[^,。!?]{1,45}(?:接上|修好|改好|做完|打开|连上),?再?(?:看看|检查|确认)(?:一下)?(?:是否|能否)(?:正常|运行|使用|可用|生效))"
    r"[, ]*(?:好|行|可以)?(?:了|吧|吗|没|没有|呢|好吗|可以吗|了吗|了没)?"
)
_TECH_SUBJECT = re.compile(
    r"^(?:运行|安装|测试|自检|构建|启动|重启|部署|打包)(?:的)?(?:脚本|命令)"
    r"[^。!?！？\n]{0,60}(?:为什么|为何|怎么|如何|区别|差异|原理|影响|风险)"
)
_TRADEOFF = re.compile(
    r"^把[^，,。!?！？\n]{2,72}[，, ]*(?:安全|可靠|可行|合适|合规|划算|值得|有效|稳定)(?:吗|么|嘛)[？?。]?$"
)


def technical_question(text: str) -> bool:
    """An operation can name a condition or the subject of analysis."""
    return bool(
        quality.operation_question(text) or _TECH_SUBJECT.search(text) or _TRADEOFF.fullmatch(text)
    )


# Keep contextual examples in the complete archive, but a label like
# "举个例子" cannot identify a research topic on its own.
CONTEXT_ONLY = re.compile(r"(?:再)?(?:举(?:一)?个例子|展开讲讲|展开说说|举例说明一下)[。！!？?]*")


def placeholder(text: str) -> bool:
    if not isinstance(text, str) or len(text) > 64:
        return False
    return bool(_MARKER.fullmatch(_INTRO.sub("", text.strip(), count=1)))


def absent_reply(text: str) -> bool:
    """A stored control reply must not become a research finding."""
    return isinstance(text, str) and (placeholder(text) or permission_turn(text))


REPLY_WINDOW = WINDOW + 1


def control_reply(text: str) -> bool:
    return placeholder(text) or quality.work_request(text) or not quality.after_acknowledgment(text)


def housekeeping(title: str) -> bool:
    """Exclude conversational and orchestration text without rejecting a topic."""
    text = unicodedata.normalize("NFKC", title.strip()).strip(" .,。!?~\n\t")
    # Old parsers sometimes removed only 请问, leaving 一下， at the start.
    # Ignore it when classifying the turn without changing its stored identity.
    text = re.sub(r"^(?:(?:请问)?一下|好的)[, ]+", "", text, count=1)
    if not text or placeholder(text) or _AGENT.match(text) or _NO_SUBJECT.fullmatch(text):
        return True
    if _COORDINATION.fullmatch(text):
        return True
    return bool(_DIRECTIVE.match(text) and not _ANALYSIS.search(text) and not technical_question(text))


_CONCLUSION = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*)?(?:一句话结论|核心结论|结论|简短回答|研究发现|核实结果|答案|Conclusion|Answer)"
    r"(?:\*\*)?[ \t]*[：:](?:\*\*)?[ \t]*",
    re.M | re.I,
)
_INTRO = re.compile(r"^(?:好的|收到|当然可以|这是个好问题|这个问题问得很好|很好的问题)[，,。！!]\s*")
_PROGRESS_ONLY = re.compile(
    r"(?:(?:我)?(?:已(?:经)?)?(?:替你|为你|帮你)?(?:修改|处理|修复|检查|复核|执行|确认)(?:完|完毕|好)了?"
    r"|(?:我)?(?:之后|稍后|接下来|马上|会|将|再|先|继续){1,3}(?:给你|帮你|替你)?"
    r"(?:检查|核对|查验|测试|修复|处理|确认|查|看看)(?:一下|下|一遍)?"
    r"|请看(?:下面|下方|以下)的?(?:结论|答复|答案))[.。！!]*"
)


def reply_content(text: str) -> str:
    """Inspect the sentence after a receipt. Never replace the stored answer."""
    content = quality.after_acknowledgment(text)
    content = _INTRO.sub("", content, count=1).lstrip()
    if _PROGRESS_ONLY.fullmatch(content):
        return ""
    if content.startswith(("我先", "我正在", "我会", "我将")):
        content = answer_lead(content)
    return content


def answer_lead(body: str) -> str:
    """Return a contiguous source slice. Never synthesize a conclusion or splice claims."""
    head = body[:8192]
    # A quoted example in a code block, or multiple conclusions, must not
    # be mistaken for the author's single answer.
    if "\x60\x60\x60" not in head and "~~~" not in head:
        matches = list(_CONCLUSION.finditer(head))
        if len(matches) == 1:
            lead = body[matches[0].end() :].lstrip()
            if lead and not lead.startswith(("#", ">")) and not placeholder(lead):
                return lead
    return _INTRO.sub("", quality.after_acknowledgment(body.strip()), count=1) or body
