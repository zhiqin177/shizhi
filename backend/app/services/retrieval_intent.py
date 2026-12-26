"""Local, deterministic query analysis. No collection, reader history or model access.

Every group costs a mandatory match. Emit one per distinct requested meaning, never
one per character window or per possible interpretation. Alternatives are retrieval
clues, not claims about the source. Unknown content stays literal.
"""

import re
from dataclasses import replace

from app.services import retrieval_dates
from app.services.retrieval_forms import status_question
from app.services.retrieval_speech import request_body
from app.services.retrieval_terms import NUMBER_PATTERN as _NUMBER
from app.services.retrieval_terms import UNIT_PATTERN as _UNIT
from app.services.retrieval_types import Intent, Plan

# Terms in a row can retrieve one another. Keep associated concepts (price and
# budget, a measurement and a forecast, an upload and a download) in separate rows.
_RENEW = ("续费", "续订", "续期")
_RENEWED = tuple(marker + verb for marker in ("已", "已经") for verb in _RENEW) + (
    "续费成功",
    "续订成功",
    "续期成功",
    "续了费",
)
_NOT_RENEWED = tuple(marker + verb for marker in ("未", "没", "没有", "不") for verb in _RENEW)
# A fee status is not an amount. Opposite status words are alternatives only
# for a yes/no question, never synonyms of a price, a trial or an edition.
_FEE_STATUS = ("免费", "收费", "付费")
_FEE_NEGATED = tuple(
    prefix + term for prefix in ("不", "不是", "并非", "不再", "没有") for term in _FEE_STATUS
)
_FEE_NOT_REQUIRED = tuple(
    prefix + term for prefix in ("无需", "无须", "不用", "不必", "不需要") for term in ("收费", "付费")
)
_FEE_WORDS = (
    *_FEE_STATUS,
    *_FEE_NEGATED,
    *_FEE_NOT_REQUIRED,
    "非免费",
    "免费使用",
    "免费开放",
)
_FEE_PREFIX = r"(?:是否|是不是|会不会|需不需要|要不要|用不用)还?(?:需要|必须|要|会)?"
_FEE_CHOICE = (
    r"(?:免费?不免费|收费?不收费|付费?不付费"
    r"|(?:免费|收费|付费)的?\s*(?:还是|或是|或者)\s*(?:免费|收费|付费))"
    r"(?=的?[吗么嘛呀啊呢]?(?:$|[\s?？，。,；;]))"
)
_MEANINGS = (
    ("检索增强生成", "retrieval augmented generation", "retrieval-augmented generation", "RAG"),
    ("大模型", "large model"),
    ("大语言模型", "大型语言模型", "large language model", "LLM"),
    ("自然语言处理", "natural language processing", "NLP"),
    ("光学字符识别", "文字识别", "光学文字识别", "OCR"),
    ("语音识别", "语音转文字", "语音转写", "语音转文本", "speech to text", "ASR"),
    ("转写", "转录", "transcription", "transcribe"),
    ("方言", "地方话", "地方语言", "土话", "家乡话", "乡音", "dialect"),
    (
        "说话人分离",
        "区分说话人",
        "说话人区分",
        "发言人分离",
        "多人分轨",
        "分轨录音",
        "speaker diarization",
    ),
    ("向量嵌入", "嵌入向量", "文本向量化", "embedding", "embeddings"),
    ("重排序", "重新排序", "重排", "reranking", "rerank"),
    ("关键词", "关键字", "keyword", "keywords"),
    ("全文检索", "全文搜索", "full text search", "full-text search"),
    ("语义检索", "语义搜索", "semantic search"),
    ("检索", "搜索", "查找", "搜到", "搜出", "查到", "search", "retrieval"),
    ("知识库", "knowledge base"),
    ("数据库", "database"),
    ("上下文", "context"),
    ("提示词", "提示语", "prompt"),
    ("幻觉", "hallucination"),
    ("准确率", "正确率", "accuracy"),
    ("召回率", "查全率", "recall rate"),
    ("精确率", "查准率", "precision"),
    ("缓存", "cache", "caching"),
    ("首字延迟", "首字时延", "首字耗时", "首字等待时间", "首字响应时间", "TTFT", "time to first token"),
    ("响应时间", "响应时长", "响应耗时", "response time"),
    ("延迟", "时延", "延时", "latency"),
    ("耗时", "用时", "所需时间", "花费时间", "耗费时间", "等待时间", "duration"),
    ("速度", "快慢", "速率", "speed"),
    ("接口", "API"),
    ("请求", "request", "requests"),
    ("吞吐量", "吞吐率", "throughput"),
    ("并发", "同时使用", "同时访问", "concurrency", "concurrent"),
    ("内存", "运行内存", "RAM", "memory"),
    ("占用", "占了", "使用量", "用量", "占用量", "usage"),
    ("带宽", "bandwidth"),
    ("功耗", "耗电功率", "power consumption"),
    ("耗电量", "用电量", "电能消耗", "度电"),
    ("费电", "耗电"),
    ("电费", "用电费用", "电力费用"),
    ("卡顿", "卡住", "响应变慢", "延迟增加", "响应时间增加", "时延增加", "延迟升高"),
    ("帧率", "每秒帧数", "FPS"),
    ("丢帧率", "掉帧率", "丢帧比例"),
    ("回放", "重播", "播放回放", "playback"),
    ("上升", "提升", "增加", "提高", "增长", "上涨", "涨到", "升至", "升到"),
    ("下降", "降低", "减少", "缩短", "减少到", "降至", "降到", "降为", "降了"),
    (
        "断网",
        "离线",
        "无网络",
        "没有网络",
        "没网络",
        "没网",
        "无网",
        "不联网",
        "网络中断",
        "网络断开",
        "断开网络",
        "offline",
    ),
    ("不需要联网", "无须联网", "无需联网", "不用联网", "不必联网", "不再需要联网"),
    ("联网", "连接网络", "上网", "online"),
    ("本机", "本地", "local"),
    ("设置", "配置", "settings"),
    ("索引", "index"),
    ("手机端", "移动端", "手机", "移动设备", "mobile"),
    ("电脑端", "桌面端", "桌面版", "电脑", "desktop"),
    ("网页端", "网页版", "Web端"),
    ("附件", "attachment", "attachments"),
    ("图片", "图像", "照片", "相片", "image", "images", "photo"),
    ("附件内容", "附件正文", "附件里的文字", "附件文本", "attachment content"),
    ("正文", "正文内容", "全文内容", "body text"),
    ("文件名", "文件名称", "filename", "file name"),
    (
        "断点续传",
        "断点恢复传输",
        "中断续传",
        "恢复传输",
        "继续传输",
        "续传",
        "断点续收",
        "resumable transfer",
    ),
    ("批量导入", "批量入库", "批量导入资料", "bulk import", "batch import"),
    ("导入", "import"),
    ("导出", "export"),
    ("上传", "上载", "传上去", "传上来", "upload"),
    ("下载", "download"),
    ("同步", "sync", "synchronization"),
    (
        "去重",
        "消除重复",
        "剔除重复",
        "删除重复",
        "消除副本",
        "清除重复项",
        "剔除副本",
        "deduplication",
        "dedup",
    ),
    ("备份", "backup"),
    ("回滚", "回退版本", "版本回退", "恢复旧版", "退回旧版", "切回上一版", "rollback"),
    (
        "撤权",
        "撤销权限",
        "撤销授权",
        "取消权限",
        "取消授权",
        "收回权限",
        "撤回授权",
        "撤回权限",
        "revoke access",
    ),
    ("引用", "引文", "原句出处", "引文出处", "出处", "citation", "citations"),
    (
        "改期",
        "改时间",
        "更改日期",
        "调整日期",
        "调整时间",
        "变更日期",
        "更改时间",
        "调整日程",
        "reschedule",
    ),
    ("延期", "推迟", "延后", "顺延", "postpone"),
    ("重启", "重新启动", "重开", "restart", "reboot"),
    ("保留", "留下", "retain"),
    ("留存", "retention"),
    ("超时", "timeout"),
    ("重试", "再试", "再试一次", "重新尝试", "retry", "retries"),
    ("失败", "不成功", "failed", "failure"),
    ("开启", "启用", "开了", "打开了", "enabled"),
    ("启动", "启动过程", "start up", "startup"),
    ("身份验证", "身份认证", "验证身份", "authentication"),
    ("登录", "登入", "login", "log in", "sign in"),
    ("权限", "访问权限", "permission", "permissions"),
    ("授权", "authorization"),
    ("校验", "验证", "verify", "verification"),
    ("加密", "encryption"),
    ("隐私", "privacy"),
    ("访问令牌", "授权令牌", "access token"),
    ("刷新令牌", "refresh token"),
    ("词元", "分词单位", "文本 token"),
    ("账号", "帐号", "账户", "account"),
    ("新手", "初学者", "新人", "新用户", "新客", "beginner"),
    ("首次", "第一次", "头一次", "初次"),
    ("用户访谈", "用户访谈法", "用户面谈", "user interview", "user interviews"),
    ("用户调研", "用户研究", "user research"),
    ("竞品分析", "竞对分析", "竞争产品分析", "对手产品分析", "竞争对手分析", "competitive analysis"),
    ("实验室", "实验中心", "laboratory", "lab"),
    ("实验", "试验", "experiment"),
    ("需求文档", "产品需求文档", "PRD"),
    ("最小可行产品", "最小可用产品", "MVP"),
    ("新手引导", "新手指引", "新用户引导", "新手教程", "onboarding"),
    ("可用性测试", "易用性测试", "usability testing"),
    ("分组对照实验", "AB测试", "A/B测试", "AB实验", "A/B实验", "A/B test", "A/B testing"),
    ("留存率", "留存比例", "retention rate"),
    ("次日", "第二天", "翌日", "次天"),
    ("流失率", "用户流失率", "churn rate"),
    ("转化率", "转化比例", "conversion rate"),
    ("点击率", "点击比例", "CTR", "click-through rate"),
    ("日活", "日活跃用户", "DAU"),
    ("月活", "月活跃用户", "MAU"),
    ("获客成本", "用户获取成本", "CAC", "customer acquisition cost"),
    ("投资回报率", "投资收益率", "ROI", "return on investment"),
    ("截止时间", "截止日期", "期限", "截止日", "最后期限", "deadline"),
    ("会议", "会谈", "meeting"),
    ("查重", "重复检测", "检测重复"),
    ("记录", "记录项", "record", "records"),
    ("预算", "budget"),
    (
        "费用",
        "花费",
        "开销",
        "价钱",
        "价格",
        "金额",
        "售价",
        "多少钱",
        "怎么收费",
        "如何收费",
        "收费标准",
        "pricing",
        "price",
    ),
    ("成本", "cost"),
    ("月费", "月度费用", "每月费用"),
    ("每月", "按月", "月度", "monthly"),
    ("连续", "连着", "不间断", "连续不断"),
    _NOT_RENEWED,
    _RENEWED,
    _RENEW,
    ("免费", "零费用", "不收费", "免费使用", "免收费", "免费开放", "free of charge"),
    ("退款", "退钱", "退费", "退回款项", "refund"),
    ("退货", "退回商品", "商品退回", "退回货物", "寄回来", "寄回去", "退了货"),
    ("到账", "入账", "到账时间", "到账时限", "入账时间", "到账日期", "收到款项"),
    ("审核", "审批", "审查", "审完", "审核完"),
    ("审核通过", "审批通过", "审核成功", "审核已通过"),
    ("工作日", "工作天", "business days", "business day"),
    ("顾客", "买家", "购买者", "买方", "客户"),
    ("下单", "下了单", "提交订单", "下订单", "订单提交"),
    ("收货", "签收", "收到货", "拿到货", "到货", "送到", "送达"),
    ("测量", "测出来", "测算", "测得", "测出的", "measurement"),
    ("配送", "送货", "派送"),
    ("运费", "邮费", "配送费", "shipping fee"),
    ("库存", "存货", "inventory"),
    ("付款", "支付", "付钱", "payment"),
    ("售后", "售后服务", "售后支持"),
    ("预约", "预约登记", "booking"),
    ("取消订单", "撤销订单", "取消下单", "订单取消", "cancel order"),
)
# Split otherwise unhandled neighbouring nouns at known boundaries without
# assigning them any new meaning. The original unknown spans remain required.
_TOPICS = (
    "服务 客户端 应用 文件 数据 系统 产品 用户 访谈 商户 报告 日期 上线 运营 设备 页面 "
    "视频 音频 订单 存储 空间 商家 模型 加载 网络 测试 功能 申请 提交 处理 受理 取消 确认 "
    "重新联网 恢复网络 接收 收取 同一版本 "
    "发货 寄送 听懂 听得懂 听明白 听得明白 文字 文本 提取出来 提取 抽取 复制出来 抄下来 抄出来 截图 扫描件 "
    "功率 待机 即时 消息 首字 每小时 每分钟 每天 每周 每年 字符 识别 "
    "免费版 收费版 付费版 免费试用 付费率 付费用户 付费意愿 收费站"
).split()
_ALIASES = {word.casefold(): row for row in _MEANINGS for word in row}


