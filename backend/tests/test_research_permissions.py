"""Synthetic dialogs only. Exercise the normal import, resume and reading paths."""

import json
import sqlite3
from contextlib import closing

import pytest
import zstandard
from library_support import answer_message, call, grant, sync, user_message, wait, write_export
from test_app_discovery import choice, connect, write_history
from test_app_discovery import owner as owner
from test_reading_feed import dates, detail, page
from test_research import make_orca, mock_native
from test_research_readability import add_stored
from test_research_replay import offline

from app.models.library import Source
from app.repositories.owned import writing
from app.services.research import Message, digest, pair, question_only
from app.services.research_visibility import readable
from app.tools.conversations import signature
from app.tools.transcripts import messages

Q = "为什么语音输入需要单独授权？"
A = "语音输入要使用麦克风。单独授权可让用户只开启文字输入。"
P = "是否允许 Codex 执行以下命令？"
OTHER = "哪些因素影响听写准确率？"
ASKS = [
    P,
    "你是否允许我读取当前项目目录？",
    "是否同意授予此应用访问文件夹的权限？",
    "我需要你的授权才能继续。是否继续？",
    "需要提升权限才能运行此命令，是否批准？",
    "权限申请：是否允许执行该命令？\n1. 允许一次\n2. 始终允许\n3. 拒绝",
    "是否允许本次操作？",
    "你愿意让我在沙箱外运行测试吗？",
    "允许我访问这个目录吗？",
    "确认执行此操作吗？",
    "Do you want to allow Codex to run this command?",
    "Would you like to run the following command?\n\nReason: check\n\n$ ls",
    "Would you like to make the following edits?",
    "Do you want to proceed?",
    "Do you trust the files in this folder?",
    "May I access the project directory?",
    "Do you want to allow this action?",
    "Yes, and don’t ask again for commands that start with ls",
    "是，以后不再询问",
    "允许一次",
    "是否允许我执行 npm test 来验证修改？",
    "我可以运行测试吗？",
    "允许本次访问",
    "<permissions instructions>Allow?",
    "<approval_request>是否继续执行？</approval_request>",
    "需要你的批准才能在沙箱外继续。是否要我运行构建？",
    "是否允许我查看设计稿？",
    "你是否希望我访问网络以核对公开资料？",
    "Do you want me to run the tests outside the sandbox?",
    "Do you want to run this command with escalated permissions?",
    "Would you like me to check the file?",
    "Codex wants to run a command",
    "允许本次执行，以后不再询问",
    "> 是否允许我读取文件？\n\n仅允许这一次",
    "是否允许使用工具 Bash？",
    "是否批准此操作？",
    "是否允许执行命令 npm test？",
    "是否允许 Claude Code 修改这个文件？",
    "Permission request: Read files in this workspace?",
    "Allow access to this folder?",
    "请确认是否授予本次访问权限？",
    "要让 Codex 执行此操作吗？",
    "是否同意本次权限申请？",
    "需要我在沙箱外重新运行测试吗？",
]
REAL = [
    Q,
    "Codex 的权限申请机制是什么？",
    "应用应在何时申请相机权限？",
    "如何设计“允许一次”和“始终允许”？",
    "是否允许应用访问麦克风会影响哪些功能？",
    "是否允许跨域请求取决于什么？",
    "允许读取工作区安全吗？",
    "What does the approval prompt mean?",
    "Why does Codex ask for permission to run commands?",
    "How do I grant access to this folder?",
    "Can I access this service without permission?",
    "系统显示“是否允许我读取文件？”是什么意思？",
    "为什么会一直出现权限申请？",
    "是否允许跨域请求？",
    "是否允许用户随时撤销授权？",
    "如何判断是否允许在沙箱内访问网络？",
    "Permission denied 是什么意思？",
    "应用授权后仍然无法启动是什么原因？",
    "Can I use an offline model without microphone access?",
    "用户同意和法定授权的区别是什么？",
    "是否允许应用访问麦克风存在什么风险？",
]


def codex_row(role, content, **extra):
    kind = "input_text" if role == "user" else "output_text"
    return {
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": role,
            "content": [{"type": kind, "text": content}],
            **extra,
        },
    }


