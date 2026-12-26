"""Select an exact local passage or explain a gap. Never infer a fact from similarity."""

import re

from app.schemas.retrieval import Retrieve
from app.services import retrieval

_CLAUSE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]*")
_BOUNDARY = re.compile(r"不能|没有|并未|尚未|局限|限制|不足|未能|不代表|无法|未经|不适用|未证实")
_UNCERTAIN = re.compile(r"确定|证实|证明|能否|原因|导致|引起|限制|局限|边界|为什么|是否|风险")
_POINT = re.compile(
    r"^(?:那|还有|再说说|这里|这段|它|这个|这句话|上面|刚才|请问|有)*(?:有哪些|有什么|什么|哪些)?(?:限制|局限|边界|风险|不足|没覆盖|注意事项)(?:是什么|有哪些|呢|吗|么)?[？?。]?$"
)
# Only a complete request to repeat the cited words may reuse the exact span.
# Additional predicates, people, dates and quantities must be searched as usual.
_READBACK = re.compile(
    r"(?:请(?:问)?|麻烦)?(?:帮我)?(?:再)?(?:读一遍|念一遍|回读|重读|复述|回看|重复)(?:一下)?"
    r"(?:刚才|之前|前面|上面)?(?:的)?(?:这句(?:话)?|那句(?:话)?|上一句|前一句|选文|引文|引用)?"
    r"(?:的)?(?:原文|原句|原话)?(?:好吗|可以吗)?[？?。！!]?"
    r"|(?:请问)?(?:刚才|之前|前面|上面)?(?:的)?(?:这句(?:话)?|那句(?:话)?|上一句|前一句|选文|引文|引用)?"
    r"(?:的)?(?:原文|原句|原话)(?:是什么|怎么说的|是怎么说的|呢)?[？?。！!]?"
)
_BASIC = re.compile(
    r"^(?:(?:请|帮我|再|继续|具体|详细|用原文|讲讲|看看|解释|说明|说说|展开|这句|本段|这一段|这段|这句话|选文|原文|的意思|什么意思|是|什么|呢|一下|上一条|刚才|引用|内容|上文|回答|回看|那|然后|怎么理解|[？?。！!，, ])+)$"
)
_UNIT = re.compile(r"[%％]|(?:\d|[零一二三四五六七八九十百千万两])[\d零一二三四五六七八九十百千万两.]*")
_NUMERIC = re.compile(r"多少|几(?:人|个|名|次|件|株|天|年|月|分钟|秒|家|元|倍|条)|比率|占比")
_COMMON = {
    "这个",
    "什么",
    "多少",
    "可以",
    "我们",
    "怎么",
    "他们",
    "那个",
    "有没",
    "没有",
    "这里",
    "这段",
    "了吗",
    "一下",
    "到底",
    "哪些",
    "是否",
    "确定",
    "文中",
    "能不",
    "不能",
    "根据",
    "这次",
    "原文",
    "报告",
    "说的",
    "其中",
    "这组",
    "的方",
    "一个",
    "如何",
    "是什",
    "上面",
}