def _alternatives(word: str, context: str) -> tuple[str, ...]:
    """Resolve a homonym only if the current question gives one unopposed sense."""
    key = word.casefold()
    choices = _ALIASES.get(key, ())
    if key in ("token", "tokens", "令牌", "词元"):
        auth = bool(re.search(r"登录|授权|认证|校验|验证|鉴权|过期|access|refresh|login|auth", context))
        text = bool(re.search(r"分词|上下文|词表|输入长度|模型|计费|llm|context", context))
        if auth and not text and key != "词元":
            choices = ("令牌", "token", "tokens")
        elif text and not auth and key != "令牌":
            choices = ("词元", "分词单位", "token", "tokens")
    elif key in ("搜", "查"):
        choices = _ALIASES["检索"]
    elif key in (
        "提取",
        "提取出来",
        "抽取",
        "文字",
        "文本",
        "字",
        "字符",
        "抄下来",
        "抄出来",
        "复制出来",
        "识别",
    ) and _image_text(context):
        choices = _ALIASES["ocr"]
    elif key in _ALIASES["用电量"]:
        choices += ("千瓦时", "kWh", "Wh")
    elif key in ("耗电", "费电"):
        # A qualitative "power hungry?" may refer to power. Consumption over
        # a specified period is an energy quantity. The bare substring 耗电
        # would also admit 耗电功率, so require an energy noun or unit.
        if _HAS_PERIOD.search(context):
            return (*_ALIASES["耗电量"], "千瓦时", "kWh", "Wh")
        choices = _ALIASES["功耗"]
    elif key in _ALIASES["联网"] and _ASKS_REQUIREMENT.search(context):
        choices += _ALIASES["无需联网"]
    elif key in _ALIASES["延迟"] and re.search(r"请求|接口|服务|网络|加载|api", context):
        choices += _ALIASES["响应时间"]
    elif key in _ALIASES["响应时间"]:
        choices += _ALIASES["延迟"]
    elif key in _ALIASES["耗时"] and (
        re.search(r"接口|请求|缓存|加载|响应|延迟|服务", context)
        or re.search(_ACTIONS["cache"][0], context)
    ):
        choices += _ALIASES["响应时间"] + _ALIASES["延迟"]
    elif key == "慢" and re.search(r"检索|搜索|加载|响应|服务|请求|接口", context):
        choices = ("慢", "卡顿", "延迟", "时延", "延时")
    elif key in ("听懂", "听得懂", "听明白", "听得明白") and any(
        term in context for term in _ALIASES["方言"]
    ):
        choices = ("识别", "转写", "听懂", "听得懂")
    elif key in _ALIASES["退货"] and re.search("钱|退款|款项|到账", context):
        choices += _ALIASES["退款"]
    elif key in _ALIASES["延期"] and re.search(r"截止|期限|日期|时间|哪天|何时", context):
        # A date-change record may contain a new date without saying how far
        # in either direction it moved. Retrieval alone cannot prove a delay.
        choices += _ALIASES["改期"]
    elif key in _ALIASES["截止日"] and re.search(r"延期|推迟|顺延|改期|改时间|延后", context):
        choices += ("日期", "时间")
    return (word, *(other for other in choices if other.casefold() != key))


