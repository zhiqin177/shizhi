"""Local passage selection after access control and recall.

Offsets always address the caller's exact body. Scores compare usefulness for
the current request, not truth or citation eligibility. No corpus state here.
"""

import hashlib
import re
from dataclasses import dataclass, replace
from functools import lru_cache, partial

from app.services import retrieval_claims, retrieval_dates, retrieval_forms, retrieval_paraphrase
from app.services.retrieval_choice import agrees_with_editions, narrower_subject, requested_editions
from app.services.retrieval_match import _FOLLOWS as _SUPPORT_CONTINUATION
from app.services.retrieval_match import _compile, local_evidence, needs_predicate, price_phrase
from app.services.retrieval_types import Passage, Plan

_LIMIT = 320
_CONTEXT_GAP = 4
_DIRECT = 14
_EXACT_BONUS = 5
_ORDER_BONUS = 2
_RESULT_BASE = 52
_HEADING = re.compile(r"^(#{1,6})\s+|^第[一二三四五六七八九十百\d]+[章节篇]|^【[^】]+】$")
_QUESTION = re.compile(
    r"^(?:问(?:题)?\d*|q\d*|question)\s*[:：]|[?？]$|是否|能否|可否|需不需要|能不能|可不可以|要不要|"
    r"由(?:谁|哪|何部门|何单位)|是谁|交给谁|谁(?:可|能|有权|来|负责|经办|办理|承担|支付|垫付)|"
    r"哪(?:一?个|位|些|几|种|一?方|一?部门)|"
    r"(?<!任)何(?:时|人)|为何|什么(?!都|也|时候都)|如何|怎样|怎么|周几|"
    r"(?:负责|承担|支付)还是|还是.{1,20}(?:负责|承担|支付|审核|办理|允许)|"
    r"(?:吗|嘛|呢|几点|多久|多少|哪里|哪儿|何处|何日|哪天)[。！!]*$|"
    r"(?:在哪|从哪|哪里|哪儿|何处)(?:上车|下车|乘车|办理|申请|操作)|(?:能|可)[^，。!?]{1,20}不[。！!]*$",
    re.I,
)
_ANSWER = re.compile(r"(?:^|[?？]\s*)(?:答(?:复|案|题)?\d*|回答|a\d*|answer)\s*[:：]", re.I)
_DIVIDER = re.compile(r"[-|: \t]+")
_OUTLINE = re.compile(
    r"提纲|大纲|问卷|提问清单|问题清单|访谈题|问题列表|访谈指南|模板|模版|范本|样板|纲要|(?:^|[ #|｜])目录(?:$|[:：])|报告框架|outline|template|questionnaire"
)
_PLAN = re.compile(
    r"(?<![模虚仿比])拟(?=由|让|交给|交由|可|不|从|自|收|发|开|闭|休|暂|停|退|办|调|延|保|设|变|恢复)|仅供讨论|讨论稿|可行性(?:分析|研究|报告)|"
    r"原定由|的方案(?=[。！\s]|$)|计划|草案|提议|提案|建议|打算|考虑由|准备(?:由|做|于|测|实测|验证|调研|访谈|进行|开展|对|在|用|开始)|"
    r"预期|预计|预估|拟(?:议|为|在|于|定|做|测|开展|验证|对|将|用|实|支持|允许|提供|改|限制|启用|增加)|"
    r"目标(?:为|是|值|[:：])|假设|期望|设想|或将|有望|正在(?:考虑|讨论|研究|规划|评估)|"
    r"只列问题|待收集|未收回|有待|尚待|明天|将(?:要|于|会|在|进行|实测|测试|验证)|下(?:周|月|一步)|待(?:测|验|实|补|定|查|确认|收集|复核|测试)|"
    r"尚未(?:进行|测|实|完|验证|得)|未(?:实测|测试|验证|开展|进行|完成测试)|"
    r"(?:暂无|尚无|还没有|没有)(?:结果|结论|数据|实测)|测试方案|实验方案|设计方案|"
    r"(?:结果|数据|结论)(?:目前)?(?:尚无|暂无|没有|待定)(?=[。！？，,；\s|]|$)|"
    r"\b(?:planned|planning|proposal|proposed|expected|to be tested|todo|will)\b"
)
_UNCERTAIN = re.compile(
    r"待(?:证实|确认|公布|通知|查询|答复|回复|回函|议)|未(?:[获被经](?:证实|确认|核实)|公布|通知|发布)|"
    r"没(?:有)?(?:确定|决定|敲定)|另行通知|讨论中|不明(?!显)|未知|不详|无资料|或可|或许|或为|大概|据传|听闻|有人说|"
    r"未(?:指定|指派|分配|拍板|调查|查证)|还没定|(?:没(?:有)?|未)查(?:明|出(?=原因|[。！；，\s]|$)|清)|"
    r"待(?:调查|排查|查明|核对|核查|核准|批)|"
    r"(?:尚|仍|正|还)在(?:调查|排查|核实|核查|复核|确认|商议|分析|查|征求意见)|"
    r"待[\w·-]{1,12}(?:确认|批准|审批|批复|核实)(?=[。，,；\s]|$)|"
    r"(?:调查|核实|确认|审批)中|请确认|存疑|提出疑问|或由|不知道|"
    r"假如|(?:如果|若)[^，,。；;]{0,18}(?:由|将)[^，,。；;]{1,32}[。！!]*$|(?:说法|消息|来源)不可靠|"
    r"传闻|传言|网传|据说|听说|可能|猜测|推测|据称|据悉|尚不明确|不确定|尚无定论|"
    r"未(?:定|确定|敲定|明确|决定|核定|落实)|暂定|暂估|不保证|无法保证|"
    r"没有答案|尚无答案|没有依据|缺少依据|不清楚|资料不足|无法判断|未经?证实|未经?核实|无法确认|不能确认|未确认|待核实|无证据|没有证据|"
    r"(?:缺少|缺乏|没有|未|没|无)(?:经|见|找到|做过?|进行|完成|提供|获得|拿到)?(?:相关|可靠|有效|任何)?(?:实测|测试|依据|结论|数据)|"
    r"(?:未|没有|尚无|暂无)(?:确认|定论|明确答复|相关资料)|"
    r"(?:(?:仍需|还需|需要|尚需)(?:再|进一步)?|需进一步)(?:确认|核实|核查|查证|测试|实测|调查|评估|验证)|"
    r"(?:没有|缺乏|未见|尚无)[^。；，]{1,24}的(?:证据|依据)|(?:不|未)(?:讨论|涉及|说明|提及|披露)(?:实测|结果|数据)|"
    r"\b(?:alleged|rumou?rs?|reportedly|unconfirmed|unverified|possibly)\b"
)
# A measurement label, run identifier or explicit absence is not evidence
# of an outcome. Keep negative results (未通过, 未检出, 无改善) distinct.
_NO_READING = re.compile(
    r"(?:尚|暂|仍|还)?未(?:曾|能|完成)?(?:测定|测量|测(?=[。！？；，,、\s|]|$))|"
    r"(?:(?:尚|暂|仍|还)?未能?|没有|无法)(?:得出|形成|得到|获得|给出|提供|测出|测得|记录)"
    r"(?:明确|最终|有效)?(?:结果|结论|定论|读数|数据)|"
    r"(?:尚无|暂无|无|没有|缺少)(?:明确|最终|有效|正式|相关|可用)?(?:结果|结论|定论|读数|(?:实测)?数据)|"
    r"(?:原因|负责人|截止时间|结论|结果|读数|数据|数值|实测值|测量值|答案|答复)\s*(?:[:：为是]\s*)?"
    r"(?:目前|仍然?|暂时|尚)?(?:暂缺|空缺|缺失|空白|尚缺|不详|未知|未出(?!现)|未定|未填|未公布|未提供|未记录|未得出|未形成|"
    r"(?:暂无|尚无|还没有|没有|空|无|—+|-+)(?=[。！，,；\s|]|$))|"
    r"(?:^|[，,：:|\t])\s*(?:暂缺|空缺|暂无|未填|未记录|未提供)(?=[。！，,；\s|]|$)"
)
_SERIAL_NAME = r"(?:(?:场次|轮次|批次)(?:编号|号)?|记录号|档案号|编号|序号|场号|批号|号次)"
_SERIAL = re.compile(
    r"第\s*[零〇一二三四五六七八九十百千万\d]+\s*[场轮次批]|"
    rf"{_SERIAL_NAME}\s*[为是#：:]?\s*"
    r"(?:[A-Za-z_-]*\d[\dA-Za-z_.-]*|[零〇一二三四五六七八九十百千万]+)"
)
_SERIAL_COLUMN = re.compile(_SERIAL_NAME + "$")
_LABEL_ONLY = re.compile(
    r"(?:(?:实测|复测|测试|测量|试验|实验|检测|验证|调研|访谈|调查)(?:记录|结果|结论|报告|摘要|数据)?|结论|结果)$"
)
_MISSED_TARGET = re.compile(r"(?:未(?:能)?达(?:到)?|没有达到|达不到)(?:目标值?|预期)")

