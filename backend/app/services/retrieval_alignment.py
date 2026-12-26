"""Conservative, verbatim links between a spoken question and a single source claim."""

import re

from app.services.retrieval_direction import _links
from app.services.retrieval_direction import fits as direction_fits
from app.services.retrieval_intent import _ALIASES, _LITERAL, _QUOTED
from app.services.retrieval_match import literal_match
from app.services.retrieval_segments import _FLOOR, _ON_FLOOR, time_fits

# Use equivalences, not every term suitable for broad candidate retrieval.
_SAFE = "运费 支付 退款 退货 审核通过 审核 工作日 下单 预约 取消订单 断网 无需联网 图片 文件名 每月 月费 保留 账号 导出 登录 设置 查重 重新启动 成本 延迟 耗电量 撤权 续费 未续费 备份 期限".split()
_ROWS = [_ALIASES[t] for t in _SAFE]
# Limit additions to general roles, modalities, bounds and aspect.  A permission
# and an obligation are different. A final value is not an amount of change.
_ROWS += [
    ("下雨天", "雨天"),
    ("有效期限", "有效期"),
    ("找回来", "找回", "恢复"),
    ("夜间", "夜里", "晚上"),
    ("每人", "一个人"),
    ("不让", "不允许", "禁止", "不得"),
    ("不需要", "无需", "不必", "不用", "无须"),
    ("必须", "需要", "须"),
    ("不支持", "未支持"),
    ("不能", "无法"),
    ("允许", "准许"),
    ("支持",),
    ("携带", "带"),
    ("进去", "进入"),
    ("最多", "至多", "不得超过", "不超过"),
    ("最少", "至少", "不少于"),
    ("提高到", "涨到", "升至", "升到", "提高至"),
    ("降到", "降至", "降低到", "降低至"),
    ("提高", "上升", "增加"),
    ("降低", "下降", "减少"),
    ("降了", "下降了", "降低了"),
    ("忘了", "忘记"),
    ("丢失", "弄丢了", "遗失"),
    ("删除", "删掉", "删了"),
    ("关掉", "关闭"),
    ("归还", "还回"),
    ("支撑", "维持", "撑"),
    ("以后", "之后", "后"),
    ("以前", "之前", "前"),
]
_CHOICES = {w: row for row in _ROWS for w in row if len(w) > 1 and not w.isascii()}
_WORDS = "|".join(map(re.escape, sorted(_CHOICES, key=len, reverse=True)))
# Strip requests to look something up, not time qualifiers like 下周 or the
# initial 下 in 下单、下雨. Keep standalone 能否 as a modality.
_INTRO = re.compile(
    r"^(?>去(?!重|除|向|年|掉)(?=[\u3400-\u9fff]{2,})|我记不清了|请问|请你?|麻烦你?|劳烦你?|再(?=帮|核对|查|看|问)|"
    r"帮我|帮忙|我想|我就|我|就|想|谁能|谁知道|有人|(?:能否|能不能|能|可否|可不可以)(?=帮|请|查|看|告诉)|"
    r"听说|说说|告诉我|明明说|知道|查查|查看|看看|找找|了解|弄清楚|问问|"
    r"(?:查|看|找|问|复核|核对|核实|确认)(?:一下|下(?!午|周|月|年|班|单|车|次|降|载|线|架|[雨雪](?:天|时|了|后|前|能|要|会|期间|是否|，)))?|一下|[,，\s])+"
)
_META = re.compile(
    r"(?:这条写在哪儿|，?规定在哪儿|的(?:详细)?(?:规定|说法|说明|通知|记录)(?:在哪儿?|有依据)?|[那这]件事|[那这]个事|[那这][次回]的?记录|来着|[吗呢呀啊哈嘛吧？?。])+$"
)
# Current facts cannot be inferred from proposed, withdrawn or old wording.
_UNSETTLED = re.compile(
    r"已失效|有误|不成立|不属实|未经证实|未生效|未确定|未公布|未确认|未决定|被否认|误传|并未|"
    r"尚未|未定|待定|待确认|待核实|不详|暂未|不确定|拟定|拟于|预计|预估|正在讨论|尚无|没有规定|"
    r"不清楚|不知道|还没|没写|另见|详见|是否|[?？]|谁|哪[儿里]|多少|几点|如何|怎么|并非|并不一定|"
    r"(?:未|不|没有)(?:正式|实际|真正|保证|明确|全面|完全)|不能确定|可能|并没有|不是|取消了|仍在|尚待|未获|未能|未得到|尚在|被驳回|作废|废止|"
    r"审稿|草稿|初稿|草案|拟稿|测试稿|修改稿|讨论稿|公示稿|草拟|征求意见|提案|送审|审核中|待审|待批|"
    r"承诺|答应|愿意|保证将|约定|计划|打算|准备|有望|拟议|将来|(?:将|拟)(?:会|于|在|要|向|从|给|由|支持|开放|提供|启动|支付|交付|发货|实施)|"
    r"未落实|仅为|规划|目标是|的(?:说法|消息|制度|传闻|申请|方案|建议|假设)|传闻|假设|错误|谣言|"
    r"旧(?:制|规|版|标准|稿|价)|原先|原来|原定|原本|此前|先前|早先|当时|过去|曾|一度|上一版|去年|上(?:周|个?月|个?季度|次)|以前是|(?:以前|之前)(?:曾|支持|允许|禁止|提供|采用|实行|执行)"
)
# Do not assign a neighbouring predicate or exception to the queried actor.
_COMPETING = re.compile(
    r"但|然而|而是|实际上|改为|更正|却|仅限|只限|只适用|仅适用|除外|例外|"
    r"分别|另外|另(?:购|付|向|由|收|计|算)|(?:再|又|转|并|改|而)(?:由|从|向|给|允许|需|可|支付|采购|负责)"
)
_NUM = r"(?:\d+(?:[.]\d+)?|[零一二两三四五六七八九十百千万半]+)"
_MONEY = rf"(?:[￥¥]\s*{_NUM}|{_NUM}\s*(?:万元|元|块钱))"
_PERIOD = rf"{_NUM}\s*(?:个?工作日|自然日|天|个?小时|分钟|秒钟?|个?星期|周|个月|年)"
_AGENT = r"(?:由[^，。；：、]{1,12}?|卖家|买家|商家|客户|店方|用户|供方|平台|个人|工作人员|值班员)"
# A slot is only discharged by the corresponding form of evidence.
_SLOTS = [
    (
        "payer",
        r"(?:由)?谁(?:来)?(?:出钱?|承担|负担|支付)",
        _AGENT + r"(?:承担|负担|支付|出资|来出|出钱)",
    ),
    ("owner", r"(?:由)?谁(?:来)?(?:负责|管)", _AGENT + r"(?:负责|管理)"),
    ("money", r"(?:要交|要花|得花|花|收|要|交)?多少钱|怎么收费|如何收费|多少(?=$)", _MONEY),
    ("elapsed", r"多久|多长时间|有多长", _PERIOD),
    ("clock", r"几点", rf"{_NUM}\s*(?:点|时(?!长)|[:：]\d\d)"),
    ("when", r"什么时候|何时|哪天", rf"{_NUM}\s*(?:月(?:{_NUM}[日号])?|日|号|点半?|时)"),
    (
        "where",
        r"在(?:哪儿|哪里)|(?:从|到)?哪(?:一|个|道)?(?:层|楼|门|泊位)|哪里|哪儿",
        r"(?:在|于|从|到|前往)[^，。；：]{1,16}",
    ),
    ("limit", r"(?:有)?(?:什么|啥)限制", rf"(?:限|每|最多|不得|至少|上限|仅)[^，。]*?{_NUM}[^，。]*"),
    ("method", r"(?:该)?(?:咋|怎么|怎样|如何)", None),
    (
        "need",
        r"(?:是否|还)?(?:需不需要|要不要|用不用|需要|得要)",
        r"无需|必须|(?:不|无)?需要?|不必|须|不用",
    ),
    (
        "open",
        r"能不能|可不可以|是否|能否|有没有|会不会|可否",
        r"不?能|不再|禁止|须|不?允许|不?支持|不?可以?|暂停|照常|需|不|不得|开放|必须|每人|开门|闭馆",
    ),
]
_TYPES = {k: re.compile(v) for k, _, v in _SLOTS if v}
_UNITS = r"个工作日|工作日|自然日|个小时|小时|个月|月份|分钟|毫秒|秒|天|周|月|年|台|件|张|本|份|人|部|次|箱|袋|套|斤|辆"
_TOKEN = re.compile(
    r"(?P<count>(?:几|多少)(?P<unit>"
    + _UNITS
    + r"))|"
    + "|".join(f"(?P<{n}>{s})" for n, s, _ in _SLOTS)
    + r"|(?P<alias>"
    + _WORDS
    + r")|(?P<literal>"
    + _LITERAL.pattern
    + r")|"
    r"(?P<glue>碰上|要是|遇到|如果|不小心|那边|那个|那台|这条写在|的时候|到底|大概|才能|还要|要花|的话|一般|"
    r"才好|明明说|还(?=照常|能|会|可|需)|用(?=的)|[呀啊的了着吗呢把在是想该会能才就要《》“”\s])"
)
_NEG = re.compile(
    r"(?:并非|并未|没有|不是|不再|不|未|非|无|禁止|不得|不能|无需|拒绝)(?:再|允许|支持|可|必)?$"
)
_STRONG = re.compile(
    r"照常|禁止|不让|允许|必须|不能|不支持|支持|需要|不用|不需要|无需|不允许|不得|未续费|没续费|非会员|不超过|至少|最多|下降|提高|降到|升到|支付|向|给|从"
)
_METHOD_STEP = re.compile(
    r"点击|选择|按住|长按|(?:通过|使用|采用|前往|进入|打开|加盖|包裹|切换|提交|拨打|扫描|填写|发送)|(?:可|请|须|需|应|要|先)(?:在|到|用|从)"
)
_TIMEQUANTITY = re.compile(r"(?:几|多少)(?:个?工作日|自然日|个?小时|分钟|毫秒|秒|天|个月|周|年)$")
_OPEN = re.compile(r"能不能|可不可以|是否|能否|有没有|会不会|可否|需不需要|要不要|用不用|[吗不][？?]?$")
_SCISSOR = re.compile(r"[。！？；!?;\n]")
_SPLIT = re.compile(r"[，,]")
_PREFACE = re.compile(r"(?:之后|以后|以前|之前|前|后|时|期间|说明|规定|公告里|要求|操作|办法)$")
_EXTRA_UNIT = re.compile(r"\s*(?:吨|件|张|箱|辆|本|架|只|户|袋|款|个)")
_RELATIVE = re.compile(r"(?:下降|上升|提高|降低|增加|减少)了?\s*(?=\d)")
_FINAL = re.compile(r"(?:下降|上升|提高|降低|增加|减少|升|降|涨)[至到为]\s*(?=\d)")
_LINK = re.compile(
    r"^(?>时间|不超过|连续|持续|最多|最少|一共|总共|需要|公告|时长|一般|周期|约为|个?工作日|期间|最迟|最晚|至少|用了|全程|[ \t：:为是需约了要内共将还得才可达至])*$"
)
_FEE_LABEL = re.compile(
    r"(?:押金|租金|费用|单价|定金|价格|成本|收费|票价|月费|年费|运费|邮费|[\u3400-\u9fff]费)"
)
_MEASURES = (
    (r"(?:耗电量|用电量)", r"[kMG]?Wh|度电"),
    (r"(?:功率|功耗)", r"[mµkMG]?W|千瓦|瓦"),
    (r"(?:厚度|壁厚|宽度|直径|长度|高度|里程)", r"[毫厘千]?米|[cmk]?m"),
    (r"(?:重量|质量|净重|限重)", r"千克|公斤|吨|kg|g"),
)
_OPEN_EVIDENCE = re.compile(
    r"(?:不能|禁止|必须|不?允许|不?支持|不?可(?:以)?|不?需要|不必|无需|须|暂停|照常|开放|不得|不再|不)"
)
_ACTION_SLOTS = re.compile(r"能不能|是否|能否|可不可以|有没有|可否|需不需要|要不要|用不用")


