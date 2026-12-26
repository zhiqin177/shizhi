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