# Distinguish a matched topic from the requested quantity or attributed actor.
_NUMBER = r"(?:\d+(?:\.\d+)?|[零一二三四五六七八九十百千万两]+)"
_ASK_UNIT = re.compile(
    r"(?:多少|几)(平方公里|千瓦时|平方米|立方米|公里|千米|厘米|毫米|毫升|公斤|千克|毫克|分钟|小时|毫秒|个月|周|星期|元|人|位|名|只|个|株|家|天|年|月|次|场|批|扇|辆|台|箱|张|条|本|艘|块|组|座|套|间|米|升|秒|件|页|度|吨|盏|把|份|瓶|杯|棵|部|班|处|笔|克|瓦|包|卷|册)"
)
_ALIASES = {
    "人": "[人位名]",
    "位": "[人位名]",
    "名": "[人位名]",
    "元": "(?:元|块钱)",
    "分钟": "(?:分钟|分(?:钟)?)",
    "小时": "(?:小时|个钟头)",
    "公里": "(?:千米|公里)",
    "公斤": "(?:公斤|千克)",
}
_MISSING = re.compile(
    r"未(?:曾|能)?(?:公布|确定|发布|统计|披露|核实|提供)|还不清楚|待定|暂无|尚不明确|未有定论"
)
_WHEN = re.compile(r"哪天|何时|几点|什么时[候间]|哪一?年|哪一?月|哪一?日")
_TIME = re.compile(
    r"周[一二三四五六日天]|星期|[昨今明后]天|[昨今明]日|早晨|清晨|[上中下]午|夜间|凌晨|傍晚|晚间|[\d一二三四五六七八九十零两](?:点|时|月|日|年|[:：]\d)"
)
_FACETS = (
    (
        r"范围|覆盖|包括|哪些地方|适用|针对",
        r"范围|限于|仅限|限定|只对|只在|仅在|覆盖|包括|针对|适用|除外|仅对",
    ),
    (r"成本|费用|票价|价格|多少钱|运费|收费", r"元|费用|收费|价格|成本|免费|无偿"),
    (r"人数|几人|多少人|几名", _NUMBER + r"\s*[人名位]"),
    (
        r"主持人|负责人|作者(?=是谁|是哪个|是哪位|叫什么|姓名|的名字|名字|为谁)|审批人|主讲人|发言人|签字人|导演|编剧|设计师|主办人|组织者|制片人|撰稿人|译者|发明人",
        None,
    ),
    (r"提议|建议|提出", r"提议|建议|提出|提倡"),
    (r"卖了|卖出|售出|销量|已售", r"卖了|卖出|售出|销量|已售|售票数"),
    (
        r"多长(?!时间)|全长|长度|多远|距离",
        r"长度|全长|距离|长达|里程|" + _NUMBER + r"\s*(?:米|公里|千米|公分|厘米|英里|英尺|尺|丈)",
    ),
    (r"终点|终站|目的地", r"终点|终站|目的地|终到|抵达|到达|结束于"),
    (
        r"因果|是因为|是为了|断定|导致|归因|引起|造成|带来了|能确定.{1,20}让",
        r"因为|由于|为了|导致|归因|造成|使得|引起|带来|原因|不能据此|无法判断|不能证明|尚未证实|无法确认",
    ),
    (
        r"为何|为什么|原因",
        r"因为|由于|为了|原因|缘于|因.+而|导致|引起|造成|源于|所以|因而|遇到|受.+影响|不足|过于|太[小大高低长短窄宽]|目的是|以便|无法判断|未证实|不能确定",
    ),
    (
        r"哪个房间|哪间屋|哪间教室|哪间房|几号房",
        r"室|厅|房|馆|楼|层|座|[0-9]号",
    ),
    (
        r"是从哪(?:里|儿)?(?:来|运|拿|取|借|得|买)|来自哪|从哪儿来|从哪里来|出自哪",
        r"来自|出自|从.+[来借购拿取运]|捐|转赠|来源",
    ),
    (r"中位数|中位值", r"中位数|中位值|第50百分位"),
    (r"平均数|平均值", r"平均|均值"),
    (r"品牌|牌子|商标", r"品牌|牌子|商标|牌[^子]"),
    (r"多少钱|金额是多少|多少费用", _NUMBER + r"\s*(?:元|角|块|美元|欧元|万|亿)|免费|无偿"),
    (r"途经|经过哪|路过哪|经停|沿途", r"途经|经过|路过|经停|沿途|停靠|经由"),
    (r"材质|材料制|什么制成|用料", r"材质|材料|选用|制成|做成|制的|用料|制作而成|制品"),
    (
        r"用来|用途|用于|用在|拿来|用作|用做",
        r"用来|用于|用作|用做|用在|拿来|用途|只供|可供|专供|专款|专门",
    ),
    (r"颜色|什么色", r"色|颜色|红|蓝|黑|白|绿|黄|紫|橙|灰"),
    (
        r"时长|多久|多长时间|多长的时间",
        r"天|周|月|年|秒|分钟|小时|钟头|时长|季度|半日|半个",
    ),
    (r"起点|始发站|出发地", r"起点|始发|出发地|出发点|从.+出发"),
    (r"年代|时期|朝代", r"年代|时期|朝代|公元|距今|世纪|\d年"),
    (r"比例|百分比|[率比]是多少|占比", r"%|％|成|百分之|分之"),
)
# Explicit labels / speakers are restrictive. Shared actions are weak signals.
_LABELS = re.compile(
    r"(?:东|西|南|北|甲|乙|丙|丁|新|旧|上|下|左|右|[A-Za-z])(?:岸|楼|站|口|门|侧|组|队|棚|亭|馆|厂|区|线|台|屋|仓|村|港|街|路|沟|城|桥|坡|岛|园|班|库|店|部|校|场|院|厅|巷|桩|团|室|车|排|座|镇)|(?:第?[一二三四五六七八九十两0-9]+|[A-Za-z])号(?:库|仓|线|楼|院|房|车|门|组|馆|站)?|第[一二三四五六七八九十0-9]+(?:季度|轮|批|期|班|届|次|段|场|组|站)"
)
_SPEAKER = re.compile(
    r"^(?:是|请问|按|根据)?([\u3400-\u9fff]{2,6}?)(?:的)?(?:说|表示|建议|负责|提出|称|认为|提议|原话)"
)
_CHANGE = re.compile(
    r"改为|改成|改在|改期|修订|更正|复核|纠正|调整为|更新为|实为|实际为|应为|最终|撤销|作废|取消"
)
_PAST = re.compile(r"原本|本来|原先|原定|草稿|初稿|原来|最初|原计划|原记录|旧版|首次公布|初版")
_NOW = re.compile(
    r"还(?:会|能|要|办|开|有|举行|继续|有效|算数|照旧)|照常吗|当前|最后|现在|实际|最终|如今|目前|最新|现有|改期|更正|复核|修正|调整后"
)