def _find_count(unit):
    u = unit.removeprefix("个") if unit not in ("个月",) else unit
    regex = {"月份": "月", "工作日": "个?工作日", "小时": "个?小时", "月": "月(?!内|后|前)"}.get(u, u)
    return re.compile(rf"{_NUM}\s*(?:{regex})")


def _literal(word, source, opened):
    """Require an unbroken whole, or a complete partition into 2+ glyph spans."""
    if not word:
        return True
    if word in source:
        pos = source.index(word)
        return not (source[max(0, pos - 1) : pos] == "非" or (not opened and _NEG.search(source[:pos])))
    if len(word) < 4 or len(word) > 36 or re.search(r"不|未|无|非|禁止|不得", word):
        return False
    # Unknown compounds never tolerate substitution or missing characters.
    costs = {0: 0}
    for i in range(len(word) - 1):
        if i not in costs or costs[i] >= 4:
            continue
        for j in range(i + 2, len(word) + 1):
            frag = word[i:j]
            if frag not in source:
                break
            if _literal(frag, source, opened):
                costs[j] = min(costs.get(j, 5), costs[i] + 1)
    return len(word) in costs


def _connected(core, token, s, answer):
    """Check what a duration measures; a nearby number is not enough."""
    left = re.sub(
        r"(?:一般|需要|多少|要花|才能|最迟|最多|几个|要|得|能|在|是|有|可|的)+$",
        "",
        core[: token.start()],
    )
    if not left:
        return False
    if left.endswith(("前", "后", "以前", "以后", "之前", "之后")):
        left = left[-1:]
    else:
        part = re.split(r"(?:最多|至少|每人|能|可以|须|需|还|要|可)", left)[-1]
        left = part[-2:]
    j = s.rfind(left, 0, answer.start()) if left else -1
    if j >= 0 and _LINK.fullmatch(s[j + len(left) : answer.start()]):
        return True
    # An inflected predicate can follow the interval ("三天内完成", "七点开门").
    right = re.sub(r"^(?:需|要|能|才能|就|后|前|还|会|可以|能不能)+", "", core[token.end() :])
    if (
        len(right) >= 2
        and right in s[: answer.start()]
        and _LINK.fullmatch(s[: answer.start()].rsplit(right, 1)[-1])
    ):
        return True
    if len(right) >= 2 and re.match(
        r"(?>左右|可以|之前|之后|[以前后内即可能才就会])*" + re.escape(right[:2]), s[answer.end() :]
    ):
        return True
    return bool(left and re.match(r"(?:内|后|前|才|可|要)?" + re.escape(left), s[answer.end() :]))


