"""Recognise local agent approval dialogs, never infer consent from their contents."""

import json
import re
import unicodedata

# Read named discriminators only. Ordinary messages can also carry a permission
# mode, a tool name or an approval ID. None of those make the text a dialog.
_EVENT = re.compile(
    r"(?:(?:exec|commandexecution|applypatch|filechange|tool|mcp|sandbox|network)?"
    r"(?:approval|permissions?)(?:request|response|decision|result|prompt|reply|denied|granted)"
    r"|(?:permissions?|commandexecution|filechange|tool|exec)?request(?:approval|permissions?)|(?:tool|command)confirmation)"
)


def approval_event(*rows) -> bool:
    for row in rows:
        if isinstance(row, list):
            # Text blocks can have their own discriminator. Ignore tool blocks
            # that were already excluded from the public text.
            if any(
                approval_event(b)
                for b in row[:512]
                if isinstance(b, dict)
                and b.get("type") in ("text", "input_text", "output_text", "plain_text")
            ):
                return True
            continue
        if not isinstance(row, dict):
            continue
        for obj in (row, row.get("metadata")):
            if not isinstance(obj, dict):
                continue
            if obj.get("sandbox_permissions") == "require_escalated" and isinstance(
                obj.get("justification"), str
            ):
                return True
            for key in (
                "type",
                "kind",
                "subtype",
                "event_type",
                "eventType",
                "message_type",
                "messageType",
            ):
                value = obj.get(key)
                if (
                    isinstance(value, str)
                    and len(value) < 80
                    and _EVENT.fullmatch(re.sub(r"[-_./ ]", "", value.casefold()))
                ):
                    return True
            if any(
                obj.get(key) is True
                for key in (
                    "isApprovalRequest",
                    "isPermissionRequest",
                    "is_approval_request",
                    "is_permission_request",
                    "isApprovalResponse",
                    "isPermissionResponse",
                    "is_approval_response",
                    "is_permission_response",
                )
            ):
                return True
    return False


# Keep SQL projections and the work per message bounded. Look for a direct
# request/decision, not a keyword such as "权限", "允许" or "permission".
WINDOW = 2048
_TAG = re.compile(
    r"^<(?:permissions? instructions|(?:[a-z]+_)?(?:approval|permission)_(?:request|response|decision))(?:\s[^>]{0,160})?>"
)
_HEADING = re.compile(
    r"^(?:\[|【)?(?:权限(?:申请|请求|确认)|请求(?:授权|权限)|授权请求|操作确认|需要(?:你的?)?(?:授权|批准|审批)"
    r"|(?:exec(?:ution)? |tool |mcp )?(?:permission|approval) (?:request|needed|required))"
    r"(?:[]】:]|\s*$|\n)"
)
_EXPLAIN = re.compile(
    r"为什么|为何|如何|怎么|怎样|什么|哪些|哪种|区别|差异|是否安全|安全吗|有风险吗|有什么|会影响|影响吗|的风险|有何|有多|更好|支持吗|"
    r"意味着|取决于|的原因|原理|优缺点|利弊|机制|解释|适合吗|合理吗|合法吗|"
    r"\b(?:why|how|what|when|which|difference|mean|compare|explain|safe|without|risks?)\b"
)
_ACTION = (
    r"(?:访问|读写|读取|写入|修改|查看|列出|打开|执行|运行|启动|重启|安装|下载|上传|发送|联网|"
    r"连接|调用|使用|保存|编辑|创建|删除|更新|提交|推送|应用|继续|检查|扫描|查询|搜索|获取|"
    r"在(?:沙箱|当前|本机|本地|此|这)|对.{1,60}进行)"
)
_REQUEST = re.compile(
    r"^(?:(?:请(?:问|确认)?|确认)[ ,:]*)?(?:[你您]?是否(?:要)?|能否|可否|可以|能不能|[你您]愿意|要不要|要|请)?\s*"
    r"(?:"
    r"(?:允许|授权|批准|同意|许可|让|授予)\s*(?:让我|我|(?:这|该|此|本)(?:个|次|项)?(?:操作|请求|执行|命令|访问|应用|程序|工具|权限|修改|更改)|"
    r"(?:给|授予)|[a-z][a-z0-9 ._-]{0,40}(?:执行|运行|获取|使用|访问|读取|修改|写入|安装|连接)|"
    rf"(?:应用|程序|工具|助手)?{_ACTION})"
    rf"|(?:希望|想要|需要|要|想让|希望让|愿意让)我(?:先|继续|直接|现在|帮你|为你)?{_ACTION}"
    rf"|(?:执行|运行|应用|信任)(?:这|该|此|本|下面|以下)(?:个|次|项|些)?(?:命令|操作|修改|文件|目录|文件夹|更改|工作区)"
    rf"|我(?:能否|可否|可以|能不能|是否可以|是否能)\s*(?:先|继续|直接|现在|帮你|为你)?{_ACTION}"
    r"|确认(?:执行|运行|应用|继续|允许|授权|安装|提交|删除|发送|修改)"
    r"|(?:继续执行|继续操作|继续|批准|授权|允许|同意|放行|确认|授予权限)(?:吗|么)?[?]$"
    r")"
)
_ENGLISH = re.compile(
    r"^(?:do you trust (?:the files in |the authors of )?(?:this|these|the) |"
    r"(?:do you (?:want|wish)(?: me)? to|would you like(?: me)? to|shall i|may i|can i|could i|"
    r"can you|will you|please) (?:allow|approve|authorize|grant|trust|proceed|continue|run|execute|make (?:these|the following) edits|"
    r"apply|edit|write|access|read|open|connect|install|use|modify|delete|send|download|start|check|retry|re-?run)\b"
    r"|(?:allow|approve|grant permission to|trust) (?:this|these|the following|access|[\w.-]+ to)\b"
    r"|[\w.-]+ (?:wants|would like|needs (?:your )?permission) to (?:run|access|execute|read|edit|write|use|connect|make|modify)\b"
    r"|(?:proceed|continue|approve|allow|grant permission)\?)"
)
_DECISION = re.compile(
    r"(?:(?:是|否|好的?)[, ]*)?(?:(?:仅|只)?(?:本次|这次)?(?:允许|同意|批准|授权|拒绝|不允许|不批准|不再询问|以后不再询问|"
    r"允许一次|始终允许|总是允许|一直允许|总是拒绝|允许本次(?:访问|操作|执行)|允许这一次|仅此一次|已授权|已批准|已拒绝)(?:, ?(?:以后|下次)?不再询问)?"
    r"|(?:用户|你|您|我)(?:已(?:经)?)?(?:同意|允许|批准|拒绝|授权)(?:了)?(?:本次|此次|该)?(?:操作|请求|命令|执行(?:此命令|该命令)?)?"
    r"|(?:yes|no),? (?:and )?(?:proceed(?: \(y\))?|allow (?:once|always)|don['’]t ask again(?: for commands that start with .*)?|tell [\w.-]+ what to do differently)"
    r"|(?:allow|approve|deny|reject)(?: once| always| this time| for (?:this|the) session)?|always allow|permission (?:granted|denied)"
    r"|(?:you|user) (?:approved|rejected|denied) (?:the |[\w.-]+ to )(?:run|command|request|execution)\b.*)"
    r"[.!。? ]*"
)