def _image_text(context):
    return (
        re.search("图片|图像|照片|相片|扫描件|截图", context)
        and re.search("字|文本", context)
        and re.search("提取|抽取|抄下|抄出|复制出|摘录|识别", context)
    )


# Preserve the original spelling (including unit case and signs). Word boundaries
# in mixed Chinese/ASCII cannot use \b. A model suffix belongs to the same literal.
_ASCII = r"A-Za-z0-9_"
_CONTINUES = rf"[{_ASCII}]|[.+/-][{_ASCII}]|\+\+|#"
_VERSION = (
    r"(?:[vV]\d+(?:\.\d+)*|\d+(?:\.\d+)+)(?:[a-zA-Z]+\d*)?(?:[-+][a-zA-Z0-9]+(?:[.+-][a-zA-Z0-9]+)*)?"
)
_LITERAL = re.compile(
    rf"(?<![{_ASCII}])(?:"
    rf"\d{{4}}(?:年\d{{1,2}}月(?:\d{{1,2}}日)?|[-/]\d{{1,2}}[-/]\d{{1,2}})"
    rf"|{_NUMBER}[^\S\r\n]*(?-i:{_UNIT})"
    rf"|{_VERSION}"
    rf"|{_NUMBER}"
    rf"|[a-zA-Z0-9_]+(?:[.+#/_-][a-zA-Z0-9_]+)*(?:\+\+|#)?"
    rf")(?![{_ASCII}])"
)
_MEASURE = re.compile(rf"{_NUMBER}\s*(?![%‰倍])(?:{_UNIT})")
_QUOTED = re.compile(r"""《([^》]+)》|「([^」]+)」|“([^”]+)”|"([^"]+)"|‘([^’]+)’|'([^']+)'""")
_LOWER_ASCII = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

# Recognise a duration as a single constraint. Calendar months (二月) and
# ordinals (第二个月) are not interchangeable with an elapsed interval.
_COUNT = "零〇一二三四五六七八九十百千万两俩"
_PERIOD = (
    rf"(?<![第{_COUNT}])(?:(?:[{_COUNT}]+个?)?半(?:小时|分钟|天|周|个月)"
    rf"|[{_COUNT}]+(?:个?小时|分钟|秒钟?|天|周|个?星期|个月)|[俩两]月)"
)
_HAS_PERIOD = re.compile(rf"{_PERIOD}|(?:每|\d+\s*)(?:小时|分钟|天|日|周|个月|月)")
_RATE = re.compile(r"耗电|用电|费电|度电|多少电|电量|电费|费用|价格|多少钱|收费")
_ASKS_TIME = re.compile(
    r"多久|多长时间|几(?:毫秒|秒|分钟|小时|天|个工作日)|何时|什么时候|耗时|时长|延迟|时延|时间"
)
_ASKS_REQUIREMENT = re.compile(
    r"需不需要|用不用|要不要|(?:是否|能否)(?:需要|必须)|(?:需要|必须)[^，。？?]*[吗么?？]"
)


def _duration_terms(term: str, context: str) -> tuple[str, ...]:
    count = term.rstrip("个月小时分钟秒天周星期")
    unit = term[len(count) :].removeprefix("个")
    if count not in ("俩", "两", "二") and (len(count) > 1 or count not in "一三四五六七八九"):
        return (term,)
    number = 2 if count in ("俩", "两", "二") else "零一二三四五六七八九".index(count)
    spellings = ("两", "二", "2") if number == 2 else (count, str(number))
    units = ("个月",) if unit == "月" else (unit, "个" + unit) if unit in ("小时", "星期") else (unit,)
    choices = [term, *(n + u for n in spellings for u in units)]
    if number == 2 and unit == "月":
        choices += ["俩月", "两月"]
    if (
        number == 1
        and _RATE.search(context)
        and not re.search("连续|之后|以后|至少|超过|满|连着", context)
    ):
        choices.append("每" + unit)
    return tuple(dict.fromkeys(choices))


def _entities(query: str, anchors: tuple[str, ...]):
    """Return only explicitly named entities. Prefer a whole name over its prefix."""
    spans = [(m.start(), m.end(), m[m.lastindex].strip()) for m in _QUOTED.finditer(query)]
    lowered = query.translate(_LOWER_ASCII)
    for name in anchors:
        name = name.strip().translate(_LOWER_ASCII)
        if not name or len(name) > len(query):
            continue
        # Keep the query's spelling and offsets; no dynamic regex cache of personal names.
        start = 0
        while (start := lowered.find(name, start)) >= 0:
            end = start + len(name)
            left = start and name[0].isascii() and re.match(r"[\w+-]", query[start - 1], re.ASCII)
            right = name[-1].isascii() and re.match(_CONTINUES, query[end:])
            if not left and not right:
                spans.append((start, end, query[start:end]))
            start = end
    cursor = 0
    for start, end, name in sorted(spans, key=lambda part: (part[0], -part[1])):
        if name and start >= cursor:
            yield start, end, name
            cursor = end