def _role_fits(key, token, query, match, source):
    before, after = source[: match.start()], source[match.end() :]
    if _NEG.search(before) or re.search(
        "由|记[录账]|登记|统计|垫付|承担|收取|代付|审批|代签|配合|协助", match[0][1:-2]
    ):
        return False
    # A neighbouring duty cannot supply the owner of this one. Only accept
    # the named charge or task immediately beside “由…承担/负责”.
    if key == "payer":
        fee = _FEE_LABEL.search(query)
        if not fee:
            return False
        heads = _ALIASES["运费"] if fee[0] in _ALIASES["运费"] else (fee[0],)
    else:
        task = query[token.end() :].strip("的呢呀")
        if not task:
            task = query[: token.start()].rstrip("的")[-2:]
        if len(task) < 2:
            return False
        heads = (task,)
    return after in heads if after else before.rstrip("的").endswith(heads)


def _evidence(key, token, source, query):
    if key == "method":
        step = _METHOD_STEP.search(source)
        if (
            not step
            or _NEG.search(source[: step.start()])
            or re.search("公告|详见|另行|不能|不可|禁止|无法|不支持|(?:说明|文档|详情)链接", source)
        ):
            return None
        action = source[step.start() :]
        # A clickable destination must actually be about the requested operation.
        if re.match("点击|选择|打开", action) and not any(
            query[i : i + 2] in action for i in range(len(query) - 1)
        ):
            return None
        return action
    pattern = _find_count(token["unit"]) if key == "count" else _TYPES[key]
    if key == "money":
        label = _FEE_LABEL.search(query[: token.start()])
        if not label and token[0] == "多少":
            for kind, unit in _MEASURES:
                if re.search(kind, query):
                    m = re.search(
                        kind + rf"(?:为|是|每天|每小时|[ \t])*{_NUM}\s*(?:{unit})(?![A-Za-z])", source
                    )
                    return m[0] if m else None
            return None
        if label:
            # The price must be attached to this transaction's object. A
            # second charge on the same line may involve a different party.
            deal = re.search(r"(支付|付款|采购|购买|缴纳|交付)[了的]*(.*)$", query[: label.end()])
            if deal and not re.search(deal[1] + r"[了的]*" + re.escape(deal[2]), source):
                return None
            pattern = re.compile(
                re.escape(label[0]) + rf"(?:每[天月人次份]|为|是|仅|约|：|需|[ \t])*{_MONEY}"
            )
        elif "每月" in query and "月费" in source:
            pattern = re.compile(rf"月费(?:为|是|[:：]|\s)*{_MONEY}")
        elif not re.search("收费|售价|价格|费用|每次|每月|月费", source):
            return None
    if key == "elapsed" and re.search("开始于|结束于", source):
        return None
    if key == "where" and (floor := _FLOOR.search(query)):
        head = re.split("的|在", query[: floor.start()])[-1]
        if not head:
            return None
        proof = re.search(re.escape(head) + r"(?:在|位于|设于|设在)" + _ON_FLOOR.pattern, source)
        return proof[0] if proof else None
    if key == "open":
        if re.search("只允许|仅限|只限|仅允许", source):
            return None
        # Generic capability of some other action (e.g. making a reservation)
        # cannot stand in for the requested action itself.
        tail = query[token.end() :].lstrip("用把能还去")
        if len(tail) >= 2 and tail in source:
            a = source.index(tail)
            # A permissive prefix is insufficient when an unexplained
            # complement follows the action. Abstain instead of truncating.
            rest = source[a + len(tail) :].strip()
            if rest and rest not in {"照常", "正常", "暂停", "禁止", "开放", "可用"}:
                return None
            if (
                not tail.startswith(("支持", "允许", "准许"))
                and not re.search(
                    r"(?:不|能|可|可以|允许|禁止|支持|暂停|不用|要|须|必须|需|不再|不能|无法|不得|无需|可用|可以用)$",
                    source[:a],
                )
                and not source[a + len(tail) :].startswith(
                    ("照常", "正常", "暂停", "禁止", "开放", "可用")
                )
            ):
                return None
    m = pattern.search(source)
    if not m:
        return None
    if key == "need" and not _modifies(query[token.end() :], m[0], source):
        return None
    if key in ("elapsed", "clock") or (
        key == "count" and (_TIMEQUANTITY.fullmatch(token[0]) or token["unit"] == "次")
    ):
        if not _connected(query, token, source, m):
            return None
    if key == "money" and source[m.end() :].strip() not in (
        "",
        "整",
        "左右",
        "起",
        "每人",
        "每次",
        "每月",
    ):
        return None
    if key in ("owner", "payer") and not _role_fits(key, token, query, m, source):
        return None
    if key == "count" and not _TIMEQUANTITY.fullmatch(token[0]):
        obj = query[token.end() :].strip("呀啊呢吗")
        if obj and not source[m.end() :].startswith(obj):
            return None
    if key in ("money", "elapsed", "clock", "count", "when"):
        if len(list(pattern.finditer(source))) != 1:
            return None
        if re.search(
            r"(?:至少|最少|最多|不超过|超过|约|近|不足|大约|左右|多于|低于|不满)$", source[: m.start()]
        ):
            return source
        # Keep calendar context, the recurrence and the side of a deadline
        # in secondary value witnesses, not just in the complete first pair.
        before = re.search(
            r"(?:清晨|早上|晚上|上午|下午|中午|凌晨|夜里|每|最迟在|最晚于)\s*$", source[: m.start()]
        )
        after = re.match(
            r"(?:半|[零一二三四五六七八九十0-9]+分)?(?:以内|内|之前|之后|前|后|左右)?",
            source[m.end() :],
        )
        return source[before.start() if before else m.start() : m.end() + after.end()]
    return m[0]