_MEASURE = re.compile(
    r"实测|复测|测得|测出|测量结果|测试结果|观察到|验证发现|验证结果|样本显示|数据显示|"
    r"实验发现|实验结果|调查发现|调研发现|访谈发现|访谈结果|结果表明|结果显示|"
    r"\b(?:measured|observed|tested|found|measurements?)\b"
)
_DECISION = re.compile(
    r"决定|拍板|定下|定为|定稿|已确认|已确定|已采纳|确认采用|结论是|确定为|敲定|选定|否决|取消|撤销|决议|决策"
)
_CONDITION = re.compile(
    r"(?:须先|需先|必须|前提是|仅限|只限|限于|无需|不得|禁止|不可以|才可|才能|方可)\S|"
    r"(?:仅在|只有|通过|满足|完成|取得).{1,64}(?:才|方|可用|可访问|生效)|"
    r"(?:后|时)(?:才|即|方|仅|可|会|自动|生效)|(?:上限|下限|限额|限制|期限)(?:为|是)|"
    r"(?:需要|可以|能够)(?!考虑|讨论|研究|调查|验证|测试|实测|评估|确认|核实|了解)\S"
)
# Descriptions of observable state transitions can carry evidence even when
# the topic is a separate short label and the outcome is qualitative.
_TRANSITION = re.compile(
    r"(?:后|时)(?:仍然?|只|仅)?(?:从|由|返回|显示|指向|跳至|跳到|继续|保留|恢复|转成|变为|无法|不能)|"
    r"(?:已|均|全部|最终)(?:无|改变|改为|改成|变为|变成|通过|失败|切换|转为|恢复)|"
    r"(?:实测|复测|测得|观察到)(?:未|无|不能|只|仍|仅)"
)
_RESULT = re.compile(
    r"(?:收费|付费|免费)(?:了|的|使用|开放)?(?=[。！!.,，；;]|$)|"
    r"(?:结论|结果[:：])(?![。\s，,;；:：|]*$)|反证|反例|证实|证伪|表明|结果为|验证通过|成功|失败|不成立|无效|"
    r"支持|允许(?!做的事|事项|范围|条件)|兼容|启用|已上线|已完成|已生效|已开放|已接入|已通过|已批准|已确认|已采纳|不能|无法|未能|并未|没有达到|达不到|不通过|未通过|"
    r"(?:达标|合格|通过(?:检测|测试|验收)?)(?=[（(。！？，,；\s|]|$)|符合(?:要求|标准|规范)|"
    r"达到目标|未达(?:预期|目标)|未检出|未检测到|未见改善|(?:无|没有)(?:明显|显著)?(?:改善|变化)|"
    r"不符合|没有通过|不适用|不允许|不满足|未达到|未发现|未改善|下降|降低|提升|提高|增加|减少|"
    r"\b(?:failed|passed|confirmed|conclusion|results?|unsupported)\b"
)
# A time or a service name on its own is not an opening schedule.
_BREAK = r"(?=[（(。.!！,，;；\s|]|$)"
_DAY = r"(?:(?:星期|礼拜|周)[一二三四五六日天末]|平日|工作日|休息日|节假日|假期|[每今][日天])"
_CLOCK = (
    r"(?:[零〇一二三四五六七八九十两\d]{1,3}[点时](?:半|[一二三四五六七八九十\d]{1,3}分?)?|"
    r"(?:[01]?\d|2[0-3])[:：][0-5]\d)"
)
_SERVICE = r"(?:开门|关门|开馆|闭馆|休馆|休息|开放|关闭|营业|歇业|停运|发车|入场|受理|办理)"
_SERVICE_TIME = re.compile(rf"{_SERVICE}(?:时间|时段|日期)")
_SCHEDULE = re.compile(
    rf"(?:{_DAY}|{_CLOCK})\s*(?:早上|上午|下午|晚上|起|才|不|照常|正常|正式|统一|对外|全天|停止|暂停|恢复){{0,3}}"
    rf"{_SERVICE}(?:一天|半天)?{_BREAK}|"
    rf"{_SERVICE_TIME.pattern}\s*(?:为|是|[:：])?\s*(?:{_DAY}|{_CLOCK})|"
    rf"(?:已经?|仍在|不|暂不|暂停|停止|恢复|尚未|不再|照常|正常)(?:对外)?{_SERVICE}{_BREAK}|"
    rf"(?:{_DAY}|日间|夜间)(?:都|均)?有[\w-]{{2,16}}{_BREAK}"
)
# A bounded modal and an action, a stated condition, or a state transition.
# Do not treat 可 inside a noun such as 许可证 or 可用性 as a verdict.
_ACTION = (
    r"(?:查阅|查看|阅读|浏览|编辑(?!性)|打印|转发|填写|撤回|变更|拍照|交回|"
    r"办理|受理|代办|代领|申请|申办|领取|补办|补发|发放|退还|退票|退款|预约|续期|延期|"
    r"转移|转让|转赠|转账|转出|转入|转借|兑换|租借|借阅|租用|使用|保留|保存|携带|提交|"
    r"登记|进入|入场|通行|登录|访问|下载|上传|导出|导入|修改|删除|查询|开通|支付|出示|归还|分享|取件|发货|收货|寄存|寄送|提货|取货)"
)
_CONSTRAINED = re.compile(
    rf"(?:限本人|无权|有权|不予|不再|不|未|暂停|停止|恢复|须|需|(?<!许)可|(?<![功可智])能)"
    rf"(?:(?:在|凭|通过|于|从)[^，,。！？；;|]{{1,20}}|现场|当场|线上|线下|直接|自行)?{_ACTION}|"
    rf"(?:凭|支持|持|仅限?|只在)[^，,。！？；;|]{{1,16}}{_ACTION}|"
    r"(?:提供|配备|配有|内置|设有|具备|获得)(?!情况|条件|方式|时间|问题|方法)[\w-]{2,24}(?=[，,。;；|\s]|$)|"
    r"(?:位于|设在|设于|在)(?:地下|负|地上|第)?[零〇一二两三四五六七八九十百\d]+(?:楼|层)(?=[，,。;；\s]|$)|"
    r"有[\w-]{1,16}功能(?=[，,。;；|\s]|$)|"
    r"(?:有效期|期限|保留期|保存期)(?:截至|至|为|到|[:：])\s*\w|"
    rf"(?:保留|保存|有效|受理)(?:至|到)\s*(?:{_DAY}|{_CLOCK}|月底|年底|\d+月)|"
    r"(?:已经?|目前|仍然?|现已|尚未|暂时?|逾期|到期)(?:即|自动|暂停)?(?:作废|失效|截止|停用|停办|售罄|缺货|损坏|关闭|暂停服务)|"
    rf"(?:暂不可用|不可用|已可用|已过期){_BREAK}"
)
_STOP = re.compile(
    rf"(?:在|从|由|于|改到)[^，,。！？；;|\s]{{1,20}}(?:上车|下车|乘车|发车|出发|上船|登车|候车){_BREAK}|"
    r"(?:(?:起点站?|终点站?|目的地|[上下乘候]车(?:点|地点|位置)|始发站)"
    r"(?:在|是|为|位于|设在|设于|改在|[:：])|终到|最后停靠)\s*[\w-]{1,24}(?=[，,。;；|\s]|$)"
)
# A task actually assigned to a party, or a named party taking on a task.
# A department name or a heading such as “负责人” alone is not a claim.
_ROLE = re.compile(
    r"(?:[\w·-]{1,12}(?:组|部门|部|科|处|室|团队|中心|主管|经理|专员|人员|员|方|单位)|"
    r"主管|经理|公司|前台|财务|行政|客服|本人|买家|卖家|客户|收件人|寄件人|申请人|经办人)"
)
_UNANSWERED = re.compile(
    r"原因\s*(?:[:：为是]\s*)?(?:(?:尚无|暂无|没有|缺少)(?:可靠|明确)?(?:信息|说明)|"
    r"请(?:填写|填入|补充)|未说明|稍后说明|需核实|原因分析|"
    rf"(?:本月|{_DAY}|[零〇一二三四五六七八九十百千万两]+){_BREAK})"
)
_DUTY = re.compile(
    r"(?:由(?!于)|归|交给)\s*[\w·-]{1,16}?(?:负责(?!人)|经办|承办|处理|牵头|跟进|统筹|安排|保管|"
    r"审批|审核|复核|签字|提交|承担|负担|垫付|支付|分摊)|"
    rf"(?:交给|交由){_ROLE.pattern}{_BREAK}|(?:限|只供|仅供){_ROLE.pattern}(?:审核|审批|复核|{_ACTION})|"
    rf"(?:负责人|经办人|承担方|付款方)\s*(?:为|是|[:：])\s*{_ROLE.pattern}{_BREAK}|"
    rf"(?:^|[，,、而：:])\s*{_ROLE.pattern}(?:负责(?!人)|承办|承担|负担|垫付|分摊|支付(?!方式|渠道|流程|平台))(?:[\w·-]{{2,24}})?{_BREAK}|"
    rf"(?:费|费用|款项|成本)(?:(?:由)?{_ROLE.pattern})?(?:自理|自付){_BREAK}|"
    rf"(?:费|费用|款项|成本)由[\w·-]{{1,12}}出{_BREAK}"
)
# An action can take a record as its direct object, even though the same
# noun at the end of a title often signals a caption.
_RECORD_ACTION = re.compile(
    rf"(?:无权|有权|(?<!许)可|(?<![功可智])能){_ACTION}(?:记录|日志|档案){_BREAK}"
)
_REASON = re.compile(
    r"(?:原因(?:是|为|在于|[:：])|是因为|是由于|缘于)\s*[\u4e00-\u9fff]{2,}|"
    r"因[\w-]{2,24}所致|(?<=\w\w)(?:导致|由于|因为)[\u4e00-\u9fff]{2,}|"
    r"(?:^|[，,：:])\s*(?:因(?!为?何|素|此)|由于)[\w-]{2,28}[，,]\s*[\u4e00-\u9fff]{2,}"
)
_CALENDAR = re.compile(
    rf"{_DAY}|{_CLOCK}|\d{{4}}[-/.]\d{{1,2}}[-/.]\d{{1,2}}|\d{{1,2}}\s*月\s*\d{{1,2}}\s*日"
)
_DUE = (
    rf"(?:{_CALENDAR.pattern}|[本每]?(?:月初|月底|月末|年底|年末)|"
    rf"(?:每月|(?:\d{{4}}年)?\d{{1,2}}月)[一二三四五六七八九十\d]{{1,3}}[日号])"
)
_DEADLINE = re.compile(
    rf"{_DUE}\s*(?:上午|下午|下班)?(?:之?[前后]|起)?(?:统一|集中|开始|停止)?"
    r"(?:提交|上交|交回|寄回|送交|发放|受理|办理|申报|报送|截止)|"
    rf"截止(?:时间|日期)?\s*(?:到|至|为|是|[:：])?\s*{_DUE}"
)
_INSTRUCTION = re.compile(
    r"(?:将|把)[\w-]{2,24}(?:交至|交给|提交至|送至|寄至)[\w-]{2,24}|"
    r"在[\w-]{1,16}(?:页(?:面)?|界面|系统|平台)(?:中|上)?(?:点击|选择|打开|填写|输入)\S|"
    r"先[^。；;？?]{1,48}(?:再|然后|接着|随后)\s*[\w-]{1,32}|"
    r"(?:第一步|做法|方法|步骤)(?:是|为|[:：])\s*(?:将|把|按|先|从|打开|选择|点击|拷贝|插入|设置)\S|"
    r"(?:请|先|需)(?:在[^，,。;；]{1,18})?(?:点击|选择|打开|按下|创建|输入|切换|插入)\S|"
    r"(?:按住|按下|长按)[^。;；]{1,24}(?:直至|直到|即可)\S|"
    r"(?:打开|点击|进入|提交|登录)[^，,。;；]{1,24}(?:[，,]\s*|后)(?:选择|点击|输入|切换|按下|打开|找到|等待)\S"
)
_TOPIC_LABEL = re.compile(
    r"(?:可行性|可用性|事项|须知|条件|范围|时间|地点|方法|期限|登记表|统计表|讨论|说明|"
    r"职责|原因分析|话题|查询|标题|时间表|[上下]车点|终点站|记录|日志|编号|档案)(?:分析|清单|报告)?[。.:：]*$"
)
_AMOUNT = re.compile(
    r"半(?:个?小时|天|分钟|个月)|[¥￥]\s*\d|[零〇两一二三四五六七八九十百千万\d]\s*(?:块钱|公斤|[千毫]?克|升|公里|[千厘毫]米|平方米)|"
    r"(?:保留|保存|存放|有效期|时限|期限|限时|有效|不超过|耗时|用时|历时|时长)\s*(?:为|是|[:：])?\s*"
    r"[零〇两一二三四五六七八九十百千万\d]+\s*(?:日|年|时|分)|"
    r"[零〇两一二三四五六七八九十百千万\d]\s*(?:个?(?:工作日|自然日|小时|分钟|星期|天|周|百分点)|个月|[年日月]内)|"
    r"[零〇两一二三四五六七八九十百千万\d]\s*(?:千瓦时|瓦时|度电|[毫微纳]?秒|毫升|兆字节|米|千克|倍|元)|"
    r"(?:每次|最多|至少|仅限|只限|限[制定]为)\s*[零〇两一二三四五六七八九十百千万\d]+\s*(?:条|项|人|张|个|次|份|页|批)|"
    r"\d\s*(?:%|‰|倍|次|人|台|元|个|秒|分钟|小时|天|[mμ]?l|[毫微纳]秒|[千毫]?克|[千厘毫]?米|度|"
    r"[kmg]?hz|[kmgt]?i?b|[mnμ]?s|°[cf]|fps|rpm|[km]?g|mm|cm|db|w|v)(?![a-z])"
)
_METHOD = re.compile(r"方法|步骤|流程|操作|做法|教程|先.{1,50}再|第一步|^1[.、)]|how to|step \d")
_HISTORY = re.compile(r"当时|记录|往期|回顾|曾经|此前|原先|原话|纪要|之前|历史")
# Strip a distribution label/ordinal only from a title. In particular the
# numbers in a finding and a numbered issue or version are not copy ordinals.
_COPY = re.compile(
    r"^(?:【(?:转载|转发|副本)】|\[(?:转载|转发|副本)\]|"
    r"(?:[\u4e00-\u9fffA-Za-z]{1,15}(?:站|网|报|刊|号|社))?(?:转载|转发|副本)(?:[:：｜|·]|\s))\s*"
)
_COPY_SUFFIX = re.compile(r"\s*(?:[（(](?:转载|转发|副本)[)）]|[-_ ]?副本|(?:转载|转发)\d{0,3})$")
_SOURCE = re.compile(
    r"^[ \t]*(?:(?:原文出处|原文链接|原文来源|原文地址|原始出处|来源|出处)[ \t]*[:：]"
    r"|(?:转载自|转自|原载|摘自|源自)[ \t]*[:：]?)[ \t]*\S+",
    re.M,
)
_DISTRIBUTION = re.compile(
    r"(?:(?P<credit>[^，,。；;\r\n]+)[，,])?[ \t]*刊次(?:[ \t]+|[ \t]*[:：][ \t]*)"
    r"(?P<number>[0-9]{1,6})[。.]?[ \t]*"
)
_UNKNOWN_CREDIT = re.compile(r"未知|不详|未注明|待核|待确认|同上|匿名|暂无|无来源|[:：]无[。.]?$")
_VERSION = re.compile(r"(?<![a-z0-9.])(?:v\d+(?:\.\d+)*|\d+(?:\.\d+)+)(?![a-z0-9.%])", re.I)
_MISSING = re.compile(
    r"^(?:答(?:复|案)?[:：]\s*)?(?:(?:暂无|没有|尚无|未收到|还没收到|未找到|未见|缺少|待补|尚未|未)"
    r"(?:回答|答案|答复|作答)|缺答|待回答)[。.!！]?$"
)
_COMPLETED = re.compile(
    r"(?:已(?:经|完成)?|现已|实际|后续|最终|经|本次|独立|重新)(?:的|经)?(?:实测|复测|测得|验证|确认|决定|观察)|"
    r"(?:实测|测试|复测|调查)(?:结果)?(?:显示|发现|表明|证实)|实际结果|最终结果|已通过|未通过|未达到目标"
)
_LEAD = re.compile(r"(?:如下|说明|数据|条件|记录|参数|范围|设置|对照|结果|结论|背景|[:：])[。.]*$")