_EDITION = r"第\s*(?:[零〇一二三四五六七八九十百千万两]+|\d{1,7}|[Nn几])\s*版本?"
_HISTORY = (
    _EDITION
    + r"|查历史|历史版本|版本历史|历史记录|旧版本?|旧稿|上一版|初版|修订前|修改前|更正前|改动前|最初|原先|当时|曾经|上次|之前|以前|此前|过去查过|回顾|回溯|历史"
)
_OUTLINE = r"提纲|大纲|纲要|目录|章节结构|写作框架|报告框架|模板|模版|范本|样板|问卷|提问清单|问题清单|访谈题|问题列表|访谈指南"
_DECISION = r"决策|决定|核定的|确定的|拍板|敲定|定下|定了|定的|定稿|采纳|选定|最终选|最终用|是否确定|已确认|确认过|达成一致"
_METHOD = r"(?:如何|怎样|怎么)(?:做|用|办|写|操作|实现|解决|搭建|弄|才能|排查|处理|进行)?|做法|方法|步骤|操作流程|操作指南|教程|指南|攻略|流程"
_FACT = r"事实|结论|实测|测评|评测|测试结果|结果|数据表明|证据|依据|原句|定义|含义|何为|是什么意思|是什么|什么是|指什么|什么|意义|原因|为什么|为何|多少|多大|多久|何时|哪天|什么时候|是否|支持吗|能否|可否|能不能|可不可以|有没有|是不是|怎么样|支不支持|吗|[?？]|(?:(?<=费)|(?<=费的))[么嘛](?=[?？\s]|$)"
_EXCLUDED_FORMAT = re.compile(
    rf"(?:不要看?|不看|别给我?|不需要|不用给|排除|而非|而不是|不是)\s*"
    rf"(?:{_OUTLINE}|实测|事实|结论|测试结果|证据|方法|教程|步骤|指南|流程)"
)

# A composition can denote a single operation. Its arguments still need separate
# matches when they name a project, model, version, quoted object or measurement.
# Restricted action verbs and object classes avoid, for example, turning every
# occurrence of "恢复" into a rollback or every use of "重复" into deduplication.
_QUESTION = (
    r"(?:怎样|如何|怎么|能不能|可否|能否|是否|可以|能|还|才能|再|要|就|从哪里|自动|才|会|的|把|将|\s)*"
)
_PEOPLE = r"(?:多|不同|几|两|[三四五六七八九])(?:位|名|个)?(?:人|发言者|发言人|说话人|讲者|说话者)"
_VOICE = rf"(?:{_PEOPLE}的?)?(?:人声|声音|语音|发言|讲话|录音|音轨)"
_SEPARATE = r"(?:分开|分离|区分|分辨|分轨|分清|区别|分别)(?:出来|开|来)?(?:记录|录制|录|记|转写|标记)?"
_DUPLICATE = r"(?:一样|相同|重复|多余)的?(?:记录|条目|文件|数据|副本|内容|资料|项)?"
_MONEY = r"(?:钱|费用|款项|款|货款)"
_ACTIONS = {
    "fee_question": (_FEE_CHOICE, "免费"),
    "price": (r"(?:收费|付费)(?:是|为)?多少(?:钱|元)?", "价格"),
    "renewal_question": (r"续[没不]续[费订期]", "续费"),
    "energy": (r"(?:消耗|用掉?|耗费?|费)了?(?:多少|几)(?:度|千瓦时)?电(?!费)", "耗电量"),
    "first_output": (
        r"(?:(?:开始|首次|第一次)(?:出字|输出文字|生成文字|显示文字)"
        r"|(?:看到|显示|生成|输出|出现|吐出|等到|出)?(?:第一|首)个?\s*(?:字符|字|词元|token(?![a-z0-9])))"
        r"(?:的?(?:时延|耗时|等待时间|延迟|响应时间))?",
        "首字延迟",
    ),
    "parallel": (
        r"(?:(?:多|几)(?:个|位|名)?(?:用户|人|客户)|大家)(?:同时|一起|一块|并发)(?:使用|用|访问|操作)?"
        r"|(?:同时|一起)(?:使用|访问|操作|用|(?=上传|下载|请求|登录))",
        "并发",
    ),
    "lag": (
        r"(?:会不会|会|是否|有点|变得)?(?:卡不卡|卡顿|变慢)|(?:会不会|会|是否)卡(?=吗|么|[？?]|$)",
        "卡顿",
    ),
    "copy_text": (r"(?:文字|文本|字)(?:给|都)?(?:抄|复制|摘录|提取)(?:下来|出来|出|下)", "文字识别"),
    "resume": (
        rf"(?:断了?网|断了?线|掉线|断开连接|联网中断|网络中断|传输中断|中断|重新联网|恢复网络)"
        rf"(?:以?后|了)?{_QUESTION}(?:接着|继续|恢复|续)(?:接收|收取|收|传输|传|上传|下载|发送|发|下)",
        "断点续传",
    ),
    "repeat": (
        rf"(?:重复|反复|多次|再次)(?:导入|入库|收取|上传|录入|添加|导回|提交|同步)"
        rf"|(?:删除|删掉|合并|剔除|去除|过滤|去掉){_DUPLICATE}"
        rf"|{_DUPLICATE}(?:去掉|删掉|删除|合并|只留一[份条])",
        "去重",
    ),
    "revoke": (
        r"(?:关掉|关闭|停用|禁用|移除|取消|撤掉|撤销|撤回|收回|解除)(?:了|对)?(?:访问|读取)?(?:权限|授权)",
        "撤权",
    ),
    "citation": (
        rf"(?:(?:改版|修订|改动|修改|更新|换版|更正)(?:以?后|了)?)?(?:摘记|标注|笔记|引文|摘录|划线|批注)"
        rf"{_QUESTION}(?:指向|跳转到|跳回|回到|定位到|对应)(?:哪[里儿]|哪一?段|何处|哪个位置|原文)?",
        "引用",
    ),
    "restore": (
        r"(?:恢复|还原|回到|退回|切回|回退|退到|切换回)(?:到|成)?"
        r"(?:旧版本?|先前|此前|之前|以前|原先|原来|上一个?版本?|上一版|前一版|老版本?)"
        r"(?:的?(?:版本|状态))?",
        "回滚",
    ),
    "speakers": (
        rf"(?:{_VOICE}|{_PEOPLE}){_QUESTION}{_SEPARATE}|{_SEPARATE}(?:{_VOICE}|{_PEOPLE})",
        "说话人分离",
    ),
    "cache": (
        r"(?:结果|内容|数据|文件)?(?:先|提前|临时|暂时)(?:保?存|储存)(?:起来|下来|到本地|一份)",
        "缓存",
    ),
    "refund": (
        rf"{_MONEY}(?:是?什么时候|何时|多久|几天|何时才)?{_QUESTION}(?:退回|退还|退给我|回来|打回|返还)(?:来|去|了)?"
        rf"|(?:退还|退回|退了|退给我){_MONEY}",
        "退款",
    ),
    "pay": (rf"{_MONEY}{_QUESTION}(?:付|交|支付)(?:好|掉|了)?", "支付"),
    "retention": (rf"(?<=日|天|户|客){_QUESTION}(?:再来|回来|再次使用|继续使用|留下来)", "留存"),
    "concurrent": (
        rf"同时{_QUESTION}(?:容纳|接待|支撑|处理|扛住?|支持|承载)(?:多少|几)[个位名]?(?:人|用户|请求|访问|会话)",
        "并发",
    ),
    "throughput": (
        rf"(?:每秒钟?|单位时间内?){_QUESTION}(?:处理|完成|接收|响应|发送)(?:多少|几)[个条次]?"
        r"(?:请求|消息|事务|任务|交易|调用)",
        "吞吐量",
    ),
    "speed": (r"(?:有多快|快不快|快了多少|快了几倍|慢不慢|速度如何|多快)", "速度"),
    "usage": (r"(?:占用?|用掉|消耗)(?:了)?(?:多少|多大)(?=内存|空间|存储|带宽|流量|资源)", "占用"),
    "attachment": (r"附件(?:里|内|上|中)(?:面)?的?(?:内容|文字|文本|字)", "附件内容"),
    "identity": (rf"身份{_QUESTION}(?:核实|确认|验证|认证|核验)", "身份验证"),
}
_ACTION_PATTERN = "|".join(f"(?P<{name}>{pattern})" for name, (pattern, _) in _ACTIONS.items())
# Infix negatives relate to the whole action. Do not retrieve the affirmative
# action alone, or conflate the failure of one operation with another nearby.
_FAILURES = {
    "导不出": "导出",
    "导不进": "导入",
    "传不上": "上传",
    "下不来": "下载",
    "登不上": "登录",
    "打不开": "打开",
    "连不上": "连接",
    "搜不到": "搜索",
    "查不到": "查找",
    "存不了": "保存",
    "付不了": "支付",
}
_FAILURE = "(?:" + "|".join(_FAILURES) + ")(?:来|去)?"


