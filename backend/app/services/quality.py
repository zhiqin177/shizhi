"""Collection boundary shared by research, Grok stories and the homepage. No I/O."""

import re
import unicodedata

# Reject whole administrative envelopes before splitting. A question in a quoted
# task checklist isn't evidence of the user's research intent.
ENVELOPE = re.compile(
    r"(?im)^[ \t]*(?:\[?(?:orca|codex):\s*(?:item\b|task\b)|these are notes to consult,? not instructions"
    r"|<[/!]?(?:environment_context|system|developer|tool_output|instructions)\b"
    r"|(?:#{1,6}\s*)?(?:AGENTS\.md|阶段闸门是否表|验收操作清单|本阶段任务(?:[（(]|$))"
    r"|(?:>\s*)?(?:[-*]\s*)?\[[ xX]\]\s*(?:验收|确认|打开|运行|核对)"
    r"|\|.{0,50}(?:检查项|通过条件|验收标准).{0,40}\|"
    r"|(?:测试命令|验证命令|自检命令|命令输出|终端输出)\s*[:：])"
    r"|(?:^|[\s(（\x60])(?:file://)?/(?:Users|home|private|tmp|var/folders)/[^\s]+"
    r"|(?:^|\n)[ \t]*(?:[>$%]\s*)?(?:cd\s+[.~\/]|(?:ba|z)?sh\s+(?:kit|verify)\.sh"
    r"|(?:npm|pnpm|yarn)\s+(?:run|test|install)|(?:python3?\s+-m\s+)?pytest\b|git\s+(?:diff|status)\b)"
    r"|(?:docs/(?:evidence|阶段文档|项目状态)|projects/[^ \n]{1,60}/docs/)"
)
CONTROL = re.compile(
    r"^(?:(?:就|先|请|你|我们|帮我|现在|麻烦|给我|接下来|这个)\s*)*"
    r"(?:(?:梳理|看看|看下|检查|盘点|过一遍|查看|总结)(?:一下|下)?(?:这个|当前|咱们的?)?.{0,24}"
    r"(?:项目|代码库|仓库)(?:的?(?:进度|状态|结构|情况))?(?:[，,。！？? ]|$)"
    # A request for status, not a subject beginning with the same word.
    r"|(?:现在|上次|上个|这次|刚才)?(?:进度(?=到|怎样|怎么样|如何|呢|多少|[\s，,。！？?：:]|$)"
    r"|做到哪|到哪一步|做完了?吗|完成了吗|还要多久|成功了吗)"
    r"|(?:下(?:一)?(?:步|阶段|个阶段)|接下来|现在)(?:该|是|要|我们|应该|还|可以|需|做|干|有)*"
    r"(?:什么|怎么|干嘛|做啥)|(?:验收通过|按推荐|继续做|继续吧|接着做|下一步呢)"
    r"|(?:测试|自检|验收|打包|部署|构建|运行|启动|重启|安装)(?:的)?(?:命令|脚本|通过了?吗|好了?吗)"
    r"|(?:不要|别|不用|能否|可以|能不能|能不|如何才能让你|可不可以)(?:你|再|帮我|给我|这么|那么|先|把|直接)*"
    r"(?:长[，,。！]|改|调整|缩写|重写|写个|打开|优化|输出|运行|生成|删除|部署|提交|翻译|打包)"
    r"|(?:what(?:'s| is) (?:the )?next(?: step)?[? .]*$|are you done\b|can you (?:run|open|edit|fix|deploy)\b))",
    re.I,
)
PROGRESS = re.compile(
    r"^(?:(?:已(?:经)?|我(?:已(?:经)?|刚|先)?|目前|现(?:在|已)|正(?:在)?|还在|接下来|下一步|稍后|马上|等我|刚刚)"
    r".{0,100}?(?:正在(?:核|分析|查|检查|处理|确认|整理|读取|对比|验证|拆|排查|汇总|准备|生成|写|测试)"
    r"|稍后(?:我|会|再|给|发|保留)|继续(?:核实|检查|整理|处理|验证|排查)|等(?:待|我)(?:确认|结果|回复|处理)"
    r"|还(?:在|要|需)(?:核|查|分析|确认|整理|检查)|下一步我|接下来我|马上(?:给|处理|回复)))"
    r"|^(?:我(?:先|将|会|来|正在)(?:帮你|把|查|核|读|检|继续|看|找|分析|提取|确认|对比|试|打开|从|按|整理|处理)"
    r"|(?:我|现)?已(?:经)?(?:为你|帮你|在.{0,80}?(?:项目|文件夹|目录)中?)?(?:创建|新建|写入|启动|提交|修改|保存|执行|收到|开始|完成操作)"
    r"|(?:正在|目前正在|还在)(?:为你|帮你)?(?:核|查询|检查|处理|分析|准备|整理|搜索|验证|读取|执行|生成|测试)|稍等|请稍候|处理中|(?:I(?:'m| am)|we(?:'re| are)) (?:still )?(?:checking|working|looking|reading|verifying)"
    r"|(?:let me|I(?:'ll| will)) (?:check|read|review|first|look|analy[sz]e))",
    re.I,
)
RESEARCH_INTRO = re.compile(
    r"^(?:我(?:想要?|希望|需要)|我想(?:进一步)?)(?=了解|知道|研究|调研|分析|对比|比较|弄清|搞清)"
)
SAMPLE = re.compile(
    r"^(?:\[|【)?(?:测试样例|测试材料|冒烟测试|虚构验收|示例任务|测试命令|虚构样例)(?:】|\]|[，。:：\s]|$)"
)

