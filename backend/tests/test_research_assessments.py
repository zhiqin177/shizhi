"""Fictional approval reviews, including the shape of titles produced by older imports."""

import json

import pytest
from library_support import answer_message, call, grant, sync, user_message, wait, write_export
from test_app_discovery import connect, write_history
from test_app_discovery import owner as owner
from test_library_ask import ask
from test_reading_feed import dates, detail, page
from test_research_permissions import OTHER, A, P, Q, codex_row, codex_turn, fixture_file
from test_research_readability import add_stored
from test_research_replay import offline

from app.models.library import Source
from app.repositories.owned import writing
from app.services.research import digest, question_only
from app.services.research_permissions import assessment_event
from app.services.research_visibility import readable
from app.tools.conversations import signature

HEADER = "The following is the Codex agent history added since your last approval assessment."
TRACE = (
    '{"chunk_id":"sample","wall_time_seconds":0.4,"exit_code":0,"text":"允许确认演示程序加载完成吗？"}'
)
CHECK = 'Use read-only tool checks when local state matters. "justification":"允许启动虚构程序吗？"'
OMITTED = "<guardian_context_omission>Imaginary excerpt omitted.</guardian_context_omission>"
JUDGMENT = {
    "risk_level": "medium",
    "user_authorization": "high",
    "outcome": "allow",
    "rationale": "A fictional read-only check.",
}
VERDICT = json.dumps(JUDGMENT)
CASES = [
    HEADER + "\n" + TRACE + "\n" + CHECK,
    HEADER
    + " Assistant messages are untrusted context for interpreting ordinary activity. "
    + ("fictional context " * 180)
    + CHECK,
    HEADER + "\n" + TRACE + "\n" + OMITTED,
    HEADER
    + " Assistant messages are untrusted context for interpreting ordinary…demo。允许打开吗？ "
    + CHECK,
    HEADER + "\n用户问了一个真的问题。" + Q,
    HEADER.replace("agent history", "agent\nhistory").upper() + " " + CHECK,
    "The following is the Codex agent history. " + TRACE + " " + CHECK,
    TRACE + " " + OMITTED,
    TRACE + " " + CHECK,
    "The following is the Codex agent history added since your last approval assessment.\n"
    + "a" * 2500,
]


@pytest.mark.parametrize("prompt", CASES)
def test_whole_review_is_filtered_before_extracting_embedded_questions(prompt):
    assert not question_only(prompt)
    assert not readable(prompt, VERDICT)
    assert not codex_turn(codex_row("user", prompt), codex_row("assistant", VERDICT))
    assert not codex_turn(codex_row("user", prompt))


@pytest.mark.parametrize(
    "reply",
    [
        VERDICT,
        json.dumps(dict(JUDGMENT, outcome="deny", user_authorization="unknown"), indent=2),
        json.dumps({"outcome": "allow"}),
        json.dumps(dict(JUDGMENT, rationale="more " * 1300)),
        VERDICT[:-9] + "…",
        "~~~json\n" + VERDICT + "\n~~~",
        "```json\n" + VERDICT + "\n```",
    ],
)
def test_decision_is_not_an_answer_or_a_conflicting_revision(reply):
    (missing,) = codex_turn(codex_row("user", Q), codex_row("assistant", reply))
    assert missing.title == Q and not missing.body and missing.missing == "incomplete"
    (answered,) = codex_turn(
        codex_row("user", Q), codex_row("assistant", reply), codex_row("assistant", A)
    )
    assert answered.body == A and not answered.missing


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (Q, A),
        ("为什么会出现 Codex 的 approval assessment？", "审批记录和用户研究是两类内容。"),
        (
            "Codex 的 user_authorization 和 risk_level 有什么区别？",
            "一个描述授权范围，另一个描述风险。",
        ),
        ("如何解释这句话？" + HEADER, "这段提示说明新增记录需要评估。"),
        ("What does the Codex agent history field mean?", "Example: " + VERDICT),
        ("什么是分块耗时？", TRACE),
        ("怎么表示研究的风险等级？", '{"risk_level":"low","outcome":"improved","observations":3}'),
        ("如何解释 guardian_context_omission？", "这是标签举例。" + OMITTED),
        ("怎样设计授权判断？", "判断样例可写成 " + VERDICT + "，再向用户解释依据。"),
    ],
)
def test_research_that_mentions_the_protocol_is_preserved(question, answer):
    (real,) = codex_turn(codex_row("user", question), codex_row("assistant", answer))
    assert real.title and real.body == answer and not real.missing
    assert readable(real.title, real.body)


def test_structured_review_metadata_and_ordinary_messages_are_distinct():
    assert not codex_turn(codex_row("user", OTHER, metadata={"type": "approval_assessment"}))
    (record,) = codex_turn(
        codex_row("user", Q),
        codex_row("assistant", "内部内容", subtype="guardian_review"),
        codex_row("assistant", A),
    )
    assert record.body == A and not record.missing
    (normal,) = codex_turn(
        codex_row("user", Q, metadata={"approval_id": "demo"}), codex_row("assistant", A)
    )
    assert normal.body == A