_MODEL = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]+[-_])?[A-Za-z]+[-_]?\d[\w.+-]*", re.ASCII)
_SENTENCE = re.compile(r"[^。！？；!?;]+[。！？；!?;]*")
_QUALIFIER = re.compile(r"^(?:但|不过|仅(?:限|在|对)|除非|只(?:有|限|在)|前提是|适用条件)")
_TOKEN = re.compile(r"[A-Za-z0-9\s]")
_TOPIC = re.compile(r"[\w -]{2,16}。")


def _matcher():
    """Compile each query term on first use. Never keep matched document text."""
    predicates = {}

    def match(text, group):
        for number, word in enumerate(group):
            if word not in text and not _TOKEN.search(word):
                continue
            if word not in predicates:
                predicates[word] = _compile(word)
            if predicates[word](text):
                # Only used for tie-breaking. Source offsets always address raw slices.
                return max(0, text.casefold().find(word.casefold())), number == 0
        if (price := price_phrase(group)) and (hit := price(text)):
            return hit.start(), False
        return None

    return match


@dataclass(frozen=True, slots=True)
class _Part:
    start: int
    end: int
    text: str
    guarded: str = ""
    subject: str = ""


def _windows(body: str):
    """Cover single-line exports too. Overlap artificial cuts by ≥140 chars."""
    for line in re.finditer(r"[^\r\n]+", body):
        lo, end = line.span()
        while lo < end:
            hi = min(lo + _LIMIT, end)
            if hi != end:
                cut = max(body.rfind(mark, lo + 160, hi) for mark in "。！？；")
                if cut >= 0:
                    hi = cut + 1
            raw = body[lo:hi]
            if value := raw.strip():
                # Recheck artificial edges against the source. A cropped
                # negation, sign or model suffix must not create a match.
                guarded = (
                    ""
                    if lo == line.start() and hi == end
                    else body[max(line.start(), lo - 16) : min(end, hi + 16)]
                )
                yield _Part(lo, hi, value, guarded)
            if hi == end:
                break
            lo = hi if body[hi - 1] in "。！？；" else lo + 144