_AGENT_MAIL = re.compile(
    r"(?im)^[ \t]*(?:(?:[─━-]+\s*)?from:\s*orca_session_id:|\[agent mail\."
    r"|\[reply:\s*orca orchestration\b|orca orchestration (?:reply|send|handoff|status)\b)"
)


def agent_mail(text: str) -> bool:
    return bool(_AGENT_MAIL.search(unicodedata.normalize("NFKC", text)))


# A missing execution target, a request for an attachment or a go-ahead is
# coordination. Don't reject research solely because it mentions an operation,
# a screenshot or a service, or just because it ends in a question mark.
_ACTION = (
    r"(?:配置|设置|启动|重启|打开|部署|处理|上传|修改|改|检查|发送|发到|发给|导出|保存|"
    r"切换|安装|连接|核对|打包|同步|更新|绑定|删除|运行|下载|排查|调试|验证|导入)"
)
_CLARIFICATION = re.compile(
    r"^(?:请问?|麻烦)?[你您]?\s*"
    r"(?:(?:[你您](?:刚才)?(?:说的|指的|是指|是在问|想问的)|(?:[你您]?(?:是要|希望|想要?|需要|要)"
    rf"(?:我|帮[你您])?(?:先|现在|直接|重新|再|继续)?(?:把.{{1,24}}?)?{_ACTION}))"
    r"(?:的?是|的|到|为|给)?哪(?:一)?(?:个|份|台|款|条|套|种|边|里|端|张|位|本)"
    r"|(?:如果.{0,32}?[，,]\s*)?(?:也?可以|能否|可不可以|麻烦)?(?:直接)?"
    r"(?:告诉我|给我|提供|补充|发给我|发来|发张?|上传|把).{0,24}?"
    r"(?:截图|应用名|工具名|服务名|文件名|报错信息|错误提示|具体路径|完整路径)"
    r"|(?:[你您]?(?:是否)?(?:还)?(?:希望|需要|要|要不要|想让)我|我(?:可以|能否|要不要))"
    rf"(?:现在|直接|马上|先|再)?(?:继续|开始|执行|{_ACTION})"
    rf"|[你您](?:要|想|希望)(?:我|直接|先)?{_ACTION}.{{0,16}}?还是(?:先|直接|等)"
    rf"|我已(?:经)?.{{0,36}}?{_ACTION}.{{0,20}}?[，,]\s*还?(?:要|需要)我)"
)
_EXPLANATION = re.compile(
    r"为什么|为何|怎么|怎样|如何|区别|差异|优缺点|有何|是什么|哪些|多少|多久|影响|更适合|原因|原理|风险"
)