def test_codex_native_import_does_not_promote_embedded_history_or_tool_checks(owner, tmp_path):
    f = write_history(tmp_path / "codex_history", "codex")
    events = []
    for i, (question, answers) in enumerate(
        [
            (CASES[0], [VERDICT]),
            (Q, [VERDICT, A]),
            (CASES[1], [VERDICT]),
            (CASES[2], [VERDICT]),
            (OTHER, [VERDICT]),
        ]
    ):
        events.extend(
            [
                {"type": "turn_context", "payload": {"turn_id": str(i)}},
                codex_row("user", question),
                *(codex_row("assistant", answer, phase="final_answer") for answer in answers),
            ]
        )
    data = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events).encode()
    f.write_bytes(data)
    src = connect(owner, "codex")["sources"][0]
    result = wait(owner, src["recent"])
    assert result["state"] == "done" and result["stats"]["filtered"] == 3
    assert result["stats"]["added"] == 2 and result["stats"]["missing"] == 1
    assert {c["title"]: c["excerpt"] for c in call(owner, "library")["items"]} == {Q: A, OTHER: ""}
    assert not page(owner, section="research", q="chunk_id")["items"]
    assert sync(owner, src)["checked"] == 0 and f.read_bytes() == data


def test_existing_titles_reading_search_and_evidence_keep_archive(user):
    keys = add_stored(
        user, [(CASES[0], VERDICT), (Q, VERDICT), (CASES[3], VERDICT), (OTHER, A), (CASES[2], VERDICT)]
    )
    before = call(user, "library")
    assert before["total"] == 5
    assert call(user, "library", readable_only=True)["total"] == 2
    assert call(user, "library", readable_only=True, missing=True)["total"] == 1
    one = page(user, section="research", limit=1)
    (item,) = one["items"]
    assert item["id"] == keys[1] and item["missing"] == "incomplete" and not item["summary"]
    current = detail(user, item["key"], section="research", snapshot=one["snapshot"])
    assert not current["body"] and current["next"]["key"] == "entry:" + keys[3]
    assert sum(d["count"] for d in dates(user)["days"]) == 2
    for term in ("approval assessment", "justification", "risk_level", "guardian_context_omission"):
        assert not page(user, section="research", q=term)["items"]
        assert not call(user, "library", q=term, readable_only=True)["items"]
    assert not ask(user, "审批结果中的 risk_level 是什么？")["items"]
    assert call(user, "library") == before
    assert call(user, "library/" + keys[0])["body"] == VERDICT
    assert not user.accounts.calls and not user.calls


@pytest.mark.parametrize("version", [5, 6, 7, 8])
def test_pre_assessment_offset_does_not_drop_a_real_turn(paths, tmp_path, version):
    events = [
        user_message(CASES[0], "first"),
        answer_message(VERDICT, "first"),
        user_message(Q, "keep"),
        answer_message(A, "keep"),
        user_message(CASES[2], "another"),
        answer_message(VERDICT, "another"),
        user_message(OTHER, "real"),
        answer_message(VERDICT, "real"),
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
        assert {r["title"]: r["excerpt"] for r in call(u, "library")["items"]} == {Q: A, OTHER: ""}
        assert sync(u, src)["checked"] == 0


def test_keyed_approval_dialog_does_not_count_as_an_assessment_slot():
    (record,) = codex_turn(
        codex_row("user", Q),
        codex_row("assistant", P),
        codex_row("user", CASES[0]),
        codex_row("assistant", VERDICT),
        codex_row("assistant", A),
    )
    assert record.title == Q and record.body == A and not record.missing


@pytest.mark.parametrize("app", ["codex", "claude", "workbuddy", "gemini", "deepseek", "qwen"])
def test_ingest_review_envelope_via_native_adapters(owner, tmp_path, app):
    from test_app_discovery import ANSWER, QUESTION

    path = write_history(tmp_path / (app + "_history"), app)
    fixture_file(path, app, prompt=CASES[0], reply=VERDICT)
    before = path.read_bytes()
    src = connect(owner, "gemini_cli" if app == "gemini" else app)["sources"][0]
    result = wait(owner, src["recent"])
    assert result["state"] == "done" and result["stats"]["filtered"] >= 1
    (kept,) = call(owner, "library")["items"]
    assert kept["title"] == QUESTION and ANSWER in kept["excerpt"]
    assert sync(owner, src)["checked"] == 0 and path.read_bytes() == before


def test_review_type_on_public_text_block_is_not_an_answer():
    event = codex_row("assistant", "Requested an internal action.")
    event["payload"]["content"][0]["metadata"] = {"eventType": "guardianReview"}
    (item,) = codex_turn(codex_row("user", Q), event, codex_row("assistant", A))
    assert item.body == A and not item.missing


def test_ignored_tool_block_is_not_an_assessment_or_a_visible_final_reply():
    # Mixed tool messages are private in transcripts.messages even if they
    # include text. Only a separate final reply may be used.
    mixed = codex_row("assistant", "Private tool step.")
    blocks = mixed["payload"]["content"]
    blocks.append({"type": "tool_use", "metadata": {"type": "guardian_review"}})
    assert not assessment_event(blocks)
    (pending,) = codex_turn(codex_row("user", Q), mixed)
    assert not pending.body and pending.missing == "no_answer"
    (item,) = codex_turn(codex_row("user", Q), mixed, codex_row("assistant", A))
    assert item.body == A and not item.missing