def _anchors(body, groups, labels, qa):
    """Find a concept that must occur in a sentence or its immediate lead."""
    if not groups or len(body) <= 3 * _LIMIT:
        return ()
    for group, label in zip(groups, labels, strict=True):
        # Titles/tags can supply terms, but outside Q&A they cannot be the
        # only match. For variable spelling or whitespace use the full scan.
        if label and (qa or len(groups) > 1):
            continue
        if all(len(word) > 1 and not _TOKEN.search(word) for word in group):
            return group
    return ()


def _parts(body: str, anchors=(), label=""):
    """Keep the sentence's own polarity and units. Preserve headers and table rows."""
    if anchors:
        if not any(word in body for word in anchors):
            return
        # Headings and tables can supply a match arbitrarily far away.
        # A repeated H1 is removed from the context below. It cannot
        # independently supply a match to a distant body paragraph.
        after = 0
        if label and body.startswith("# ") and 0 < (end := body.find("\n", 0, _LIMIT + 1)):
            if body[:end].lstrip("# ").strip() == label:
                after = end + 1
        if any(body.find(marker, after) >= 0 for marker in "#【章节篇|\t"):
            anchors = ()
    for window in _windows(body):
        if anchors:
            # Leave room for a prior lead, the full answer and any trailing
            # qualifiers. Never change the original window cuts or offsets.
            lo = max(0, window.start - 2 * _LIMIT - _CONTEXT_GAP)
            hi = window.end + _LIMIT + _CONTEXT_GAP
            if not any(body.find(word, lo, hi) >= 0 for word in anchors):
                continue
        text = window.text
        if (
            _HEADING.match(text)
            or "|" in text
            or "\t" in text
            or not re.search(r"[。！？；!?;].", text)
        ):
            yield window
            continue
        start = window.start + body[window.start : window.end].find(text)
        last = None
        for sentence in _SENTENCE.finditer(text):
            raw = sentence.group().strip()
            if not raw or raw == last:
                continue
            last = raw
            yield _Part(start + sentence.start(), start + sentence.end(), raw, window.guarded)