def codex_turn(*rows):
    records = [{"type": "turn_context", "payload": {"turn_id": "demo"}}, *rows]
    return pair(messages(records, "codex", "fiction", 0, pytest.fail), "codex")[0]


@pytest.mark.parametrize("prompt", ASKS)
def test_dialog_is_neither_a_question_nor_evidence(prompt):
    assert not question_only(prompt)
    assert not readable(prompt, A)
    request = codex_row("assistant", prompt)
    assert not codex_turn(codex_row("user", prompt), codex_row("assistant", "操作已经完成。"))
    (missing,) = codex_turn(codex_row("user", Q), request)
    assert missing.title == Q and not missing.body and missing.missing == "incomplete"
    (real,) = codex_turn(codex_row("user", Q), request, codex_row("assistant", A))
    assert real.body == A and not real.missing


@pytest.mark.parametrize("question", REAL)
def test_permission_as_research_topic_is_kept_even_without_an_answer(question):
    assert readable(question, A)
    (missing,) = codex_turn(codex_row("user", question))
    (real,) = codex_turn(codex_row("user", question), codex_row("assistant", A))
    assert question_only(question) == real.title == missing.title
    assert missing.missing == "no_answer" and real.body == A


def test_native_events_and_decisions_do_not_compete_with_final_answer():
    (real,) = codex_turn(
        codex_row("user", Q, metadata={"permission_mode": "default"}),
        {"type": "event_msg", "payload": {"type": "exec_approval_request", "message": OTHER}},
        {
            "type": "response_item",
            "payload": {"type": "mcp_approval_request", "role": "user", "content": OTHER},
        },
        codex_row("assistant", "仅用于操作的理由。", metadata={"type": "request_permission"}),
        codex_row("user", "仅这次", subtype="approval_response"),
        codex_row("assistant", P),
        codex_row("user", "允许一次"),
        codex_row("assistant", A, phase="final_answer"),
    )
    assert real.title == Q and real.body == A and not real.missing
    (conflict,) = codex_turn(
        codex_row("user", Q),
        codex_row("assistant", P),
        codex_row("assistant", A),
        codex_row("assistant", "语音输入不需要任何授权。"),
    )
    assert not conflict.body and conflict.missing == "ambiguous"


def test_do_not_bridge_an_unkeyed_user_decision_or_lose_the_real_question():
    rows = [
        Message("chat", str(i), role, text, i, i)
        for i, (role, text) in enumerate(
            [
                ("user", Q),
                ("assistant", P),
                ("user", "仅允许一次"),
                ("assistant", "这个回答不能回填前一轮。"),
                ("user", OTHER),
                ("assistant", "噪声影响准确率。"),
            ]
        )
    ]
    found = pair(rows, "orca")[0]
    assert [(r.title, r.body) for r in found] == [(Q, ""), (OTHER, "噪声影响准确率。")]
    assert question_only(P + "\n" + Q) == Q


def fixture_file(path, app, *, prompt=P, reply="批准执行。"):
    if app == "qwen":
        with closing(sqlite3.connect(path)) as db, db:
            for i, (role, text) in enumerate((("user", prompt), ("assistant", reply)), 10):
                db.execute(
                    "insert into messages values(?,?,?,?,?,?,?,?)",
                    (
                        str(i),
                        "s",
                        "A",
                        i,
                        role,
                        json.dumps([{"type": "text", "text": text}]),
                        1730000000 + i,
                        1730000000 + i,
                    ),
                )
        return
    data = path.read_bytes()
    if app == "deepseek":
        with zstandard.ZstdDecompressor().stream_reader(data) as reader:
            data = reader.read()
    rows = [json.loads(line) for line in data.splitlines()]
    if app == "codex":
        rows += [
            {"type": "turn_context", "payload": {"turn_id": "approval"}},
            codex_row("user", prompt),
            codex_row("assistant", reply),
        ]
    elif app == "gemini":
        rows[0]["messages"].extend(
            [{"type": "user", "content": prompt}, {"type": "gemini", "content": reply}]
        )
    else:
        u = {"role": "user", "id": "ctrl", "content": prompt}
        a = {"role": "assistant", "id": "result", "content": reply}
        if app == "claude":
            rows += [
                {"type": "user", "uuid": "ctrl", "message": u},
                {"type": "assistant", "uuid": "result", "parentUuid": "ctrl", "message": a},
            ]
        elif app == "workbuddy":
            rows += [
                {**u, "type": "message", "requestId": "permission"},
                {**a, "type": "message", "parentId": "ctrl"},
            ]
        else:
            assert app == "deepseek"
            rows += [{"type": "entry", "data": u}, {"type": "entry", "data": {"message": a}}]
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
    path.write_bytes(zstandard.ZstdCompressor().compress(text) if app == "deepseek" else text)