# More than one modal in a clause can switch objects or recipients.
_MODAL = re.compile(
    r"不需要|无需|不必|不用|无须|必须|需要|禁止|不让|不允许|不得|允许|准许|不能|无法|不支持|未支持|支持"
)


def _modifies(tail, real, source):
    """A negative or obligation must modify the requested action itself."""
    tail = tail.lstrip("把将")
    if not tail:
        return False
    # Do not truncate “无需预约停车位” to “无需预约”. When the
    # object is fronted it still has to match independently in _check.
    proof = source.partition(real)[2]
    if tail.startswith("提前"):
        proof = re.sub(rf"^提前{_PERIOD}", "提前", proof)
    if len(proof) < 2:
        return False
    if tail.startswith(proof):
        return True
    action = _TOKEN.match(tail)
    if action and action.lastgroup == "alias":
        variants, rest = _CHOICES[action[0]], tail[action.end() :]
    elif tail.startswith("带"):
        variants, rest = ("携带",), tail[1:]
    else:
        return False
    return any((verb + rest).startswith(proof) for verb in variants)


def _check(core, s, opened):
    if not (time_fits(core, s) and direction_fits(core, s)):
        return ()
    if any(not literal_match(next(w for w in m.groups() if w), s) for m in _QUOTED.finditer(core)):
        return ()
    if (_RELATIVE.search(core) and _FINAL.search(s)) or (_FINAL.search(core) and _RELATIVE.search(s)):
        return ()
    items = []
    pos = 0
    guards = 0
    scoped = False
    negation = ""
    for token in _TOKEN.finditer(core):
        key = token.lastgroup
        raw = core[pos : token.start()]
        if not _literal(raw, s, opened or bool(negation)):
            return ()
        guards += len(raw)
        pos = token.end()
        term = token[0]
        if key == "glue":
            continue
        if key == "literal":
            unit = _EXTRA_UNIT.match(core, pos) if re.fullmatch(r"[-+]?\d+(\.\d+)?", term) else None
            if unit and not re.search(re.escape(term) + r"\s*" + unit[0].strip(), s):
                return ()
            if not literal_match(term, s):
                return ()
            guards += len(term)
            scoped = True
            continue
        if key == "alias" or (key == "need" and not opened):
            choices = _CHOICES.get(term, (term,))
            if term == "每月" and "多少钱" in core:
                choices = (*choices, "月费")
            question = opened and (
                _ACTION_SLOTS.search(core[: token.start()]) or re.search("需要$", core[: token.start()])
            )
            open_modal = (
                opened
                and term in ("允许", "准许", "支持")
                and (question or not _ACTION_SLOTS.search(core))
            )
            real = next(
                (
                    x
                    for x in (term, *choices)
                    if x in s
                    and (
                        not _NEG.search(s[: s.index(x)])
                        or open_modal
                        or (question and not _STRONG.search(term))
                        or (negation and negation + x in s)
                    )
                ),
                None,
            )
            if not real or (_MODAL.fullmatch(term) and not _modifies(core[pos:], real, s)):
                return ()
            guards += len(term)
            negation = real if re.match("不|禁止|无法|无需", term) else ""
            if (
                term != real
                and not open_modal
                and len(term) > 1
                and len(real) > 1
                and not (term == "每月" and real == "月费")
            ):
                items.append((term, real))
            continue
        real = _evidence(key, token, s, core)
        if real is None:
            return ()
        scoped = True
        if key == "method":
            phrase = core[token.start() :]
            if len(phrase) <= 14 and phrase[-2:] in real:
                items.append((phrase, real))
        elif key == "money":
            # Include the measured object instead of producing a dangling
            # “多少” or a truncated label such as the last two glyphs of a fee.
            header = re.split("的|，|、", core[: token.start()])[-1]
            scope = (header + term).strip()
            items.append((scope, s))
        elif key not in ("open", "need"):
            items.append((term, real))
    rest = core[pos:]
    if not _literal(rest, s, opened or bool(negation)) or guards + len(rest) < 3:
        return ()
    if not scoped and opened and re.search(r"(?:还要|要|能)[\u3400-\u9fff]{2,}$", core):
        scoped = bool(_OPEN_EVIDENCE.search(s) or re.search("收费|免费|付费", s))
    if not scoped and not _STRONG.search(core):
        return ()
    # Keep every qualifier on the first pair. Extra links only point to
    # changed wording and verbatim value/role witnesses, never generated text.
    return tuple(dict.fromkeys([(core, s), *items]))[:10]