def _constraints(question):
    """Extract required names, attributes and units before scanning candidates."""
    units = [
        re.compile(_NUMBER + r"\s*" + _ALIASES.get(unit, unit)) for unit in _ASK_UNIT.findall(question)
    ]
    specific = re.sub(r"哪一(?=号|层|栋|楼|单元|车间|分部)", "哪", question)
    labels = set(_LABELS.findall(specific))
    # A group total does not determine the intersection of two subgroups.
    if group := re.search(
        r"([\u3400-\u9fff]{2})的(?:人|学生|读者|观众|用户)[里中].*?(?:几|多少)(?:人|位|名|个)是([\u3400-\u9fff]{2})",
        question,
    ):
        labels.update(group.groups())
    if action := re.search(r"在哪(?:里|儿)([\u3400-\u9fff]{2})(?:呢|的)?[？?]?$", question):
        labels.add(action[1])
    if "几点" in question:
        labels.update(re.findall(r"(?:周|星期)[一二三四五六日天]", question))
    labels.update(
        re.findall(
            r"(?<!哪)[一二三四五六七八九十0-9]+(?:年级|学期|学年|届|季度|班|批次|号线)",
            specific,
        )
    )
    if title := re.search("《[^》]+》", question):
        labels.add(title[0])
    if origin := re.search(r"这(?:台|个|只|件|套|种|辆|张|本|份)(.{2,8}?)是从哪", question):
        labels.add(origin[1])
    target = re.search(
        r"(?:提供|供应|安装|配备|有没有|支持|出售|容许|允许|配有|开放)(?:了|过)?([\u3400-\u9fff]{2,8}?)(?:了吗|了没|吗|么|呢|没有)[？?。]?$",
        question,
    )
    if target and not re.search(r"哪些|什么|怎么|多少|几|任何|这里|这个", target[1]):
        labels.add(target[1])
    # A matching place is insufficient when the reader asks about a different object there.
    noun = re.search(
        r"的([\u3400-\u9fffA-Za-z]{2,8}?)(?:是否|有没有|能否|可靠|怎么样|好用吗|安全吗)",
        question,
    )
    if noun:
        labels.add(noun[1])
    labels.update(
        re.findall(
            r"(?:第?[零一二三四五六七八九十百0-9]+)(?:楼|层|单元|车间|栋|号楼|分部)",
            specific,
        )
    )
    # Require the role or action itself, not just a mention of its object.
    if role := re.search(
        r"([\u3400-\u9fff]{2})(?:方|单位|机构|公司|部门|团队)(?:是谁|是(?:哪|什么)|叫什么|叫啥|为谁)",
        question,
    ):
        labels.add(role[1])
    predicate = r"提出|建议|负责|主张|决定|确认|表示|宣布|批准|声明|提议"
    if attribution := re.search(r"(?:是|由)([\u3400-\u9fff]{2,8}?)(" + predicate + r")", question):
        if not re.search(r"谁|哪里|什么|哪些|哪家|哪位|否|不是", attribution[1]):
            labels.add(attribution[1])
            labels.add(attribution[2])
    if event := re.match(r"^([\u3400-\u9fff]{2,6}?)(确认|证实|宣布|批准|否认)(.{2,})", question):
        if not re.search(r"怎么|能否|是否|可以|已经|可否|能够|有没有|什么|不能|如何", event[1]):
            labels.update((event[1], event[2]))
    speaker = _SPEAKER.match(question)
    if speaker and not re.search(
        r"什么|怎么|原文|这个|文中|谁|这里|他们|上面|这段|哪些|哪位|是谁|这句话|报告",
        speaker[1],
    ):
        labels.add(speaker[1])
    facets = []
    for query, expr in _FACETS:
        if m := re.search(query, question):
            facets.append(re.compile(expr or m[0].removesuffix("人")))
    if actor := re.search(
        r"谁(?:来|负责|在|曾|最早)?(制作|设计|绘制|完成|制造|撰写|创作|批准|签署|发明|主持|组织|承办|编写|编排|拍摄|提议|起草)",
        question,
    ):
        facets.append(re.compile(actor[1]))
    if when := _WHEN.search(question):
        # Match the action following the time phrase: a repair date is not a reopening date.
        action = re.match(
            r"(?:才能|可以|能够|才|将|会|能|可|得|重新|开始|恢复|正式)*([\u3400-\u9fff]{2})",
            question[when.end() :],
        )
        if action and action[1] not in {"安排", "确定", "可以", "能够", "左右", "时候"}:
            labels.add(action[1])
        # A sequence answers "when", but cannot supply a specific calendar date or time.
        if re.search(r"何时|什么时候", question):
            facets.append(
                re.compile(
                    _TIME.pattern
                    + r"|之后|之前|[前后]"
                    + _NUMBER
                    + r"(?:天|日|周|年|个月|小时|分钟)|后(?:再|才|方|就|即可|可)|先.+再|等.+(?:再|才)|待.+(?:再|才)|等到|一旦"
                )
            )
        elif "几点" in question:
            facets.append(re.compile(_NUMBER + r"\s*(?:点|时|[:：]\d)"))
        else:
            facets.append(_TIME)
    if asked := re.search(r"谁(?:曾|已经|刚才|最先)?([\u3400-\u9fff]{2})(?:了|过|这|那)", question):
        if asked[1] not in ("负责", "参与", "进行", "找到"):
            labels.add(asked[1])
    # A cohort, edition or date in the text does not supply a head count.
    population = re.search(
        r"多少(?:名|个|位)?(?:学生|观众|居民|顾客|乘客|读者|工人|员工|游客|参与者|用户|受访者|志愿者|学员|家长|儿童|老师|教师)",
        question,
    )
    if population:
        facets.append(re.compile(_NUMBER + r"\s*(?:人|名|位|个|" + population[0][2:] + ")"))
    return labels, (*facets, *units)