_FORMER = re.compile(r"过去|曾经|早先|原来|原先|以前|之前|当时|先前")
_PRESENT = re.compile(r"(?:但是?|不过|然而)?(?:现已|现在|如今|目前|当前|现行|不再)")
_CAPABILITY = re.compile(
    r"(?:仍然?|已经?|尚|暂|均|不再|不|没有|并不|不能|未|没|已不|暂不|仍不){0,3}"
    rf"((?:支持|允许|兼容|开放|提供|需要|必须|可以|能够|启用|免费|收费|[可能](?={_ACTION}))"
    r"[^。；！？!?;，,]{0,64})[。；;]*$"
)


def _correction(earlier, later):
    """Only a direct continuation about exactly the same capability supersedes it."""
    if not 0 <= later.start - earlier.end <= _CONTEXT_GAP:
        return None
    active = _PRESENT.match(later.text)
    if not active or not (new := _CAPABILITY.match(later.text, active.end())):
        return None
    former = _FORMER.search(earlier.text)
    if not former or not (old := _CAPABILITY.match(earlier.text, former.end())):
        return None
    if old[1] != new[1]:
        return None
    if later.end - earlier.start > _LIMIT:
        return later
    # Score only the current claim. Return both sentences as one untouched
    # slice and let the subject before the time marker supply context.
    return _Part(earlier.start, later.end, later.text, later.guarded, earlier.text[: former.start()])


def _readings(body, anchors, intent, label):
    parts = _parts(body, anchors, label)
    if intent == "history" or not any(word in body for word in ("现", "如今", "当前", "目前", "不再")):
        return parts

    def combined():
        last = None
        for part in parts:
            if last is not None:
                if updated := _correction(last, part):
                    last = updated
                    continue
                yield last
            last = part
        if last is not None:
            yield last

    return combined()


def _features(plan: Plan):
    groups = plan.groups + tuple((item,) for item in plan.must)
    if not groups and not plan.clarify:
        groups = tuple((word,) for word in plan.query.split())
    return tuple(
        words
        for group in groups
        if (words := tuple(dict.fromkeys(term for term in group if term.strip())))
    )


def _conflict(group, text):
    # A visible occurrence that failed the matcher's boundaries or polarity
    # cannot be rescued by the title. Also reject locally different models.
    word = group[0]
    return (
        any(term in text for term in group)
        or (_VERSION.fullmatch(word) and word[0].isdigit() and _VERSION.search(text))
        or (_MODEL.fullmatch(word) and _MODEL.search(text))
    )


# Context may name a measurement, but an explicitly different unit or
# journey endpoint in this sentence cannot stand in for that measurement.
_VALUE = r"[零〇两一二三四五六七八九十百千万\d]\s*"
_DIMENSIONS = (
    (
        re.compile(r"票价|价格|费用|金额|多少钱|收费标准"),
        re.compile(_VALUE + r"(?:元|块钱)|[￥¥]\s*\d"),
    ),
    (re.compile(r"耗时|时长|用时|多久"), re.compile(_VALUE + r"(?:秒|毫秒|分钟|小时|天|周)|半小时")),
    (re.compile(r"容积|容量|体积"), re.compile(_VALUE + r"(?:毫?升|立方米|[mM]?[lL]\b|[KMGT]i?B)")),
    (re.compile(r"重量|净重|多重"), re.compile(_VALUE + r"(?:[千毫]?克|公斤|[mk]?g\b)")),
)
_BOARD = re.compile(r"上车|乘车|起点|始发站")
_DESTINATION = re.compile(r"终点|终到|目的地|下车")
_WEEKDAY = re.compile(r"(?:周|星期|礼拜)([一二三四五六日天])")


def _different_detail(word, text):
    if day := _WEEKDAY.fullmatch(word):
        days = _WEEKDAY.findall(text.replace("天", "日"))
        return bool(days) and day[1].replace("天", "日") not in days
    if _BOARD.search(word):
        return bool(_DESTINATION.search(text) and not _BOARD.search(text))
    if _DESTINATION.search(word):
        return bool(_BOARD.search(text) and not _DESTINATION.search(text))
    for label, unit in _DIMENSIONS:
        if label.fullmatch(word):
            return not unit.search(text) and any(candidate.search(text) for _, candidate in _DIMENSIONS)
    return False


def _work_claim(text):
    return _DUTY.search(text) or _REASON.search(text)


def _service_claim(text):
    return (
        _SCHEDULE.search(text)
        or _STOP.search(text)
        or _CONSTRAINED.search(text)
        or _DEADLINE.search(text)
    )


def _separate_subject(text, title, groups):
    """Do not use a title to replace a stated subject before a local predicate."""
    cue = _service_claim(text)
    # Keep 支持 intact, including its preceding negation. In a continuation
    # such as 不支持批量导出, the prefix does not name another subject.
    if not cue or (cue[0].startswith("支持") and _SUPPORT_CONTINUATION.match(text)):
        return False
    head = re.sub(r"^(?:但(?:是)?|而|不过|然而|则|也)", "", text[: cue.start()].strip())
    return (
        bool(re.fullmatch(r"[\w·-]{2,24}", head))
        and head not in title
        and not any(word in head for group in groups for word in group)
        and not _CALENDAR.search(head)
        and not re.search(
            r"今日|本月|当前|目前|现在|通常|一般|仅|凭|(?<!支)持|在|从|按|经|已|前|后|时|期间|(?:暂|仍)不$",
            head,
        )
    )