def _action_terms(action: str, term: str) -> tuple[str, ...]:
    if action == "failure":
        verb = next(verb for stem, verb in _FAILURES.items() if term.startswith(stem))
        return term, verb + "失败", "无法" + verb, "不能" + verb, verb + "不成功"
    choices = _ALIASES[_ACTIONS[action][1]]
    if action == "first_output" and re.fullmatch(
        r"(?:首|第一)个?\s*(?:字|字符|词元|token)", term, re.I
    ):
        # The request asks how long it took, not which character appeared.
        return choices
    if action == "speed":
        choices += _ALIASES["耗时"] + _ALIASES["响应时间"] + _ALIASES["延迟"]
    if action == "energy":
        choices += ("千瓦时", "kWh", "Wh")
    if action == "renewal_question":
        choices += _RENEWED + _NOT_RENEWED
    if action == "fee_question":
        choices += _FEE_WORDS
    return tuple(dict.fromkeys((term, *choices)))


def _is_open(term: str, before: str, after: str) -> bool:
    if re.search(r"哪一?[款台种个家位]|哪些|什么条件|什么情况|为什么|为何", before):
        return False
    if term in _FEE_WORDS:
        if re.search(r"只看|只找|只要|筛选|要求|限定|仅限|什么时候|何时|多久|如何|怎么|怎样", before):
            return False
        if re.search(r"(?:支持|允许|已经|已|未|能否|可否)\s*$", before):
            return False
        # A following quantity, user class or action can make this a condition
        # of a different question ("付费后能导出吗"), not the question itself.
        return bool(
            re.match(r"\s*[的了]?\s*[吗么嘛?？]", after)
            or (
                re.search(_FEE_PREFIX + r"\s*$", before)
                and re.match(r"\s*[的了呢]?\s*(?:$|[，。,；;])", after)
            )
        )
    if term in _RENEW or term in _RENEWED:
        return bool(
            re.search(r"(?:是否|有没有|是不是|会不会|要不要|需不需要|能否)(?:自动|按时)?\s*$", before)
            or re.match(r"[过了]?\s*[吗么?？]", after)
        )
    if term not in _NEUTRAL or re.search(r"只看|只找|只要|筛选|要求|限定|仅限", before):
        return False
    return bool(
        re.search(r"(?:是否|可否|能否|怎么|如何|怎样|何时|多久|什么时候)\s*$", before)
        or re.match(r"\s*(?:什么|哪些|多少|多久|几[个次天]|多长时间|怎么|怎样|如何)", after)
        or (term == "需要" and re.match(r"\s*[+\-−]?\d", after))
        or re.match(r"[^，。！;；,]*[吗么?？]", after)
    )


def _intent(text: str) -> Intent:
    # Restoring an earlier state is a task, not a request to search obsolete text.
    text = re.sub(_ACTIONS["restore"][0], " ", text)
    if re.search(_HISTORY + r"|(?<![a-z])(?:history|previous|earlier|original version)(?![a-z])", text):
        return "history"
    if re.search(_OUTLINE + r"|(?<![a-z])(?:outline|template)s?(?![a-z])", text):
        return "outline"
    if re.search(_DECISION + r"|(?<![a-z])(?:decided?|decision|approved)(?![a-z])", text):
        return "decision"
    if re.search(_FEE_CHOICE, text) or re.search(
        r"会怎样|怎么样|表现如何|效果如何|情况如何|结果如何|如何了|怎么回事|怎么收费|怎么理解|多少钱|实测|结论|为何|为什么|哪里|哪一?[个份种款台]|有何|如何[?？]?$",
        text,
    ):
        return "fact"
    if re.search(_METHOD + r"|(?<![a-z])(?:how to|how do|how can|steps|guide|tutorial)(?![a-z])", text):
        return "method"
    if re.search(
        _FACT
        + r"|续[没不]续[费订期]|多长时间|几(?:秒|分钟|小时|天|度电)|会不会|需不需要|要不要|(?<![a-z])(?:what|why|when|which|results?|evidence|how much|how long)(?![a-z])",
        text,
    ):
        return "fact"
    return "lookup"


def _alias_pattern(key: str) -> str:
    left = rf"(?<![{_ASCII}])" if key[0].isascii() else ""
    right = rf"(?!{_CONTINUES})" if key[-1].isascii() else ""
    return left + re.escape(key) + right


