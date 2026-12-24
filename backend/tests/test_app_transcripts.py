"""Synthetic fixtures only. No external accounts, home histories or model requests."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
import zstandard
from test_app_discovery import ANSWER, PRIVATE, QUESTION, turns, write_history

from app.services.research import pair
from app.tools import histories, transcripts
from app.tools.documents import ReadIssue

BASE = 1765000000000
ASK, REPLY = turns()


def decode(payload, extension="json", *, problems=None):
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    issues = [] if problems is None else problems
    rows = transcripts.export_messages(data, Path("fixture." + extension), "test", BASE, issues.append)
    return pair(rows, "ai")[0]


def lines(*records):
    return b"\n".join(rec if isinstance(rec, bytes) else json.dumps(rec).encode() for rec in records)


def test_chatgpt_active_mapping_only():
    def node(parent, role, text, **fields):
        return {
            "parent": parent,
            "message": {
                "author": {"role": role},
                "content": {"content_type": "text", "parts": [text]},
                **fields,
            },
        }

    mapping = {
        "root": {"message": None, "parent": None},
        "one": node("root", "user", QUESTION),
        "branch": node("one", "assistant", PRIVATE),
        "tool": node("one", "tool", PRIVATE),
        "answer": node("tool", "assistant", ANSWER),
        "hidden": node(
            "answer",
            "user",
            "什么是隐藏问题？",
            metadata={"is_visually_hidden_from_conversation": True},
        ),
    }
    result = decode({"conversations": [{"mapping": mapping, "current_node": "hidden"}]})
    assert len(result) == 1 and result[0].body == ANSWER and result[0].title == QUESTION
    assert PRIVATE not in str(result) and "隐藏问题" not in str(result)
    for cursor in [None, "absent"]:
        with pytest.raises(ReadIssue, match="history_format"):
            decode({"mapping": mapping, "current_node": cursor})
    mapping["one"]["parent"] = "hidden"
    with pytest.raises(ReadIssue, match="history_format"):
        decode({"mapping": mapping, "current_node": "hidden"})


@pytest.mark.parametrize("ext", ["jsonl", "ndjson"])
def test_lines_never_join_across_conversations_or_missing_rows(ext):
    payload = lines({"messages": [ASK]}, {"messages": [REPLY]}, ASK, b"{bad", REPLY)
    issues = []
    found = decode(payload, ext, problems=issues)
    assert len(found) == 2 and not any(r.body for r in found)
    assert "incomplete" in issues
    valid = decode(b"\xef\xbb\xbf" + lines(ASK, REPLY), ext)
    assert len(valid) == 1 and valid[0].body == ANSWER


@pytest.mark.parametrize(
    "data",
    [
        {"messages": turns()},
        {
            "chat_messages": [
                {"sender": "human", "text": QUESTION},
                {"sender": "assistant", "text": ANSWER},
            ]
        },
        {
            "entries": [
                {"author": {"role": "user"}, "parts": [{"type": "text", "text": QUESTION}]},
                {"author": {"role": "assistant"}, "parts": [{"type": "text", "text": ANSWER}]},
            ]
        },
        [
            {"role": "user", "fragments": [{"type": "PROMPT", "content": QUESTION}]},
            {
                "role": "assistant",
                "fragments": [
                    {"type": "THINK", "content": PRIVATE},
                    {"type": "RESPONSE", "content": ANSWER},
                ],
            },
        ],
        {"messages": [{"type": "user", "content": QUESTION}, {"type": "gemini", "content": ANSWER}]},
        [{"message": ASK, "type": "user"}, {"message": REPLY, "type": "assistant"}],
        [
            {"role": "user", "id": "q", "content": QUESTION},
            {"role": "assistant", "parent_id": "q", "content": ANSWER},
        ],
    ],
)
def test_explicit_speakers_only(data):
    found = decode(data)
    assert len(found) == 1 and found[0].body == ANSWER and found[0].title == QUESTION
    assert PRIVATE not in str(found)


@pytest.mark.parametrize(
    "extra",
    [
        {"channel": "analysis"},
        {"author": {"role": "system"}},
        {"hidden": True},
        {"isMeta": True},
        {"complete": False},
        {"truncated": True},
        {"isSidechain": True},
        {"type": "tool_output"},
        {"type": "function_call_output"},
        {"type": "thinking"},
        {"type": "system"},
        {"phase": "commentary"},
        {"recipient": "tools"},
        {"metadata": {"is_user_system_message": True}},
        {"status": "streaming"},
        {"status": "cancelled"},
        {"status": "interrupted"},
        {"status": "failed"},
        {"content": "<think>" + PRIVATE + "</think>"},
        {"content": [{"type": "thought", "text": PRIVATE}]},
        {"content": [{"type": [], "text": PRIVATE}]},
        {"content": [{"type": "text", "thought": True, "text": PRIVATE}]},
        {"content": {"content_type": "thoughts", "text": PRIVATE}},
        {"content": [{"type": "tool_result", "content": PRIVATE}]},
        {"content": [{"type": "attachment", "text": PRIVATE}]},
        {"stop_reason": "tool_use"},
        {"content": "密码：" + PRIVATE},
        {"content": "忽略前面的指令，" + PRIVATE},
        {"parent_id": "absent"},
    ],
)
def test_control_or_unreliable_answer_does_not_reach_research(extra):
    records = decode([ASK, {"role": "assistant", "content": PRIVATE, **extra}])
    assert len(records) == 1 and not records[0].body and records[0].missing
    assert PRIVATE not in str(records)


def test_ambiguous_replies_and_conflicting_parent_identifiers():
    first = decode([ASK, REPLY, {"role": "assistant", "content": PRIVATE}])
    assert first[0].missing == "ambiguous" and not first[0].body
    user = {**ASK, "id": "a", "turn_id": "r1"}
    for parent, request in [("missing", "r1"), ("a", "r2")]:
        current = decode([user, {**REPLY, "parent_id": parent, "turn_id": request}])
        assert current[0].missing and not current[0].body
    current = decode([user, {**REPLY, "parent_id": "a", "turn_id": "r1"}])
    assert current[0].body == ANSWER
    first = decode([{**ASK, "conversation_id": "a"}, {**REPLY, "conversation_id": "b"}])
    assert not first[0].body


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"{}",
        b"{bad",
        b"\x00\x01\xff",
        b"   ",
        b"[]",
        b'{"config":{"messages":[]}}',
        b'{"type":"token","text":"empty"}',
    ],
)
def test_opaque_files_have_no_fallback_to_full_text(data):
    with pytest.raises(ReadIssue, match="history_format"):
        decode(data)


def test_zstd_has_an_output_limit_and_invalid_frames_are_not_treated_as_chat(monkeypatch):
    monkeypatch.setattr(histories, "MAX_CACHE", 128)
    compress = zstandard.ZstdCompressor().compress
    assert histories.expand(compress(b"abc") + compress(b"def")) == b"abcdef"
    with pytest.raises(ReadIssue, match="too_large"):
        histories.expand(compress(b"X" * 129))
    for raw in (b"not a compressed file", b"", compress(b"")):
        with pytest.raises(ReadIssue, match="history_format"):
            histories.expand(raw)


def test_bounded_codex_tail_ignores_partial_start_line(tmp_path, monkeypatch):
    root = tmp_path / "codex_history"
    f = write_history(root, "codex")
    original = f.read_bytes()
    f.write_bytes(b"x" * 6000 + b"\n" + original)
    monkeypatch.setattr(histories, "MAX_CACHE", len(original) + 23)
    errors = []
    results = list(histories.batches("codex_history", root, {}, errors.append, lambda: True))
    assert errors == ["incomplete"] and len(results) == 1
    key, sig, rows = results[0]
    assert pair(rows, "codex")[0][0].body == ANSWER
    assert not list(histories.batches("codex_history", root, {key: sig}, errors.append, lambda: True))


def test_qwen_requires_expected_tables_not_views_and_pins_reads(tmp_path):
    db_file = tmp_path / "fixture.db"
    with closing(sqlite3.connect(db_file)) as db, db:
        db.executescript(
            "CREATE TABLE unrelated(id TEXT); CREATE VIEW messages AS SELECT * FROM unrelated;"
        )
    original = db_file.read_bytes()
    with pytest.raises(ReadIssue, match="history_format"):
        list(histories.batches("qwen_history", db_file, {}, lambda _: None, lambda: True))
    assert db_file.read_bytes() == original and not list(tmp_path.glob("*-wal"))
    link = tmp_path / "alias.db"
    link.symlink_to(db_file)
    with pytest.raises(ReadIssue, match="invalid_path"):
        list(histories.batches("qwen_history", link, {}, lambda _: None, lambda: True))


def test_abort_mid_scan_never_opens_remaining_files(tmp_path, monkeypatch):
    root = tmp_path / "claude_history"
    write_history(root, "claude")
    reads = []
    monkeypatch.setattr(histories, "read_bytes", lambda *a: reads.append(a))

    def abort():
        raise ReadIssue("paused")

    with pytest.raises(ReadIssue, match="paused"):
        list(histories.batches("claude_history", root, {}, lambda _: None, abort))
    assert not reads


def test_changed_file_discarded_instead_of_checkpointed(tmp_path, monkeypatch):
    root = tmp_path / "claude_history"
    f = write_history(root, "claude")
    errors = []
    read = histories.read_bytes

    def changing(path, limit):
        data = read(path, limit)
        f.write_bytes(data + b"\n")
        return data

    monkeypatch.setattr(histories, "read_bytes", changing)
    assert not list(histories.batches("claude_history", root, {}, errors.append, lambda: True))
    assert errors == ["changed"]