@pytest.mark.parametrize("app", ["codex", "claude", "workbuddy", "gemini", "deepseek", "qwen"])
def test_native_source_filters_dialog_and_syncs_once(owner, tmp_path, app):
    from test_app_discovery import ANSWER, QUESTION

    path = write_history(tmp_path / (app + "_history"), app)
    fixture_file(path, app)
    original = path.read_bytes()
    source = connect(owner, "gemini_cli" if app == "gemini" else app)["sources"][0]
    result = wait(owner, source["recent"])
    assert result["state"] == "done" and result["stats"]["filtered"] >= 1
    (item,) = call(owner, "library")["items"]
    assert item["title"] == QUESTION and ANSWER in item["excerpt"]
    assert call(owner, "sources")[0]["collected"] == {"total": 1, "answered": 1}
    assert sync(owner, source)["checked"] == 0 and path.read_bytes() == original


def test_orca_native_database_roles_and_absent_reply(user, tmp_path, monkeypatch):
    path = make_orca(tmp_path / "mock.sqlite")
    rows = [
        ("user", P),
        ("assistant", "允许一次"),
        ("user", Q),
        ("assistant", P),
        ("assistant", A),
        ("user", "是否同意授予此应用访问文件夹的权限？"),
        ("assistant", "同意"),
        ("user", OTHER),
        ("assistant", P),
        ("assistant", "允许一次"),
    ]
    with closing(sqlite3.connect(path)) as db, db:
        for i, (role, text) in enumerate(rows, 1):
            db.execute("update messages set role=? where id=?", (role, i))
            db.execute(
                "update messages_fts set user_text=?,assistant_text=? where rowid=?",
                (text if role == "user" else "", text if role == "assistant" else "", i),
            )
    original = path.read_bytes()
    mock_native(monkeypatch, "orca", path)
    stats = sync(user, grant(user, "orca"))
    assert stats["added"] == 2 and stats["missing"] == 1
    assert {x["title"]: x["excerpt"] for x in call(user, "library")["items"]} == {Q: A, OTHER: ""}
    assert path.read_bytes() == original


@pytest.mark.parametrize("kind", ["orca_export", "grok_export", "ai_file", "ai_folder"])
def test_export_control_metadata_and_missing_answer(owner, tmp_path, kind):
    rows = [
        user_message(P, "p"),
        answer_message("已确认。", "p"),
        user_message("是否使用本次设置？", "hidden", metadata={"message_type": "permission_request"}),
        user_message(Q, "q"),
        answer_message("这是一个模拟的控制事件。", "q", kind="tool_approval_request"),
        answer_message(A, "q"),
        user_message(OTHER, "m"),
        answer_message(P, "m"),
    ]
    path = write_export(tmp_path / "fictional.json", rows)
    original = path.read_bytes()
    if kind.startswith("ai"):
        src = connect(owner, choice(path if kind == "ai_file" else tmp_path))["sources"][0]
        stats = wait(owner, src["recent"])["stats"]
    else:
        src = grant(owner, kind, path)
        stats = sync(owner, src)
    assert stats["added"] == 2 and stats["missing"] == 1
    assert {x["title"]: x["excerpt"] for x in call(owner, "library")["items"]} == {Q: A, OTHER: ""}
    assert path.read_bytes() == original and sync(owner, src)["checked"] == 0


