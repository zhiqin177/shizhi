"""Prioritize local candidates for the retrieval topic, never approve evidence.

A positive score is a reason to inspect an original, not a claim about its
validity. Ownership, version, consent and evidence checks belong to the caller.
"""

import re

# Look for an action and its observable effect separately. A report may use
# ordinary language for both, with no reference to a retrieval system.
_QUERY = re.compile(
    r"搜|检索|查询|查找|查了|查完|查到|查不|查出|查时|查阅|查过|去查|查一|查这|查同|查对|查错|"
    r"找了|找出|找到|找回|找不|找过|去找|翻找|输入|键入|敲入|敲了|敲下|输进|输完|输的|"
    r"问法|提问|改问|换问|发问|同义|关键词|关键字|全称|简称|别名|拼音|"
    r"筛选|过滤|限定|勾选|只勾|只选|只看|排序|重排|召回|粗排|精排|粗筛|候选|结果页|去重|"
    r"按[^。\n]{1,8}查"
)
_LOOKUP = re.compile(r"[，。里上后去用再又重]查")
# Informal records often describe requesting or narrowing a set without
# naming the system. Keep the verb and the response in the same short span.
_ACTION = re.compile(
    r"(?:再|重|接着|继续|重新|条件|按.{1,10})找|(?:勾上|选了|选中|点选|换了|筛).{0,15}(?:看|找|查|选|筛|出)|"
    r"(?:^|[，。；])问(?:哪|谁|什么|怎么|何|有没有|能不能)|以.{1,12}(?:条件|范围)"
)
_NON_QUERY = re.compile(
    r"(?:并未|并没有|不曾|从未|尚未|没有)(?:实际|真的|真正|亲自|正式)(?:搜|查|检索|筛选|运行|执行|发出)"
)
_SIMULATION = re.compile(r"(?:样稿|假图|草图|设计稿|原型图|示意图|模拟图|演示图|效果图|虚构|编造)")
_PHYSICAL = re.compile(r"盘点|清点|失物招领|搬家|大扫除|清仓|打扫|整理房间|翻箱|翻柜")
_DIGITAL = re.compile(
    r"检索|查询|输入|结果|记录|平台|目录|页面|显示|排名|列表|系统|数据库|软件|界面|条目|文件|搜"
)
_INTENT = re.compile(
    r"草案[，：]|按设计|按需求|设计要求|需求文档写|题库说明|写进清单|列入清单|验收目标|"
    r"应当|都应是|预期|假定|拟在|文案演示|尚待|暂未|就算|"
    r"(?:明天|明日|下周|下个月|本周末).{0,8}(?:测|再|将|打算|会)|(?:即|算|才算)(?:合格|通过|失败)"
)
_ENGLISH = re.compile("[a-z]")
_QUERY_WORD = re.compile(r"(?<![a-z])(?:search|retriev(?:al|ed)|rerank|top-?k)(?![a-z])")
# Specific list/ranking or matching outcomes can stand alone.
_PLACEMENT = re.compile(
    r"最上面|最下面|首推|排在|排到|排进|排第|排前|排后|挤进|挤到|排位|排名|置顶|位居|榜首|垫底|"
    r"首条|头条|头一条|首屏|翻到|翻遍|翻了|翻页|靠前|靠后|前面|后面|排首|前列|首位|"
    r"检出|查到|查不到|搜到|搜不到|找到|找不到|漏掉|漏了|漏检|漏召|漏查|找回|查对了|查错了|"
    r"混进|混入|混着|混在|夹进|夹带|夹着|夹杂|掺进|掺入|掺着|"
    r"命中|匹配|无结果|没结果|零结果|结果为空|没有结果|返回空|空列表|空白页"
)
_POSITION = re.compile(
    r"第[一二三四五六七八九十百两0-9]{1,6}(?:[条位页名屏项行篇张本份，。的是才就]|$)|"
    r"[前头][一二三四五六七八九十百两0-9]{1,6}[条位页名个屏项行篇张本份，。]"
)
_OBSERVATION = re.compile(
    r"返回|回了|给了|给出|列出|列了|列的|列在|只列|出来|出现|没出|显示|弹出|跳出|"
    r"冒出|跑出|带出|推了|推出|刷出|看到|看见|看不到|看不见|没见|"
    r"消失|不见|没了|不在|没有|都没|也没|都无|空白|为空|空的|一片空|在里面|仍有|跳到|定位正确|"
    r"只剩|只出|只有|只给|少了|多了|多出|少出|重复|无关|相关|不符|错了|"
    r"结果里|结果中|列表里|列表中|都在|排除掉|被过滤|只回|只带|仍是|没一|一条也"
)
_METRIC = re.compile(r"召回率|命中率|准确率|精确率|查全率|查准率|漏检率|误检率|相关度|相关性")
_METRIC_WORD = re.compile(r"(?<![a-z])(?:recall|precision|ndcg|mrr|map@|hit@)(?![a-z])")
_MEASURED = re.compile(
    r"实测|测得|测出|测了|跑了|跑完|复测|抽测|抽查|复核|对照|核对|试了|试过|刚才|"
    r"昨天|今天|亲测|这次|这回|逐个|逐条|逐一|依次|跑过|发现|换成|改成|改用"
)
_COUNT = re.compile(r"[一二三四五六七八九十百两零〇0-9]{1,6}(?:条|个|份|本|张|项|页|次|篇|组|段|%|％)")
# Penalties, never vetoes. A latency report can also document missed results.
_TENTATIVE = re.compile(
    r"验收标准|验收线|目标|要求|计划|准备|打算|拟定|将要|预计|预测|如果|假设|"
    r"希望|应该|应当|必须|至少要|不得|需要|待测|待验|待评|待查|有待|"
    r"尚未|还没|未做|未测|未查|未发|未看|没看|不算|没跑|没发|没有发|没能|未能|没来得及|"
    r"听说|据说|据称|传闻|假想|示例|举例|样例|作废|撤销|撤回|无效|不属实"
)
_OTHER = re.compile(
    r"耗时|响应时间|延迟|时长|速度|超时|计时|秒钟|毫秒|一秒|两秒|断网|网络|连接|状态码|并发|"
    r"流量|访问量|热度|点击量|请求量|缓存|日志|索引|入库|建库|标注|录入|"
    r"输入框|搜索框|键盘|搜索页|搜索次数|搜索记录|搜索历史|导入|排进队列|初始值|按钮|界面|字体|"
    r"回答|生成|答错|答对|编造|总结|摘要"
)