def _accepts(question, lead="", window=""):
    labels, required = _constraints(question)
    # A local heading can name the location of the next sentence. Never
    # inherit a number or a population, or use context from a different paragraph.
    if _WHEN.search(question) and not _NUMERIC.search(question):
        places = set(re.findall(r"[东西南北](?:岸|门|区|侧|站|馆|楼|棚)", lead))
        if len(places) == 1 and places == set(
            re.findall(r"[东西南北](?:岸|门|区|侧|站|馆|楼|棚)", window)
        ):
            labels.difference_update(places)
    numeric = bool(_NUMERIC.search(question))
    anonymous = "谁" in question
    negative_group = re.search(
        r"(?:没(?:有)?|未)(?:能|曾)?(?:[\u3400-\u9fff]{1,6})(?:的(?:人|用户|读者|学生|顾客|受访者)|者|组)",
        question,
    )
    initial = re.search(r"刚(?:刚)?(?:把|开始|完成|做|到|放|进|装|领|取|种)", question)
    counter = re.search(r"反驳|反例|相反|不符合|例外", question)

    def matches(sentence):
        if anonymous and re.search(r"有人|某人|匿名|不知是谁|姓名不详|不具名|身份不明", sentence):
            return False
        if negative_group and not re.search(r"未|没|无|不曾", sentence):
            return False
        if initial and not re.search(r"刚|起初|最初|第一步|一开始|之初", sentence):
            return False
        if counter and not re.search(r"却|但|反而|相反|例外|并非|不是|只有|不同", sentence):
            return False
        if any(label not in sentence for label in labels):
            return False
        if _MISSING.search(sentence) and (required or numeric):
            return False
        if any(not test.search(sentence) for test in required):
            return False
        if numeric and not _UNIT.search(sentence):
            return False
        return True

    return matches


def _terms(text):
    tokens = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.casefold())
    return {
        term
        for token in tokens
        for term in ([token] if token.isascii() else [token[i : i + 2] for i in range(len(token) - 1)])
        if term not in _COMMON
    }


def _bounds(body, start, end):
    """Keep the containing paragraph, never jump to a different occurrence."""
    left = body.rfind("\n", 0, start) + 1
    right = body.find("\n", end)
    return left, len(body) if right < 0 else right