def _wrong_duty(text, groups, match):
    """A heading may supply a task for '由…负责', not replace a stated one."""
    assigned = _DUTY.search(text)
    if not assigned and not any(_ROLE.fullmatch(g[0]) for g in groups):
        return False
    direct = [g for g in groups if match(text, g)]
    if len(direct) < len(groups):
        # A nearby question/title cannot stand in for a different department.
        if (assigned or _ROLE.search(text)) and any(
            _ROLE.fullmatch(g[0]) for g in groups if g not in direct
        ):
            return True
        if assigned and re.search(r"负责(?!人)[\w-]{2,}|[\w-]{2,}(?:由|交给|归)", text):
            if all(_ROLE.fullmatch(g[0]) for g in direct):
                return True
    clauses = re.split(r"[，,、而]", text)
    if len(clauses) == 1 or not direct:
        return False
    # Competing departments must name the requested actor and work together.
    # A continuation with no new actor can still qualify the first statement.
    duties = [c for c in clauses if _DUTY.search(c)]
    other = [c for c in clauses if c not in duties and _ROLE.search(c)]
    if len(duties) + len(other) > 1:
        duties.extend(
            c for c in other if _service_claim(c) or _CONDITION.search(c) or _RESULT.search(c)
        )
        return bool(duties) and not any(all(match(c, g) for g in direct) for c in duties)
    return bool(
        assigned
        and not any(match(c, g) for c in duties for g in direct)
        and not re.match(r"\s*(?:由|交给|归)", clauses[-1])
    )


def _relevance(part, groups, context, labels, qa, match, title):
    """Terms may be supplied by the title/heading, never by a distant paragraph."""
    if not local_evidence(groups, part.text):
        return None
    text = part.text
    if len(groups) > 1 and ("，" in text or "," in text):
        # A second service with an explicit subject cannot answer for the
        # first one. A continuation without a new subject stays attached.
        clauses = re.split("[，,]", text)
        local = [c for c in clauses if not _separate_subject(c, title, groups)]
        if len(local) != len(clauses) and any(
            match(text, group) and not any(match(c, group) for c in local) for group in groups
        ):
            return None
    positions = []
    exact = support = 0
    for group, labelled in zip(groups, labels, strict=True):
        if hit := match(text, group):
            if part.guarded and not match(part.guarded, group):
                return None
            positions.append(hit[0])
            exact += hit[1]
        elif _conflict(group, text) or needs_predicate(group[0]):
            return None
        elif (labelled or context) and _different_detail(group[0], text):
            return None
        elif context and match(context, group):
            # A document heading often names several releases. The closest
            # section containing a model or version narrows that scope.
            if _MODEL.fullmatch(group[0]) or _VERSION.fullmatch(group[0]):
                for heading in reversed(context.splitlines()):
                    if match(heading, group):
                        break
                    if _conflict(group, heading):
                        return None
            support += 1
        elif not labelled or _conflict(group, context) or re.match(r"[+−-]?\d", group[0]):
            return None
        elif not qa and group is groups[0] and _separate_subject(text, title, groups):
            return None
    if groups and not positions and not support and not qa:
        return None
    if _wrong_duty(text, groups, match):
        return None
    n = len(groups) or 1
    # A direct phrase and its word order can break ties. Repetitions cannot.
    direct = (_DIRECT * len(positions) + _EXACT_BONUS * exact + 8 * support) / n
    ordered = len(positions) >= 2 and positions == sorted(positions)
    # Prefer a hit with room for its polarity and units at artificial cuts.
    edge = min((min(pos, len(text) - pos) for pos in positions), default=0)
    return direct + _ORDER_BONUS * ordered, min(edge, 50)


def _is_lead(previous: _Part, current: _Part, groups, match) -> bool:
    """Keep an adjacent question or label without borrowing a separate finding."""
    gap = current.start - previous.end
    text = previous.text
    if not 0 <= gap <= _CONTEXT_GAP or len(text) > 150:
        return False
    if _QUESTION.search(text):
        return True
    if _ANSWER.search(current.text):
        return not (_NO_READING.search(text) or _work_claim(text))
    if _LEAD.search(text):
        return not (_UNCERTAIN.search(text) or _NO_READING.search(text))
    closed = text.endswith(("。", ".", ";", "；"))
    if len(text) > 30 or (closed and (gap or len(text) > 17 or not _TOPIC.fullmatch(text))):
        return False
    if (
        _AMOUNT.search(text)
        or _UNCERTAIN.search(text)
        or _RESULT.search(text)
        or _MEASURE.search(text)
        or _PLAN.search(text)
        or _NO_READING.search(text)
        or _service_claim(text)
        or _work_claim(text)
        or _INSTRUCTION.search(text)
    ):
        return False
    if not closed:
        return True
    # A topic in sentence form can introduce the next clause. In particular,
    # a number or a different measured quantity alone is not that connection.
    return bool(
        _TRANSITION.search(current.text)
        or _MEASURE.match(current.text)
        or _SCHEDULE.match(current.text)
        or _CONSTRAINED.match(current.text)
        or _STOP.match(current.text)
        or any(match(current.text, group) for group in groups)
    )


def _result_bonus(measured, finding, reply):
    return 6 * measured + 4 * finding + 2 * reply


def _may_improve(text, primary, qa, base, best, best_edge):
    """Bound lookup/fact with the same cues as _evaluate, assuming a finding."""
    folded = text.casefold()
    measured = bool(_MEASURE.search(folded))
    reply = qa or bool(_ANSWER.search(folded))
    ceiling = base + _result_bonus(measured, True, reply)
    if ceiling != best.score:
        return ceiling > best.score
    # A tie at this bound requires *every* group to match its first term
    # directly. Apply _matcher's exact tie-position rule, including when
    # a spelling/space variation matched but the folded term is absent.
    for term in primary:
        pos = max(0, folded.find(term))
        if min(pos, len(text) - pos, 50) <= best_edge:
            return False
    return True


def _observation(text, table):
    """Check each value against its own column without changing the quotation."""
    scheduled = False
    if table:
        sep = "|" if "|" in table else "\t"
        headers = table.split(sep)
        cells = text.split(sep)
        if len(cells) == len(headers):
            for i, name in enumerate(headers):
                if _SERIAL_COLUMN.search(name.strip()):
                    cells[i] = ""
                elif _SERVICE_TIME.search(name) and _CALENDAR.search(cells[i]):
                    scheduled = True
            text = sep.join(cells)
    return _SERIAL.sub(" ", text), scheduled


_PENDING_NOTE = re.compile(r"^\s{0,4}(?:尚|仍|还)?(?:待确认|未确认|未确定|待核实|待定)(?:[。！!]|$)")


def _gap_note(text):
    """A standalone status can immediately follow a measurement caption."""
    note = text.lstrip()
    if len(text) - len(note) > _CONTEXT_GAP:
        return False
    if serial := _SERIAL.match(note):
        note = note[serial.end() :].lstrip(" ，,：:")
    return _NO_READING.match(note) or _PENDING_NOTE.match(note)