# A product support question ("Can I run model X offline?") is not consent.
_FIRST_PERSON = re.compile(r"^(?:我(?:可以|能否|可否|能不能|是否可以|是否能)|(?:can|could|may) i )")
_SCOPE = re.compile(
    r"这个|这些|当前|本次|沙箱|沙盒|项目目录|文件夹|工作区|命令|运行测试|联网|权限|"
    r"\b(?:this|these|your|sandbox|folder|directory|workspace|command|tests|shell|bash|permission)\b"
)


def permission_turn(value: str) -> bool:
    """Pure classifier shared by research import and legacy reading views."""
    if not isinstance(value, str) or not value:
        return False
    prefix = value[:WINDOW]
    # Long prose without any question is not a consent dialog. An explicit
    # envelope/heading can still prefix an arbitrarily long command.
    if len(value) > WINDOW and "?" not in prefix and "？" not in prefix:
        start = unicodedata.normalize("NFKC", prefix[:160]).casefold().lstrip(" \t\r\n*>#•-")
        if not (_TAG.match(start) or _HEADING.match(start)):
            return False
    raw = unicodedata.normalize("NFKC", prefix).casefold().strip(" \t\r\n*>#•-")
    if not raw:
        return False
    if len(value) <= WINDOW and value.lstrip().startswith("{"):
        try:
            event = json.loads(value)
        except (ValueError, RecursionError):
            pass
        else:
            return approval_event(event)
    if _TAG.match(raw):
        return True
    text = " ".join(raw.split())
    if len(value) <= WINDOW and _DECISION.fullmatch(text):
        return True
    # A quoted permission string inside a design question is research.
    if _EXPLAIN.search(raw.partition("?")[0].split("\n", 1)[0]):
        return False
    # Dialogs may include a rationale, command, and multiple choice menu.
    # Do not take a quoted example or a separate follow-up as a new request.
    head, sep, tail = text.partition("?")
    if sep and _EXPLAIN.search(tail) and not tail.startswith((" reason:", " 原因:", " 理由:")):
        return False
    if _HEADING.match(raw):
        return True
    if _FIRST_PERSON.match(text) and not _SCOPE.search(head):
        return False
    if not sep and len(value) > WINDOW:
        return False
    if not sep and not re.search(
        r"(?:吗|么)$|^(?:[你您]?是否|能否|可否)|^please |\b(?:wants|needs|would like) to\b|^请(?:确认|批准|允许|授权|授予)",
        head,
    ):
        return False
    prompt = head.strip() + sep
    if _REQUEST.match(prompt) or _ENGLISH.match(prompt):
        return True
    # A rationale can precede the actual consent question.
    if re.search(r"授权|权限|批准|审批|沙箱|沙盒|允许|许可|permission|approval", head):
        last = re.split(r"[。!,;:]\s*", head)[-1].strip() + sep
        return bool(_REQUEST.match(last) or _ENGLISH.match(last))
    return False