# Low-priority second route: an action followed by a visible outcome.
# Keep both in one sentence, and do not turn this into a positive verdict.
_INTERACTION = re.compile(
    r"(?:[我它]|[点选填按念试换勾限输问翻拿]|设为|设置|调到|调成|了|过|关掉|打开)[^。！？\n]{0,52}[，；,]"
    r"[^。！？\n]{0,48}(?:[给却才都全还又仅只就连也仍]|出来|弹出|跳出|不见|占了|上[有第]|符合)"
)


def _indirect(text):
    if not ("，" in text or "；" in text or "," in text) or not _INTERACTION.search(text):
        return 0
    if _PHYSICAL.search(text) and not _DIGITAL.search(text):
        return 0
    return 2


def _window(text: str) -> int:
    english = bool(_ENGLISH.search(text))
    query = bool(
        _QUERY.search(text)
        or ("查" in text and (text.startswith("查") or _LOOKUP.search(text)))
        or (
            (
                "找" in text
                or "问" in text
                or "选" in text
                or "以" in text
                or "筛" in text
                or "勾" in text
            )
            and _ACTION.search(text)
        )
        or (english and _QUERY_WORD.search(text))
    )
    placement = bool(_PLACEMENT.search(text) or _POSITION.search(text))
    metric = bool(_METRIC.search(text) or english and _METRIC_WORD.search(text))
    observed = bool(_OBSERVATION.search(text))
    if not (query or placement or metric or observed):
        return _indirect(text)
    # A literal real-world find, or an explicitly simulated screen, alone
    # supplies no retrieval observation. Keep mixed real observations.
    if _PHYSICAL.search(text) and not _DIGITAL.search(text):
        return 0
    if (
        _NON_QUERY.search(text)
        and _SIMULATION.search(text)
        and not re.search(
            r"(?:另|后来|随后|再|又|但|不过|实际测试).{0,14}(?:测|查|搜|返回|运行|命中)", text
        )
    ):
        return 0
    measured = bool(_MEASURED.search(text) or _COUNT.search(text))
    if not (query or placement or metric or (observed and measured)):
        return _indirect(text)
    # Count each *kind* of signal once. Repeating keywords cannot raise rank.
    rank = 2 * query + 4 * placement + 2 * observed + 2 * metric + measured
    if (query and (placement or observed)) or (metric and measured):
        rank += 3
    if _INTENT.search(text):
        rank -= 12
    elif _TENTATIVE.search(text):
        rank -= 7
    if _OTHER.search(text):
        rank -= 5
    return max(1, rank)


def score(body: str) -> int:
    """Higher means inspect sooner. Zero means no local recall signal."""
    # A whole short report fits in one window. Overlap avoids cutting a short
    # observation in two; distant mentions cannot boost each other. Regexes
    # contain only fixed or bounded matches, including on very long text.
    best = 0
    for start in range(0, len(body), 320):
        best = max(best, _window(body[start : start + 640].lower()))
        if start + 640 >= len(body):
            break
    return best