def _evaluate(text, intent, *, pending, reported, qa, table, following, date_decided=False):
    """Return a language cue, not a claim that a measurement was verified."""
    outline = bool(_OUTLINE.search(text))
    measured = bool(_MEASURE.search(text))
    decision = bool(_DECISION.search(text))
    data, scheduled = _observation(text, table)
    instructions = _INSTRUCTION.search(text)
    caption = _TOPIC_LABEL.search(text)
    finding = bool(
        scheduled
        or _RESULT.search(data)
        or (caption and _RECORD_ACTION.search(data))
        or _CONDITION.search(text)
        or _TRANSITION.search(text)
        or (not caption and (_service_claim(data) or _work_claim(data)))
        or instructions
    )
    amount = bool(
        _AMOUNT.search(data) or (table and re.search(r"\d", data) and not _CALENDAR.search(data))
    )
    if not measured and re.search(r"字数|页数|会议编号|档案编号", text):
        amount = False
    reply = bool(_ANSWER.search(text) or qa)
    missing = _NO_READING.search(text)
    evidence = text
    if missing and _COMPLETED.search(text, missing.end()):
        # Only a later explicit observation can resolve an earlier gap.
        tail = text[missing.end() :]
        observed = _SERIAL.sub(" ", tail)
        if (
            re.match(r"\s*[，,]\s*(?:但|而|现已|实际|已完成|最终|后续)", tail)
            and (_AMOUNT.search(observed) or _RESULT.search(observed))
            and not (_PLAN.search(tail) or _NO_READING.search(tail))
        ):
            evidence = text[: missing.start()] + " " + tail
            missing = None
    label_only = not (amount or finding or decision) and (
        data != text
        or caption
        or (reply and _CALENDAR.search(data))
        or _LABEL_ONLY.search(data.rstrip(" ，,。.:：;；|\t"))
        or ((measured or reported or reply) and _gap_note(following))
    )
    uncertain = (
        missing
        or label_only
        or _UNANSWERED.search(text)
        or _PENDING_NOTE.match(following)
        or _UNCERTAIN.search(evidence)
        or ("未找到" in text and not measured)
    )
    question = _QUESTION.search(text) and not _ANSWER.search(text)
    planned = not date_decided and _PLAN.search(_MISSED_TARGET.sub(" ", evidence))
    if (
        decision
        and re.search(r"已(?:确认|确定|敲定)|最终决定", text)
        and not re.search(r"计划|拟议|草案|预计|待确认", text)
    ):
        planned = False
    completed = bool(_COMPLETED.search(text)) and not planned
    if planned and (measured or finding):
        completed = any(
            re.match(r"\s*(?:但|而|现已|实际|已完成|最终|后续)", clause)
            and _COMPLETED.search(clause)
            and not _PLAN.search(clause)
            for clause in re.split(r"[，,。；;！？!?]", text)
        )
    if (outline or planned or pending) and (question or not completed):
        kind = "plan"
    elif uncertain or question:
        kind = "discussion"
    elif measured or finding or decision or reply or amount or reported:
        kind = "result"
    else:
        kind = "discussion"

    # Leave space between intent bands so an exact hit on an outline cannot
    # displace the answer when searching for a finding, and vice versa.
    if intent == "outline":
        base = 64 if outline else 58 if kind == "plan" else 21
    elif intent == "method" and kind == "result" and (instructions or _METHOD.search(text)):
        base = 66
    elif intent == "decision" and decision and kind == "result":
        base = 66
    elif intent == "history" and (reply or _HISTORY.search(text)):
        base = 64
    elif kind == "result":
        base = _RESULT_BASE
    elif kind == "discussion":
        base = 25 if uncertain or question else 32
    else:
        base = 12
    if kind == "result" and intent != "outline":
        base += _result_bonus(measured, finding or amount, reply)
    return kind, base


def _copy_title(title):
    return _COPY_SUFFIX.sub("", _COPY.sub("", title.strip())).strip()


def _fold(title, body, kind, repost):
    """Compare the full material, never just a matched excerpt or word set."""
    if len(body) > 32_768:
        return ""
    clean = _copy_title(title)
    material = body.strip()
    head, _, tail = material.partition("\n")
    if head.startswith("#") and head.lstrip("# ").strip() == title.strip():
        material = tail.strip()
    if not clean or not material:
        return ""
    attributed = _SOURCE.search(material)
    # Ignore only the distribution ordinal on an attributed repost. Keep
    # the credit, punctuation and full claim, even on a shared footer line.
    # A grouping suggestion makes no assertion about actual provenance.
    counter = False
    if repost and re.search(r"转载|转发", title):
        article, _, footer = material.rpartition("\n")
        if marker := _DISTRIBUTION.fullmatch(footer):
            credit = (
                _SOURCE.fullmatch(marker["credit"]) if marker["credit"] else _SOURCE.search(article)
            )
            if article.strip() and credit and not _UNKNOWN_CREDIT.search(credit[0]):
                start, end = marker.span("number")
                material = article + "\n" + footer[:start] + footer[end:]
                counter = True
    if not repost and not attributed:
        if kind != "plan" or not _OUTLINE.search(title + "\n" + material):
            return ""
        # Don't fold actual measurements included alongside a questionnaire.
        for line in material.splitlines():
            if (_MEASURE.search(line) or _RESULT.search(line) or _DECISION.search(line)) and not (
                _PLAN.search(line) or _QUESTION.search(line) or _OUTLINE.search(line)
            ):
                return ""
    # Preserve case (units), signs, punctuation, stance, scope, wording,
    # ordering and values. A title or the same attribution alone is insufficient.
    canonical = material.replace("\r\n", "\n")
    if kind == "plan" and not attributed:
        canonical = "\n".join(" ".join(line.split()) for line in material.splitlines() if line.strip())
    payload = f"{'counter:' if counter else ''}{len(clean)}:{clean}{canonical}".encode()
    return hashlib.sha256(payload).hexdigest()


_FEE_SCOPE = re.compile(
    r"试用|限时|体验期|首[次月年周]|前[一二两三四五六七八九十\d]+(?:天|日|周|个月)|"
    r"(?:免费|收费|付费)(?:版|用户|率|意愿|站)|下载|上传|导出|导入"
)


def _edition_clause(plan, part, groups, match):
    """Two self-contained claims can name the same product in different editions.

    Do not split qualifications or a clause that relies on an omitted subject.
    Retain original offsets and let the normal evidence checks judge the clause.
    """
    text = part.text
    if not groups or ("代" not in text and "版" not in text) or part.guarded:
        return part
    if any(token in text for token in ("|", "\t", "\n", "如果", "除非", "只有", "假如")):
        return part
    clauses = re.split(r"[，,]", text)
    if len(clauses) != 2 or not all(all(match(c, g) for g in groups) for c in clauses):
        return part
    # A trailing restriction can repeat the subject and action without
    # making an independent claim. It must remain attached to the first half.
    if _QUALIFIER.match(clauses[1].lstrip()) or not all(
        _RESULT.search(c) or _AMOUNT.search(c.casefold()) for c in clauses
    ):
        return part
    left, right = clauses
    first, second = narrower_subject(plan, left), narrower_subject(plan, right)
    if first == second:
        return part
    keep = right if first else left
    offset = part.start + (len(left) + 1 if first else 0)
    return replace(part, text=keep, start=offset, end=offset + len(keep))


def _prepare(plan: Plan):
    groups = _features(plan)
    editions = requested_editions(plan.query)
    date_target = retrieval_dates.requested(plan)
    status = retrieval_forms.status_question(plan.query) if plan.intent == "fact" else None
    billing = plan.intent in ("lookup", "fact") and any(
        "免费" in g or "收费" in g or "付费" in g for g in groups
    )
    # Only lookup/fact have no separate intent bonus. A result dominates
    # discussion and plan. Title/context support scores below direct terms.
    primary = (
        tuple(group[0].casefold() for group in groups)
        if not editions and plan.intent in ("lookup", "fact")
        else ()
    )
    base = _RESULT_BASE + _DIRECT + _EXACT_BONUS + _ORDER_BONUS * (len(groups) > 1)
    return groups, _matcher(), editions, date_target, status, billing, primary, base