def test_archive_preserved_with_consistent_reading_projection(user):
    ids = add_stored(user, [(Q, P), (P, "批准执行。"), (OTHER, A)])
    archive = call(user, "library")["items"]
    assert len(archive) == 3
    assert call(user, "library", readable_only=True, missing=True)["items"][0]["id"] == ids[0]
    first = page(user, section="research", limit=1)
    item = first["items"][0]
    assert item["id"] == ids[0] and item["missing"] == "incomplete" and not item["summary"]
    target = detail(user, item["key"], snapshot=first["snapshot"], section="research")
    assert not target["body"] and target["next"]["key"] == "entry:" + ids[-1]
    assert sum(x["count"] for x in dates(user)["days"]) == 2
    assert call(user, "library")["items"] == archive and not user.calls and not user.accounts.calls


@pytest.mark.parametrize("version", [5, 6, 7])
def test_saved_offset_includes_old_prompt_but_does_not_import_next_control(paths, tmp_path, version):
    events = [
        user_message(P, "old"),
        user_message(P, "next"),
        user_message(Q, "topic"),
        answer_message(A, "topic"),
        user_message(OTHER, "missing"),
        answer_message("仅供用户选择。", "missing", metadata={"isApprovalRequest": True}),
    ]
    path = write_export(tmp_path / "resume.json", events)
    key = digest("orca_export", path.name)
    with offline(paths) as u:
        src = grant(u, "orca_export", path)
        with writing(u.client.app.state.db) as db:
            row = db.get(Source, src["id"])
            sig, _ = signature(path)
            row.checkpoint = {key: dict(qa=version, signature=sig, grant=row.version, next=1)}
    with offline(paths) as u:
        stats = sync(u, src)
        assert stats["added"] == 2 and stats["filtered"] == 1 and stats["missing"] == 1
        assert {x["title"]: x["excerpt"] for x in call(u, "library")["items"]} == {Q: A, OTHER: ""}
        assert sync(u, src)["checked"] == 0


def test_long_legacy_prompt_does_not_reappear_in_search(user):
    # Content can be longer than the limit at which ranked search supplies a new excerpt.
    dialog = P + "\n原因：核对虚构红杉项目的构建结果。\n$ demo " + "case " * 90
    (key,) = add_stored(user, [(Q, dialog)])
    term = "虚构红杉"
    assert call(user, "library", q=term)["total"] == 1
    assert call(user, "library", q=term, readable_only=True)["total"] == 0
    assert not page(user, section="research", q=term)["items"]
    (hit,) = call(user, "library", q="语音输入", readable_only=True)["items"]
    assert hit["id"] == key and not hit["excerpt"] and hit["missing"] == "incomplete"
    assert call(user, "library/" + key)["body"] == dialog


def test_old_approval_is_not_an_answer_source_even_when_the_body_matches(user):
    from test_library_ask import ask

    from app.core.config import OWNER
    from app.services import library_ask

    (key,) = add_stored(user, [(P, "橙杉社第一天剪好了八张窗花。")])
    record = call(user, "library/" + key)
    with user.state.db() as db:
        assert library_ask._original(db, OWNER, key, record["version"], None) is None
    assert not ask(user, "橙杉社第一天剪了几张？")["items"]
    assert call(user, "library/" + key) == record


def test_approval_text_does_not_mask_or_replace_a_human_correction(user):
    from library_support import consent

    (key,) = add_stored(user, [(Q, P)])
    path = "library/" + key
    before = call(user, path)
    assert before["body"] == P
    assert not detail(user, "entry:" + key)["body"]
    item = {"source": "research", "id": key, "version": before["version"]}
    assert call(user, "organizer/preview", "POST", 422, items=[item])["error"]["code"] == "no_answer"
    call(user, path, "PATCH", body=A, **consent(before))
    assert detail(user, "entry:" + key)["body"] == A
    assert call(user, "library", readable_only=True, missing=True)["total"] == 0


def test_chatgpt_active_path_skips_typed_decisions_without_looking_at_another_branch():
    from test_app_transcripts import decode

    def node(parent, role, text, **meta):
        return {
            "parent": parent,
            "message": {
                "author": {"role": role},
                "metadata": meta,
                "content": {"content_type": "text", "parts": [text]},
            },
        }

    data = {
        "current_node": "answer",
        "mapping": {
            "request": node(None, "user", P),
            "denied": node("request", "assistant", "用户拒绝了本次操作。"),
            "question": node("denied", "user", Q),
            "permit": node("question", "assistant", "这只是一个操作选择。", isPermissionRequest=True),
            "answer": node("permit", "assistant", A),
            "other": node("question", "assistant", "未选分支的内容。"),
        },
    }
    (item,) = decode(data)
    assert (item.title, item.body) == (Q, A)