_CONCEPT = "|".join(
    _alias_pattern(key)
    for key in sorted(dict.fromkeys((*_ALIASES, *_TOPICS, *_FEE_WORDS)), key=len, reverse=True)
)
_PREDICATE = (
    r"(?:只|仅)(?:能够|可以|允许|支持|兼容|开放|能|可|限)|"
    r"(?:尚未|暂未|不再|暂不|未|不|不能|无法|已经|已)?(?:支持|允许|兼容|开放|启用|受支持|需要|可以|能够|必须)"
    r"|(?:不|没有|尚未|未|没)(?:提供|包含|具备|开启|使用|可以|通过|收费|受理|批准|确认|完成|成功)"
    r"|无法|不能|不可|禁止|没有|无需|不"
)
_NEUTRAL = frozenset(("支持", "允许", "兼容", "开放", "启用", "受支持", "需要", "可以", "能够", "必须"))
_LABELS = frozenset(("实测", "测评", "评测", "测试结果", "原句", "证据"))
_STRUCTURE = (
    rf"{_FEE_PREFIX}(?=收费|付费|免费)|"
    r"(?:还会|会|得)(?=收费|付费|免费)|"
    r"支不支持|允不允许|兼不兼容|可不可用|要不要|会怎样|多长时间|"
    r"(?:能不能|可不可以|有没有|是不是|需不需要|用不用|会不会|行不行|好不好|是否|能否|可否)(?:支持|可以|够|能够|提到过?|允许|兼容|开放)?|"
    r"怎么样|怎么回事|什么时候|什么意思|是什么意思|为什么|指的是什么|有什么影响|有哪些|有什么|"
    r"(?:从|到)?(?:第?几|哪一?)(?:片|页|组|行|批|段|轮|项|条|个|次)|"
    r"哪一?[里儿天个项篇份种段款部台家]|几[份次个条天项篇]|多少[份次个条天项篇]|有何|可以吗|"
    r"(?:帮我|请|我想|麻烦)(?:查找|搜索|检索|找出?|查看|问问|知道|了解)(?:一下|下)?|"
    r"(?:这次|本次|还剩)(?=.{0,18}(?:多少|[几哪][条片个份次台名]))|只搜|只查|来个|在哪[里儿]?找|回看|打开(?=旧版|历史)|怎么理解|实际(?:使用|用|跑|测)?(?:下来|起来)?|运行起来|主要|表现|情况|"
    r"有多[高低远近长短大小]|买东西|如果|要是|假如|时候|[这那]一?[笔宗单条场项次件]|"
    rf"(?:运行|运转|开机|使用)(?=成本|费用|功耗|{_PERIOD}|\d+\s*小时)|开(?={_PERIOD})|东西(?=寄|退|送)|(?:要|得)付(?=多少)|"
    r"最后|得出|得等|还会|听说|当前|应该|哪些|一共|分别|各自|各(?=是?多少|为多少|有多少)|[两多几]家(?=实验室|机构|商家|公司)|"
    r"现在|目前|当前|最新的?|最近|最终|到底|具体|分别|请问|帮我|给我|告诉我|我想知道|我想看|"
    r"只想看|只看|只要|只找|想找|想看|想知道|想查|想了解|查一下|找一下|找找|找出|搜一下|看一下|看看|"
    r"有关|关于|相关的?|里面|原文中|原文里|相比|对比|比较|区别|差异|之间|情况下|条件下|之后|以后|"
    r"这[个份篇条项段种款]|那[个份篇条项段种款]|这两[个份篇条项段种款]|这里|那里|上述|前者|后者|还有|以及|或者|还是|其中|"
    r"的|把|(?<=[\u3400-\u9fffa-z0-9])(?:和|与)(?=[\u3400-\u9fffa-z0-9])|吗|呢|[？?，。；：、,;:!！()（）\s]+"
)
_SCAN = re.compile(
    rf"{_ACTION_PATTERN}|(?P<failure>{_FAILURE})|(?P<period>{_PERIOD})|(?P<milliseconds>(?:几|多少)毫秒)"
    rf"|(?P<meaning>(?!报告框架|写作框架|章节结构)(?:{_CONCEPT}|(?<=[能可以持否么])查))"
    rf"|(?P<literal>(?!一[份条](?:文|报|稿|资|材|记|信|合))[{_COUNT}]+(?:次(?!方)|份|片|条|个工作日|台|名用户|个人)|{_LITERAL.pattern})"
    rf"|(?P<syntax>{_STRUCTURE})|(?P<predicate>{_PREDICATE})"
    rf"|(?P<intent>{_HISTORY}|{_OUTLINE}|{_DECISION}|{_FACT}|{_METHOD})",
    re.IGNORECASE | re.ASCII,
)
_ENGLISH_SYNTAX = frozenset(
    "a an the to of for on is are was were be in with at by and or from about this that it "
    "what why when which where how can does do did i we you could please show find give me "
    "much long any support supports supported result results evidence outline template steps "
    "guide tutorial history previous earlier decided decision approved".split()
)
_FILLER = re.compile(
    r"(?>请|我|想|看|查|找|说说|解释一下|解释|一下|有关于|从|在|对|针对|用|把|让|要|是|能|还|可以|会|做|支持|"
    r"需要|约|第|已经|已|又|了|吧|呀|啊|时|中|里|下|上|后|前|有|为|再|说|版本|版|够|才|"
    r"项目|资料|它们?|该|原文|一个|一种|和|与|及|或|过|来|此|有多|提到过?|"
    r"各|得|开|省|花|到|等|占|那|这|没|多长|上面|刚才|这样|东西|能否|出来|你)+"
)
_PREFIX = re.compile(
    r"^(?:请(?:查阅|查看|查询|查)?|搜索一下|查询|查查|查下|找下|查看|查阅|查一查|解释一下|看看|找|查(?!重|准|全)|"
    r"搜(?!索|到|出)|关于|在(?!线)|针对)"
)
# Do not drop 能 from a name or noun when splitting the following question.
_OUTSIDE_NOUN = r"(?<![功性智技职节储动产本潜才全势光热电风水核可])(?<!太阳)"
_SUFFIX = re.compile(
    rf"(?:了|吧|呀|啊|时|里|之后|以后|还能?|是|的|一下|说过?|有多|{_OUTSIDE_NOUN}能|要|各|该)$"
)
# Only a quantifier governing a version/channel is a comparison. Keep a
# concrete label (including the word before 版) in the evidence request.
_ALL_VARIANTS = re.compile(
    r"(?:(?<![不非])(?:各[个种]?|所有|全部|每一?[个种]?|不同|[这那]些)(?:版本|渠道|型号)"
    r"|(?<![第上前后])(?:[这那])?(?:两|三|四|[2-9])个?(?:版本?|渠道|型号)(?:分别|各自|都))"
    r"(?!\s*(?:[吗么嘛]?[?？]?$|中?的?(?:某|一个|其中|任一)))"
)
_REFERRED = re.compile(
    r"[这那]一?[个款种](?:版本|产品|应用|系统|软件|功能|工具|渠道)|"
    r"(?:某一?个?|其中一?个?|(?<![第上前下后每])一个|该)(?:版本|渠道)|(?<!\w)它们?"
)
_MODAL = re.compile(
    rf"{_OUTSIDE_NOUN}(?<![不未没只仅])能(?!力|量|效|源|耗|见度|级|否|不能|够)"
    r"(?=[^，。；!?？]{1,64}(?:吗|么|嘛|[?？]))"
)
_FINAL_NO = re.compile(r"不(?=\s*[?？。]?\s*$)")
_FINAL_OK = re.compile(
    r"(?<![不运行执进发通步旅出银骑航并同可试实放流推现履施])行(?=吗\s*[?？。]?\s*$)"
)
_ACTION_START = re.compile(
    r"(?<=\w)(?=(?:领取|补领|开具|办理|携带|转移|转赠|转让|合并|更换|租用|兑换|归还|签署|打印)\w+)"
)