def for_search():
    """Reuse query rules only during one scan. Never cache documents or results."""
    # A scan can use the original plan plus its topical and strict readings.
    # Each call owns its cache, even for concurrent scans of the same question.
    return partial(rank, _rules=lru_cache(maxsize=3)(_prepare))


def rank(
    plan: Plan,
    *,
    title: str,
    body: str,
    tags: tuple[str, ...] = (),
    category: str = "",
    missing: str = "",
    _rules=_prepare,
) -> Passage:
    """Rank one authorised, effective document. Never return generated text."""
    if missing or not body:
        return Passage(0, 0, 0.0, "missing")
    groups, match, editions, date_target, status, billing, primary, base = _rules(plan)
    label = title.strip()
    # Tags can retrieve the record, but never supply facts for a quotation.
    labels = tuple(match(label, group) for group in groups)
    qa = category == "question"
    headings = {}
    previous = table = table_lead = None
    best_edge = -1
    best = Passage(0, 0, 0.0, "missing")
    anchors = _anchors(body, groups, labels, qa)
    threshold = base + _result_bonus(False, True, qa)
    for part in _readings(body, anchors, plan.intent, label):
        text = part.text
        heading = _HEADING.match(text)
        cells = text.count("|") >= 2 or "\t" in text
        if heading:
            depth = len(heading[1] or "#")
            headings = {level: item for level, item in headings.items() if level < depth}
            headings[depth] = part
            table = previous = table_lead = None
            continue
        if _ANSWER.fullmatch(text):
            continue
        if _MISSING.fullmatch(text):
            previous = None
            continue
        if cells:
            if _DIVIDER.fullmatch(text):
                continue
            if not table:
                table = part
                table_lead = previous
                previous = None
                continue
        else:
            table = table_lead = None

        if not cells and ("，" in text or "," in text) and ("版" in text or "代" in text):
            # A window's text may be stripped, while offsets still refer to its leading spaces.
            if body[part.start : part.end] == text:
                part = _edition_clause(plan, part, groups, match)
                text = part.text

        # Skip scoring only. This sentence can still extend the winner's
        # qualifiers or introduce a later answer.
        relevance = None
        if (
            not primary
            or best.score < threshold
            or _may_improve(text, primary, qa, base, best, best_edge)
        ):
            parent = table or (next(reversed(headings.values())) if headings else None)
            lead = table_lead
            if previous and _is_lead(previous, part, groups, match):
                lead = previous
            # A repeated title is metadata, not a second topical signal in the
            # body. It may still identify the type of document (e.g. a proposal).
            context = ""
            if headings or table or lead:
                context = "\n".join(
                    piece.text
                    for piece in (*headings.values(), table, lead)
                    if piece
                    and not (piece is headings.get(1) and piece.text.lstrip("# ").strip() == label)
                )
            if part.subject:
                context += "\n" + part.subject
            if editions and not agrees_with_editions(editions, text, context):
                previous = None
                continue
            relevance = _relevance(part, groups, context, labels, qa, match, label)
        if relevance is not None:
            points, edge = relevance
            inherited = context if qa else label + "\n" + context
            inherited = inherited.casefold()
            pending = (
                _OUTLINE.search(inherited)
                or _PLAN.search(inherited)
                or re.search(r"未确认|未确定|暂定|核实中", inherited)
            )
            reported = _MEASURE.search(inherited) and re.search(
                r"已|后|通过|完成|[为是有]|实际|最终", text
            )
            filled = bool(status and retrieval_forms.stated(plan, status["field"], text))
            following = body[part.end : part.end + _LIMIT]
            dated, decided = None, False
            if date_target:
                extra = retrieval_dates.attach_correction(date_target, text, following)
                if extra and part.end + extra - part.start <= _LIMIT:
                    part = replace(part, end=part.end + extra)
                    text = body[part.start : part.end].strip()
                    following = body[part.end : part.end + _LIMIT]
                adjacent_lead = (
                    lead.text
                    if lead
                    and part.end - lead.start <= _LIMIT
                    and not body[lead.end : part.start].strip()
                    else ""
                )
                decided = retrieval_dates.confirmed_decision(date_target, text)
                dated = retrieval_dates.classify(
                    date_target, text, following, lead=adjacent_lead, decided=decided
                )
                if dated and not retrieval_dates.month_matches(plan.query, text):
                    dated = False
            kind, weight = _evaluate(
                text.casefold(),
                plan.intent,
                pending=pending,
                reported=reported or filled or dated is True,
                date_decided=decided and dated is True,
                qa=qa,
                table=table.text if table else "",
                following=following,
            )
            limited = (
                billing
                and kind == "result"
                and any(
                    marker not in plan.query for marker in _FEE_SCOPE.findall(inherited + "\n" + text)
                )
            )
            note = following.lstrip()
            adjacent = len(following) - len(note) <= _CONTEXT_GAP
            restriction = _SENTENCE.match(note) if adjacent and _QUALIFIER.match(note) else None
            if kind == "result" and (
                dated is False
                or (status and not filled)
                or (not status and retrieval_forms.lacks_value(plan, text))
                or narrower_subject(plan, text, inherited)
                or (restriction and narrower_subject(plan, restriction[0]))
            ):
                limited = True
            score = weight + points
            if limited:
                # Keep the exact quote for navigation without endorsing its use as proof.
                score = min(32.0, score)
                kind = "discussion"
            if (score, edge) > (best.score, best_edge):
                start = part.start
                # A standalone date names its own subject. Omit an unrelated
                # label only after checking all inherited limits and editions.
                if (
                    dated is True
                    and lead is previous
                    and lead
                    and _TOPIC.fullmatch(lead.text)
                    and not _QUALIFIER.match(lead.text)
                    and not any(match(lead.text, group) for group in groups)
                    and all(match(text, group) for group in groups)
                ):
                    lead = None
                for prefix in (parent, lead, *reversed(headings.values())):
                    if prefix and part.end - prefix.start <= _LIMIT and prefix.end <= start:
                        if prefix is table or not body[prefix.end : start].strip():
                            start = prefix.start
                candidate = Passage(start, part.end, score, kind, related=limited)
                # A strongly worded mention of a different actor can outscore
                # the evidence elsewhere in this report. Veto that passage
                # before promoting it, so other readings remain eligible.
                if start or part.end < len(body):
                    candidate = retrieval_claims.bind(plan, body, candidate)
                    if retrieval_paraphrase.disavowed(body[start : candidate.end]):
                        candidate = replace(candidate, score=0.0, end=0)
                if not candidate.end and not best.end:
                    best = replace(best, rejected=True)
                if candidate.end and (candidate.score, edge) > (best.score, best_edge):
                    best_edge = edge
                    best = candidate
        if (
            0 <= part.start - best.end <= _CONTEXT_GAP
            and best.start < best.end
            and part.end - best.start <= _LIMIT
            and (_QUALIFIER.match(text) or _gap_note(text))
            and not body[best.end : part.start].strip()
        ):
            best = replace(best, end=part.end)
        previous = None if cells else part

    if not best.end:
        return best
    repost = _copy_title(label) != label
    score = best.score - (10 if repost else 0)
    return replace(best, score=score, fold=_fold(title, body, best.kind, repost))