@pytest.mark.parametrize(
    "fields",
    [
        {"metadata": {"message_type": "exec_approval_request"}},
        {"subtype": "fileChange/requestApproval"},
        {"kind": "mcp_approval_response"},
        {"metadata": {"type": "tool_permission_request"}},
        {"isPermissionRequest": True},
        {"sandbox_permissions": "require_escalated", "justification": "只核验本机虚构项目"},
    ],
)
def test_typed_message_is_not_research_without_any_trigger_words(fields):
    row = codex_row("user", OTHER, **fields)
    assert not codex_turn(row)
    (real,) = codex_turn(
        codex_row("user", Q), codex_row("assistant", "控制记录", **fields), codex_row("assistant", A)
    )
    assert real.body == A


def test_public_text_block_can_have_its_own_approval_metadata():
    control = codex_row("assistant", "此处是工具的操作说明。")
    control["payload"]["content"][0]["metadata"] = {"type": "approval_request"}
    (item,) = codex_turn(codex_row("user", Q), control, codex_row("assistant", A))
    assert item.body == A


@pytest.mark.parametrize(
    "question",
    [
        "我可以使用免费版吗？",
        "Can I run an offline language model on a laptop?",
        "如果不允许读取位置，会影响哪些功能？",
        "应用请求权限时用户为什么会拒绝？",
        "什么情况下应该允许应用访问麦克风？",
        "是否允许访问取决于哪种授权策略？",
        "是否允许执行命令的判断依据是什么？",
        "“Do you want to proceed?” 在授权界面是什么意思？",
    ],
)
def test_technical_discussion_is_not_a_request(question):
    (item,) = codex_turn(codex_row("user", question), codex_row("assistant", A))
    assert item.title and item.body == A and readable(item.title, A)


@pytest.mark.parametrize(
    "answer",
    [
        "允许一次只在当前操作生效，始终允许会延续到后续请求。",
        "用户拒绝后应用应该保留文字输入功能。",
        "系统会提示‘是否允许读取这个目录？’，用户可选择拒绝。",
        "授权失败时，先核对应用名，再检查系统权限。",
        "是否允许读取工作区？取决于用户的授权范围。",
        "The approval request is shown so the user can review the action.",
        "The message 'Permission denied' means the directory cannot be read.",
    ],
)
def test_real_explanations_are_not_receipts(answer):
    (real,) = codex_turn(codex_row("user", Q), codex_row("assistant", answer))
    assert real.body == answer and not real.missing


@pytest.mark.parametrize(
    "prompt",
    [
        "No, and tell Codex what to do differently",
        "Yes, proceed (y)",
        "是否允许本次操作",
        "允许本次操作",
        "用户已批准执行此命令。",
        "是否允许我在沙盒外执行这条命令？",
        "我需要你的许可才能执行下一步，是否继续？",
        "Do you want to allow this command to run outside the sandbox?",
        "是否允许我调用工具查询最新信息？",
        "是否授予此应用麦克风权限？",
        "Codex 请求批准执行以下命令，是否继续？",
        "该操作需要额外权限。你是否同意？",
        "请授予我在工作区写入文件的权限。",
        "请允许我读取这个文件。",
        "请批准运行此命令。",
        "请确认是否允许本次执行。",
        "你是否同意让我在终端运行测试？",
        "是否要执行以下命令？",
        "是否允许我在当前目录运行命令？\n1. 允许一次\n2. 始终允许\n3. 拒绝",
        "用户拒绝了本次操作。",
        json.dumps(
            {"sandbox_permissions": "require_escalated", "justification": "Can I run the command?"}
        ),
    ],
)
def test_additional_receipts_and_dialog_variants(prompt):
    assert not codex_turn(codex_row("user", prompt))
    (missing,) = codex_turn(codex_row("user", Q), codex_row("assistant", prompt))
    assert missing.title == Q and not missing.body and missing.missing == "incomplete"