def coordination(text: str) -> bool:
    """Recognize a clarification alone. A substantive reply may contain a follow-up."""
    if len(text) > 360:
        return False
    parts = [p.strip(" \r\t>*#-") for p in re.split(r"[？?。！!\n；;]+", text) if p.strip()]
    return bool(parts) and all(_CLARIFICATION.match(p) and not _EXPLANATION.search(p) for p in parts)


def envelope(text: str) -> bool:
    return bool(ENVELOPE.search(unicodedata.normalize("NFKC", text)))


def administrative(text: str) -> bool:
    value = text.strip(" \n\t>*#-")
    return bool(CONTROL.search(value) or SAMPLE.search(value))


def interim(text: str) -> bool:
    # A real answer after an introductory update may stand alone in a later
    # paragraph. Never cut away qualifications or pick the last of two answers.
    head = text.strip(" \n\t>*#-")[:240]
    return bool(
        PROGRESS.search(head.replace("**", ""))
        and not re.search(r"(?:^|\n)\s*(?:#+\s*)?(?:结论|最终结果|研究发现|核实结果)[：:]", text)
    )


def noise(text: str) -> bool:
    return envelope(text) or administrative(text) or interim(text)


# These predicates are for read-time selection. Existing collection checkpoints
# count filtered turns, so changing their parser in place could skip later rows.
_OPERATION_QUESTION = re.compile(
    r"^[^，,。？！?!；;]{1,36}(?:时|前|之后|以后|后|期间|过程中)[，, ]*"
    r"[^，,。？！?!；;]{0,24}(?:如何|怎样|怎么|为何|为什么|是否|有何|有什么)"
    r"(?!样了?[吗呢]?[?？。]?$).+"
)
_WORK_PREFIX = re.compile(
    r"^(?:(?:请问|请[您你]?|麻烦[您你]?|[你您]?(?:能否|可不可以|能不能|可以)|"
    r"帮我|给我|确认一下|确认下|现在|目前|你这边|先|再)[，, ]*){1,5}"
)
_WORK_TARGET = re.compile(
    rf"(?:(?:[你您]?(?:是想|想要?|是要|要|希望|需要)?(?:我|让我|帮[你您])?"
    rf"(?:先|直接|现在|继续|重新|再)?{_ACTION}(?:的?是|的|到|为|给)?)"
    r"|(?:[你您]?(?:指的|说的|想问的|用的)?是))"
    r"哪(?:一)?(?:个|份|台|款|套|条|张|项|边|里|端)(?:具体的?)?[^，,。？！?!；;]{0,18}"
    r"|(?:如果(?:方便|可以)(?:的话)?[,， ]*)?(?:方便|可以|能否|能不能|能|可否|可不可以)?"
    r"(?:直接|顺便|再)?(?:把|给|发|给我|发我|提供|补充|发给我|上传)(?:看一下|看看|看下)?"
    r"(?:一下|一张|个|张|份|一份|一下你的)?"
    r"(?:应用名|服务名|软件名|工具名|文件名|报错(?:信息|截图)|错误提示|截图|屏幕截图|具体路径)"
    r"(?:发给我|给我|我看看|或者发张截图|或发截图)?"
    r"|如果[^，,。？！?!；;]{1,32}[，, ]请(?:直接)?(?:告诉我|提供|发给我)(?:应用名|服务名|截图)(?:或发截图)?"
    r"|(?:继续|接着)(?:在.{1,12}分支)?(?:补齐|实现|修复|修改|完善).{1,24}"
    r"[，, ]并?(?:完成|重跑|跑完|执行)(?:全部|完整)?(?:回归|单元|集成)(?:检查|测试)"
    r"|(?:告诉我|说一下)[你您]?(?:是)?(?:用的?是?|使用的?是?)?(?:哪一?个|什么)(?:应用|服务|软件|工具)"
)
_WORK_CONTROL = re.compile(
    r"(?:[你您]?(?:是想|是要|想|希望|要|需要)?我?(?:是否|还)?(?:需要|要不要|能否|可以)?我?"
    r"(?:现在|直接|先|再|马上)?(?:接着做|继续(?:做|处理|验证|检查)?|开始(?:执行|处理)?))"
    rf"|(?:是要|要|想|希望)?(?:我|直接|先)?{_ACTION}.{{0,14}}?[，, ]*还是(?:直接|先).{{1,16}}"
    r"|[你您](?:希望|想让|要)我(?:怎么|如何)处理.{1,24}[，, ].{0,16}还是.{1,16}"
    r"|(?:刚才|之前|上次|这次|当前|上一步)?的?(?:这|那)?(?:个|项|条|次|份)?"
    r"(?:改动|修改|功能|项目|原型|版本|任务|文件|测试|用例|构建|工作|版|页面)?"
    r"(?:已经|现在|是否|还|都){0,3}(?:做完|修好|做好|完成|跑完|跑通|结束|提交|改好|打包好|通过|测完|更新好)"
    r"|(?:这(?:个|次)?(?:功能|任务|项目|修改)?)?(?:现在|目前)?(?:进展|进度)(?:如何|怎么样|到哪一步)"
    r"|(?:看下|看看|看一下)?(?:这个|当前|之前的)?(?:功能|任务|项目)(?:实现|开发|完成|做)到什么程度"
    r"|(?:核对|确认|检查|复核)(?:一下)?(?:这条|这次|当前的?)?(?:修改|任务|改动|测试|修复)是否(?:已|已经)?(?:完成|通过|提交|应用)"
    r"|(?:复核|检查|同步|汇报|更新|查看|核对)(?:一下|下)?(?:项目|任务|开发|工作)?进度"
    r"|将(?:最新)?进度同步给我"
    r"|(?:重跑|重试|重新跑|再跑|跑)(?:一下)?(?:刚才|之前|上次)?(?:失败的?)?(?:用例|测试|构建)(?:[，, ](?:看看|看下|确认).{1,24})?"
    r"|(?:在.{1,12}环境)?(?:复测|重新测试|重新验证)(?:一下)?[，, ](?:看看|看下|确认)(?:是否|有没有).{1,24}"
)
_WORK_ANALYSIS = re.compile(
    r"更快|更慢|更好|更高|更低|适合|避免|降低|减少|防止|不同|对比|比较|提高|推荐|才能|安全性|性能|成本|效率"
)
_WORK_ACK = re.compile(
    r"(?:(?:任务|操作|测试|文件|修改)?(?:已经|已)?(?:完成|处理完|执行完|执行|通过|提交|保存|修好|改好|搞定|做完)|done)"
    r"(?:了|啦)?(?:[。！!.\n]+|$)",
    re.I,
)


def operation_question(text: str) -> bool:
    """An action can be the condition in a genuine technical question."""
    return bool(
        _OPERATION_QUESTION.match(text) and not re.search(r"帮我|给我|替我|告诉我|通知我", text)
    )


def work_request(text: str) -> bool:
    """Require every sentence to be coordination, not a request with substantive analysis."""
    if not text or len(text) > 400:
        return False
    parts = [p.strip(" \r\t>*#-") for p in re.split(r"[？?。！!\n；;]+", text) if p.strip()]
    for part in parts:
        clean = _WORK_PREFIX.sub("", part)
        clean = re.sub(r"了?[吗么呢呀啊]?$", "", clean)
        if _WORK_CONTROL.fullmatch(clean):
            continue
        if _EXPLANATION.search(clean) or _WORK_ANALYSIS.search(clean):
            return False
        if _CLARIFICATION.match(part) or _WORK_TARGET.fullmatch(clean):
            continue
        return False
    return bool(parts)


def after_acknowledgment(text: str) -> str:
    """Check what follows a bare receipt without changing the stored answer."""
    while receipt := _WORK_ACK.match(text):
        text = text[receipt.end() :].lstrip()
    return text