def _local(body, focus, question):
    start, end = focus
    left, right = _bounds(body, start, end)
    if _BASIC.fullmatch(question):
        return ("excerpt", left, right) if right - left <= 320 else ("selected", start, end)
    # Large paragraphs must not trigger unbounded candidate scoring or produce
    # a sentence clipped into a different claim.
    low = max(left, start - 4096)
    high = min(right, end + 4096)
    terms = _terms(question)
    boundary = bool(_UNCERTAIN.search(question))
    asking_limits = bool(_POINT.fullmatch(question))
    matches = _accepts(question, body[low:start], body[low:high])
    wants_new = bool(_NOW.search(question))
    wants_old = bool(_PAST.search(question))
    current_location = re.search(r"现在|当前|此刻|目前", question) and re.search(
        r"哪(?:里|儿)|在哪里|位置|放在|存放|去取", question
    )
    counter = bool(re.search(r"反驳|反例|相反|不符合|例外", question))
    competing = bool(_ASK_UNIT.search(question) or _WHEN.search(question) or _NUMERIC.search(question))
    best = None
    tied = False
    for part in _CLAUSE.finditer(body, low, high):
        a, b = part.span()
        if a == low and low != left or b == high and high != right:
            continue
        raw = part.group()
        if b - a > 320 or not raw.strip():
            continue
        overlap = len(_terms(raw) & terms)
        negative = bool(_BOUNDARY.search(raw))
        if not overlap and not (asking_limits and negative):
            # A contrast can support a counterexample only when it shares the
            # predicate with the claim, e.g. contrasting directions or trends.
            if not (
                counter
                and re.search(r"却|相反|反而|例外", raw)
                and any(
                    stem in raw and stem in question
                    for stem in ("朝", "向", "升", "降", "涨", "减", "增", "跌")
                )
            ):
                continue
        if current_location and not re.search(
            r"改在|改到|移至|改为|转至|放在|存在|存放|搁在|保管|位于|暂放|在.{1,16}[里内上旁处边]|到.+取",
            raw,
        ):
            continue
        if not matches(raw):
            continue
        if wants_new and not wants_old and _PAST.search(raw) and not _CHANGE.search(raw):
            continue
        if wants_old and not wants_new and _CHANGE.search(raw) and not _PAST.search(raw):
            continue
        score = (
            overlap
            + 3 * int(boundary and negative)
            + 3 * int(wants_new and bool(_CHANGE.search(raw)))
            + 3 * int(wants_old and bool(_PAST.search(raw))),
            int(not competing and a < end and start < b),
        )
        if best is None or score > best[0]:
            best = score, a, b
            tied = False
        elif score == best[0] and raw != body[best[1] : best[2]]:
            tied = True
    if tied:
        return "clarify", None, None
    return ("excerpt", best[1], best[2]) if best else ("no_evidence", None, None)


def _literal(body, term):
    """A unique short literal can be looked up even without a question intent."""
    if not re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9]{3,40}", term):
        return None
    if re.search(r"谁|哪|是否|多少|为何|怎么|什么|何时|几|吗|能否", term):
        return None
    pos = body.find(term)
    if pos < 0 or body.find(term, pos + 1) >= 0:
        return None
    low = max(0, pos - 320)
    high = min(len(body), pos + 321)
    for part in _CLAUSE.finditer(body, low, high):
        a, b = part.span()
        if a <= pos < b and b - a <= 320:
            return "excerpt", a, b
    return None


def locate(db, owner, active, scope, question, previous):
    pin, binding, body, _, version = active
    question = question.strip()
    if scope == "source":
        return "source", *binding.selection
    if scope == "selection":
        # This is an explicit verbatim readback of a selection, never a model answer.
        return "selected", *binding.selection
    if scope == "paragraph":
        return _local(body, binding.selection, question)
    if scope == "follow_up":
        if previous is None or previous.start is None:
            return "clarify", None, None
        if _READBACK.fullmatch(question):
            return "selected", previous.start, previous.end
        return _local(body, (previous.start, previous.end), question)
    literal = _literal(body, question)
    if literal:
        return literal
    opts = Retrieve(q=question, entry_id=pin.entry_id, version=version, limit=3)
    page = retrieval.retrieve(db, owner, opts)
    if page.status == "clarify":
        return "clarify", None, None
    if page.status == "ok":
        for hit in page.items:
            if (
                hit.id == pin.entry_id
                and hit.version == version
                and hit.edition_id == binding.reference.edition_id
                and hit.kind != "missing"
                and hit.match not in {"related", "locator"}
                and 0 < hit.end - hit.start <= 320
                and hit.quote.strip()
                and body[hit.start : hit.end] == hit.quote
            ):
                return "excerpt", hit.start, hit.end
    return "no_evidence", None, None