def _variant_scope(text: str) -> re.Match[str] | None:
    # A range after the action can be its object, e.g. 管理所有版本的设置.
    scope = _ALL_VARIANTS.search(text)
    if scope and not re.search(
        rf"{_OUTSIDE_NOUN}能(?!力|量|源|耗|效)|可以|支持|允许|兼容|管理|同步|保留",
        text[: scope.start()],
    ):
        return scope
    return None


def _open_questions(parts: list[str]) -> list[str]:
    # Protected titles and project names stay outside the rewritten text.
    # One placeholder preserves their position even in 可以「动作」不.
    if any("\x00" in part for part in parts):
        return parts
    text = "\x00".join(parts)
    if _FINAL_NO.search(text) and re.search(
        r"(?<![不未没只仅])可以[^，。！？?；]+不\s*[?？。]?\s*$", text
    ):
        text = _FINAL_NO.sub("吗", text)
    if not re.search(r"[吗么嘛?？]|能不能|能否|是否|可不可以|支不支持", text):
        return parts
    tail = _FINAL_OK.search(text)
    if not tail and not re.search(r"能|可以|可否|支持|允许|兼容|是否", text):
        return parts
    if tail:
        text = _FINAL_OK.sub(" ", text)
    if scope := _variant_scope(text):
        text = text[: scope.start()] + " " + text[scope.end() :]
    text = _REFERRED.sub(" ", text)
    text = re.sub(r"(?<![不未没只仅])可以(?=\s*\x00\s*吗)", " ", text)
    text = re.sub(
        r"(?<![不未没只仅])(?:都|均)(?=(?:不|未|只|仅)?(?:能|可以|支持|允许|禁止|无法))", " ", text
    )
    text = _MODAL.sub(" ", text)
    if tail and not re.search(r"不|没|只|仅|禁止|未|无法", text):
        text = re.sub(r"(?<=版)(?=[^本\s]\w+)", " ", text, count=1)
        text = _ACTION_START.sub(" ", text, count=1)
    return text.split("\x00")


def asks_all_variants(query: str) -> bool:
    """Quoted title words are not an instruction to compare editions."""
    return _variant_scope(_QUOTED.sub(" ", query)) is not None


_REFERENT = re.compile(
    r"它们?|[这那哪](?:两|一)?[篇份项条段款个种次]|前者|后者|上面|上述|刚才|上次|这里|那里|(?<![a-z])(?:it|this|that)(?![a-z])"
)


# A question can require two witnesses without either report naming both.
# Only rewrite unprotected scope words in an observation request. Coverage
# still sees Plan.query verbatim and checks the independent attributions.
_LAB = r"实验室|实验中心|检测中心|机构|研究所|研究院|公司"
_JOIN = r"\s*[、和与及跟]\s*"
_MEASUREMENT_SCOPE = re.compile(
    rf"(?P<before>{_LAB})甲{_JOIN}(?P=before)乙|"
    rf"甲(?P<after>方|{_LAB}){_JOIN}乙(?P=after)|"
    rf"甲乙(?={_LAB})|(?:甲乙)?(?:双方|两方|多方|两家)(?!面|案|向|式|法|版|项目)"
)
_READINGS = ("实测", "测量", "测得", "测出", "读数")
_OBSERVATION = re.compile(
    r"实测|测量|测得|测出|复测|检测|测试结果|读数(?!据|字)|(?:各|分别)(?:是|为|有)?多少"
)
_OTHER_ROLE = re.compile(
    r"合同|协议|条款|签订|签署|约定|共同|联合|协同|互相|彼此|"
    r"交付|采购|寄送|发送|接收|收货|发货|转给|转交|(?:[向给从至到]|交由)\s*(?:甲乙)?(?:双方|两方|多方|两家)"
)


def _measurement_scope(
    parts: list[str], context: str, intent: Intent
) -> tuple[str, tuple[str, ...]] | None:
    if (
        intent not in ("lookup", "fact")
        or not _OBSERVATION.search(context)
        or _OTHER_ROLE.search(context)
    ):
        return None
    matches = [(i, m) for i, part in enumerate(parts) for m in _MEASUREMENT_SCOPE.finditer(part)]
    if len(matches) != 1:
        return None
    i, match = matches[0]
    rest = parts[i][match.end() :]
    if rest.startswith("对") and not rest.startswith(("对比", "对照", "对方", "对象", "对话", "对应")):
        rest = rest[1:]
    rest = re.sub(r"^\s*(?:分别|各自)?独立(?=实测|测量)", " ", rest)
    parts[i] = parts[i][: match.start()] + " " + rest
    # Keep the measurement facet. A trailing 值 is not a separate search term.
    for j, part in enumerate(parts):
        part = re.sub(r"(?:实测|测量)值(?!得|班|日)", " 测量 ", part)
        parts[j] = re.sub(r"读数(?!据|字)|测出(?:来)?", r" \g<0> ", part)
    kind = match["before"] or match["after"]
    if kind == "方":
        return match[0], ("甲方", "乙方")
    if kind:
        return match[0], (f"{kind}甲", f"甲{kind}", f"{kind}乙", f"乙{kind}")
    return match[0], ("甲", "乙") if match[0].startswith("甲乙") else ()