def align(query: str, text: str) -> tuple[tuple[str, str], ...]:
    """Return only verbatim proof pairs. The first pair carries the complete
    scope. Further pairs explain wording inside it, never use them alone.
    An empty tuple means insufficient support under this limited grammar.
    """
    if (
        not isinstance(query, str)
        or not isinstance(text, str)
        or not 1 <= len(query) <= 160
        or not 1 <= len(text) <= 320
    ):
        return ()
    phrasing = _INTRO.sub("", query.strip()).rstrip("？?。").strip()
    core = _META.sub("", phrasing).strip()
    if not core or _COMPETING.search(text) or _UNSETTLED.search(text):
        return ()
    opened = bool(_OPEN.search(core) or phrasing in (core + "吗", core + "不"))
    # Never drop an unparsed rider after a comma. The only permitted
    # join keeps a short explicit condition or attribution with its body.
    sentence = text.strip().rstrip("。").strip()
    if len(sentence) < 3 or _SCISSOR.search(sentence):
        return ()
    clauses = _SPLIT.split(sentence)
    if len(clauses) > 1 and not (len(clauses) == 2 and _PREFACE.search(clauses[0])):
        return ()
    if len(_MODAL.findall(sentence)) > 1 or sum(1 for _ in _links(sentence)) > 1:
        return ()
    hit = _check(core, sentence, opened)
    if hit and opened and phrasing.endswith(("吗", "不")):
        hit = ((phrasing, sentence), *hit[1:])
    return tuple(dict.fromkeys(hit))