def analyze(query: str, *, anchors: tuple[str, ...] = ()) -> Plan:
    """Plan a search only. A hint never supplies a missing subject or grants access."""
    names = tuple(_entities(query, anchors))
    parts = []
    cursor = 0
    for start, end, _ in names:
        parts.append(query[cursor:start])
        cursor = end
    parts.append(query[cursor:])
    parts[0] = request_body(parts[0])
    # A trailing demonstrative after a measured quantity points back to the
    # claim. Keep ambiguous rates, bare numbers and identifiers untouched.
    if tail := re.search(r"[那这][件个]事(?=[呢呀啊？?。\s]*$)", parts[-1]):
        head = parts[-1][: tail.start()].rstrip()
        if any(m.end() == len(head) and _MEASURE.fullmatch(m[0]) for m in _LITERAL.finditer(head)):
            parts[-1] = head + parts[-1][tail.end() :]
    referent = _REFERENT.search(" ".join(parts).casefold())
    parts = [_EXCLUDED_FORMAT.sub(" ", part) for part in _open_questions(parts)]
    context = " ".join(parts).casefold()
    words = set(query.split())
    intent = _intent(context)
    # Only remove the question suffix from the last unprotected fragment.
    # The full question stays on the plan for checking the field at ranking time.
    if status := status_question(parts[-1]):
        parts[-1] = parts[-1][: status.end("field")]
        intent = "fact"
    scope = _measurement_scope(parts, context, intent)
    groups: list[tuple[str, ...]] = []
    must: list[str] = []
    seen = set()
    predicate = ""

    def flush_predicate():
        nonlocal predicate
        if predicate:
            groups.append((predicate,))
            predicate = ""

    def add(term: str, *, hard: bool = False, action: str = ""):
        nonlocal predicate
        if not term:
            return
        if hard:
            flush_predicate()
            if term not in must:
                must.append(term)
            return
        choices = _alternatives(term, context)
        if scope and (term in _READINGS or term == "测出来"):
            choices = tuple(dict.fromkeys((term, *_READINGS)))
        elif action == "period":
            choices = _duration_terms(term, context)
        elif action == "milliseconds":
            choices = (term, "毫秒", "ms")
        elif action == "first_output" and not _ASKS_TIME.search(context):
            choices = (term,)
        elif action == "copy_text" and not _image_text(context):
            choices = (term,)
        elif action == "lag" and not re.search("并发|同时|一起|多人|卡顿|加载|响应|服务|网络", context):
            choices = (term,)
        elif action == "retention" and not re.search("用户|顾客|新手|新客|访客", context):
            choices = (term,)
        elif action and not predicate:
            choices = _action_terms(action, term)
        if predicate:
            choices = tuple(predicate + word for word in choices)
            predicate = ""
        key = frozenset(word.casefold() for word in choices)
        if key not in seen:
            seen.add(key)
            groups.append(choices)

    def fragment(s: str):
        word = s.strip()
        if not word or _FILLER.fullmatch(word):
            return
        if word != "搜":
            word = _SUFFIX.sub("", _PREFIX.sub("", word)).removesuffix("说")
        if not word or _FILLER.fullmatch(word):
            return
        if word.startswith("项目") and len(word) > 2:
            add(word[2:])
        elif word.endswith("项目") and len(word) > 2:
            add(word[:-2], hard=True)
        elif word not in ("报告", "稿子") or not referent:
            add(word)

    for i, part in enumerate(parts):
        cursor = 0
        for match in _SCAN.finditer(part):
            fragment(part[cursor : match.start()])
            term = match[0]
            if match.lastgroup in _ACTIONS or match.lastgroup in ("failure", "period", "milliseconds"):
                add(term, action=match.lastgroup)
            elif match.lastgroup == "predicate":
                flush_predicate()
                after = part[match.end() :]
                if _is_open(term, part[: match.start()], after):
                    pass  # A polar question accepts evidence for either answer.
                elif (
                    groups
                    and part[: match.start()].endswith(groups[-1][0])
                    and (term.endswith("受支持") or re.match(r"^(?:$|了|吗|的|[，。？?\s])", after))
                ):
                    subject = groups.pop()
                    groups.append(tuple(word + term for word in subject))
                else:
                    predicate = term
            elif match.lastgroup == "meaning":
                renewal = term in _RENEW or term in _RENEWED
                if (renewal or term in _FEE_WORDS) and _is_open(
                    term, part[: match.start()], part[match.end() :]
                ):
                    add(term, action="renewal_question" if renewal else "fee_question")
                else:
                    add(term)
            elif match.lastgroup == "literal" and (
                term.isupper() or term.casefold() not in _ENGLISH_SYNTAX
            ):
                add(term, hard=term.casefold() not in ("token", "tokens"))
            elif term in _LABELS and term in words:
                # Standalone qualifiers in keyword searches are actual filters.
                add(term)
            else:
                flush_predicate()
            cursor = match.end()
        fragment(part[cursor:])
        flush_predicate()
        if i < len(names):
            add(names[i][2], hard=True)
    if scope:
        label, alternatives = scope
        if not must and all(g[0] in ("测试", "测出来") or _OBSERVATION.fullmatch(g[0]) for g in groups):
            # Don't turn an objectless request into a corpus-wide comparison.
            groups.insert(0, (label,))
        elif alternatives:
            groups.append(alternatives)
    if _ASKS_TIME.search(context) and re.search(
        "签收|收到货|送达|到货|收货|送到|发货|到账|启动|上传|下载", context
    ):
        # A price or an order reference alone cannot indicate the waiting time.
        groups.append(
            (
                "耗时",
                "时间",
                "时效",
                "时长",
                "秒",
                "分钟",
                "小时",
                "天内",
                "日内",
                "工作日",
                "次日",
                "当天",
                "多久",
            )
        )
    # A final capability facet asks for its value. Keep both polarities;
    # leading, attached and explicitly negative predicates remain requirements.
    if len(words) >= 3 and groups and groups[-1] == ("支持",) and query.split()[-1] == "支持":
        groups[-1] = ("支持", "不支持", "未支持", "无法支持", "不能支持", "不再支持", "没有支持")
        if intent == "lookup":
            intent = "fact"
    clarify = ""
    if (
        not must
        and referent
        and all(
            g[0] in ("报告", "稿子", "方案", "系统", "产品", "功能", "应用", "版本") for g in groups
        )
    ):
        groups.clear()
    if (
        not must
        and not groups
        and (referent or re.search(r"怎么做|怎么办|怎么样|能否|能不能|可以吗", context))
    ):
        clarify = "你指的是哪个项目、主题或哪份资料？"
    elif not must and not groups and intent == "outline":
        if term := re.search(_OUTLINE + r"|outline|template", context):
            add(term[0])
    plan = Plan(query=query, intent=intent, groups=tuple(groups), must=tuple(must), clarify=clarify)
    return retrieval_dates.recall_groups(plan)


# A mention of a procedure may aid navigation without identifying its object.
# Only the recognised, unquoted class noun immediately governed by the action
# is optional for navigation. No extra proper name or number is removed.
_RESTORE_TARGETS = ("索引", "设置", "缓存", "数据库", "知识库", "附件", "图片", "文件", "数据")
_NOTE = re.compile(r"摘记|标注|笔记|摘录|划线|批注")


def evidence_plans(plan: Plan) -> tuple[Plan, Plan]:
    """Return the topical and the evidentiary reading of this particular question."""
    if plan.intent not in ("fact", "method"):
        return plan, plan
    original = plan.groups
    strict = original
    topic = original
    for i, group in enumerate(original):
        term = group[0]
        if term in _ALIASES["延期"] and "改期" in group:
            # A revised date alone doesn't establish the direction of change.
            strict += (_ALIASES["延期"],)
        elif "引用" in group and (match := _NOTE.search(term)):
            strict += ((match[0],),)
        elif (
            plan.intent == "method"
            and "回滚" in group
            and re.fullmatch(_ACTIONS["restore"][0], term)
            and i + 2 == len(original)
            and original[-1][0] in _RESTORE_TARGETS
        ):
            topic = original[:-1]
    return (
        plan if topic == original else replace(plan, groups=topic),
        plan if strict == original else replace(plan, groups=strict),
    )


def generic_action_scope(title: str, passage: str) -> bool:
    """An explicitly different object is not a general procedure."""
    return not any(
        alias in title or alias in passage
        for noun in _RESTORE_TARGETS
        for alias in _ALIASES.get(noun, (noun,))
    )
