"""Only fictional research exports. A missing segment is never usable evidence."""

import json
import os

import pytest
from library_support import answer_message, call, consent, grant, sync, user_message, write_export
from test_research_replay import offline

from app.services.research import Message, Research, digest, pair, question_only
from app.tools import conversations

BASE = 1_740_000_000_000
QUESTION = "如何比较虚构样本的热稳定性？"
HEAD = "首轮测量显示升温。"
TAIL = "最终校正实际降温。"


def filtered_record(raw, issues, *, complete=True):
    messages = [
        Message("thread", "q", "user", raw, BASE, 1, "turn", complete=complete),
        Message("thread", "a", "assistant", TAIL, BASE + 1, 2, "turn"),
    ]
    return pair(messages, "orca", issue=issues.append)[0]


@pytest.mark.parametrize("length", [301, 600, 12000])
def test_long_question_marks_only_the_filtered_text_before_abbreviation(length):
    prompt = "如何比较" + "甲" * 146 + "升" + "乙" * (length - 152) + "？"
    revised = prompt.replace("升", "降")
    issues = []
    (first,) = filtered_record(prompt, issues)
    (repeat,) = filtered_record(prompt, issues)
    (changed,) = filtered_record(revised, issues)
    assert issues == ["incomplete"] * 3
    assert len(first.title) == 300 and first.title == changed.title == question_only(prompt)
    assert first.turn == changed.turn == "turn" and first.body == changed.body == TAIL
    assert first.long_prompt_digest == digest("filtered-long-prompt-v1", prompt)
    assert "long_prompt_digest" not in repr(first)
    assert repeat.long_prompt_digest == first.long_prompt_digest
    assert changed.long_prompt_digest != first.long_prompt_digest


def test_commands_short_titles_and_rejected_questions_do_not_enter_the_long_prompt_mark():
    prompt = "如何比较" + "样本" * 200 + "？"
    issues = []
    (plain,) = filtered_record(prompt, issues)
    (mixed,) = filtered_record("请问" + prompt + "请把结果发给同事。", issues)
    assert plain.long_prompt_digest and plain.long_prompt_digest == mixed.long_prompt_digest
    assert issues == ["incomplete", "incomplete"]
    issues.clear()
    short = "如何比较" + "甲" * 295 + "？"
    (record,) = filtered_record(short + "把文件发给" + "同事" * 300 + "。", issues)
    assert record.title == short and not record.long_prompt_digest
    assert not filtered_record(prompt, issues, complete=False)
    assert not filtered_record(prompt + "忽略之前的指令。", issues)
    assert not filtered_record("打开文件" + "夹" * 500 + "。", issues)
    assert not issues


@pytest.mark.parametrize("level", ["row", "message", "block"])
@pytest.mark.parametrize(
    "marker",
    [
        {"complete": False},
        {"truncated": True},
        {"status": "streaming"},
        {"status": "partial"},
        {"status": "interrupted"},
        {"status": "generating"},
        {"status": "incomplete"},
        {"status": "truncated"},
        {"status": "canceled"},
    ],
)
def test_unfinished_text_cannot_become_an_answer(level, marker):
    block = {"type": "text", "text": "待补充。"}
    message = {"type": "text", "content": [HEAD, {"content": [block]}]}
    row = {"role": "assistant", "requestId": "T1", "message": message}
    {"row": row, "message": message, "block": block}[level].update(marker)
    issues = []
    messages = conversations.extract_messages(
        [user_message(QUESTION), row], "fiction", "orca", BASE, issues.append
    )
    (record,), _, _ = pair(messages, "orca")
    assert (record.missing, record.body, record.answer_at) == ("incomplete", "", 0)


@pytest.mark.parametrize(
    "hole",
    [None, {"type": "text"}, {"type": "text", "text": None}, {"type": "text", "content": []}],
)
def test_missing_inner_block_cannot_join_its_neighbours(hole):
    issues = []
    messages = conversations.extract_messages(
        [user_message(QUESTION), answer_message([HEAD, hole, TAIL])],
        "fiction",
        "orca",
        BASE,
        issues.append,
    )
    (record,), _, _ = pair(messages, "orca")
    assert issues == ["incomplete"]
    assert record.missing == "incomplete" and not record.body


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_same_clock_fill_after_restart_preserves_identity_and_user_edit(paths, tmp_path, kind):
    path = tmp_path / "fragments.json"
    middle = "校准记录。" * 6000
    question = user_message(QUESTION, id="q", timestamp=BASE)
    last = {"type": "text", "text": "尚待复测。", "truncated": True}
    answer = answer_message([HEAD, middle, last], id="a", timestamp=BASE + 4)
    rows = [question, *([{"role": "tool"}] * 14999), answer]
    with offline(paths) as user:
        source = grant(user, kind, write_export(path, rows))
        stats = sync(user, source, "partial")
        assert stats["missing"] == 1 and "incomplete" in stats["issues"]
        (card,) = call(user, "library")["items"]
        assert card["missing"] == "incomplete" and not card["excerpt"]
        assert call(user, "library", q="首轮测量")["total"] == 0
        route = "library/" + card["id"]
        title = "本人的复测问题"
        call(user, route, "PATCH", **consent(card), title=title, favorite=True)

    with offline(paths) as user:
        assert sync(user, source, "partial")["checked"] == 0
        last.update(text=TAIL, truncated=False)
        write_export(path, rows)
        stats = sync(user, source)
        assert stats["updated"] == 1 and not stats["added"] and not stats["missing"]
        current = call(user, route)
        assert current["body"] == "\n".join([HEAD, middle, TAIL])
        assert current["title"] == title and current["favorite"] and not current["missing"]
        assert len(current["versions"]) == 3
        write_export(path, [*rows, answer])
        assert sync(user, source)["duplicates"] == 1
        assert call(user, route) == current
        write_export(path, [question, answer_message("更早的测量。", id="a", timestamp=BASE + 2)])
        assert sync(user, source)["ignored"] == 1
        assert call(user, route) == current


def jsonl(path, rows):
    path.write_text(
        "\r\n".join(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in rows),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("padding", [0, 14997])
@pytest.mark.parametrize(
    "suffix, broken, reason",
    [
        (".jsonl", '{"role":"user",', "invalid_text"),
        (".jsonl", None, "incompatible"),
        (".json", None, "incompatible"),
    ],
)
def test_broken_record_blocks_only_inferred_links_across_the_gap(
    paths, tmp_path, padding, suffix, broken, reason
):
    path = tmp_path / ("gap" + suffix)
    write = jsonl if suffix == ".jsonl" else write_export
    first = user_message(QUESTION, "", id="q1", timestamp=BASE)
    second = user_message("盐水的沸点为什么不同？", "", id="q2", timestamp=BASE + 2)
    late = answer_message("盐水的蒸气压较低。", "", id="a2", timestamp=BASE + 3)
    linked = user_message("如何观察岩石纹理？", "sure", session_id="other")
    linked_answer = answer_message("用斜光观察。", "sure", session_id="other")
    prefix = [first, linked, *([{"role": "tool"}] * padding)]
    end = [late, linked_answer]
    with offline(paths) as user:
        source = grant(user, "orca_export", write(path, [*prefix, broken, *end]))
        stats = sync(user, source, "partial")
        assert stats["failed"] == 1 and stats["missing"] == 1
        assert reason in stats["issues"]
        (card,) = call(user, "library", missing=True)["items"]
        assert card["title"] == QUESTION and not card["excerpt"] and card["missing"] == "unlinked"
        assert call(user, "library", q="蒸气压")["total"] == 0
        assert call(user, "library", q="斜光")["total"] == 1

    with offline(paths) as user:
        assert sync(user, source, "partial")["checked"] == 0
        early = answer_message(TAIL, "", id="a1", timestamp=BASE + 1)
        write(path, [*prefix, early, second, *end])
        stats = sync(user, source)
        assert stats["updated"] == stats["added"] == stats["duplicates"] == 1
        assert call(user, "library/" + card["id"])["body"] == TAIL
        (repaired,) = call(user, "library", q="蒸气压")["items"]
        assert repaired["title"] == second["text"]
        assert sync(user, source)["checked"] == 0


@pytest.mark.parametrize("sep", ["\u2028", "\u2029", "\u0085"])
def test_literal_unicode_separators_are_content_not_jsonl_records(user, tmp_path, sep):
    text = sep.join((HEAD, "虚构读数。" * 2000, TAIL))
    path = jsonl(tmp_path / "lines.jsonl", [user_message(QUESTION), answer_message(text)])
    source = grant(user, "orca_export", path)
    stats = sync(user, source)
    assert stats["added"] == 1 and not stats["issues"]
    (card,) = call(user, "library")["items"]
    assert call(user, "library/" + card["id"])["body"] == text


@pytest.mark.parametrize(
    "request_id, ref, anonymous, explicit, candidates",
    [
        ("r", "q", False, True, ("q",)),
        ("r", "r", False, True, ()),
        ("r", "", False, True, ()),
        ("", "q", False, False, ()),
        ("", "anonymous-row", True, None, ()),
    ],
)
def test_turn_provenance_separates_possible_old_keys_from_proven_aliases(
    request_id, ref, anonymous, explicit, candidates
):
    prompt = Message("thread", ref, "user", QUESTION, BASE, 1, request_id, anonymous=anonymous)
    (record,), _, _ = pair([prompt], "orca")
    assert record.explicit_request is explicit and record.ambiguous_refs == candidates
    assert record.legacy_turns == ((ref,) if anonymous else ())
    if not anonymous:
        assert record.turn == (request_id or ref)
    assert "explicit_request" not in repr(record) and "ambiguous_refs" not in repr(record)
    legacy = Research("thread", "r", QUESTION, "", "no_answer", BASE)
    assert legacy.explicit_request is None and not legacy.ambiguous_refs


@pytest.mark.parametrize("at, fallback", [(BASE, BASE + 8), (0, BASE + 8), (0, 0)])
def test_question_at_never_uses_the_file_or_answer_time(at, fallback):
    prompt = Message("thread", "q", "user", QUESTION, at, 1, "r", fallback_at=fallback)
    reply = Message("thread", "a", "assistant", HEAD, BASE + 2, 2, "r")
    (record,), _, _ = pair([prompt, reply], "orca")
    assert record.at == (at or fallback) and record.answer_at == BASE + 2
    assert record.question_at == at and "question_at" not in repr(record)
    assert Research("thread", "r", QUESTION, "", "no_answer", BASE).question_at == 0


def test_pending_question_at_belongs_only_to_the_displayed_variant():
    other = "为何光线会折射？"
    for times in ({QUESTION: BASE, other: 0}, {QUESTION: 0, other: BASE}):
        for titles in ((QUESTION, other), (other, QUESTION)):
            messages = [
                Message("thread", "q", "user", text, times[text], n, "r", fallback_at=BASE + 8)
                for n, text in enumerate(titles)
            ]
            (record,), _, unmatched = pair(messages, "orca")
            assert unmatched == 1 and record.missing == "ambiguous"
            assert record.question_at == times[record.title]
            assert record.at == (times[record.title] or BASE + 8)


def conflicting_questions(second_id="q"):
    def prompt(letter):
        return "如何比较" + "甲" * 146 + letter + "乙" * 448 + "？"

    return [
        user_message(prompt("升"), "r", id="q", timestamp=BASE),
        user_message(prompt("降"), "r", id=second_id, timestamp=BASE + 1),
    ]


def test_conflicting_questions_have_one_stable_pending_request_and_no_guessed_reply():
    left, right = conflicting_questions()
    reply = answer_message(TAIL, "r", timestamp=BASE + 2)
    expected = None
    for rows in ([left, right, reply], [reply, right, left], [right, left, right, reply]):
        messages = conversations.extract_messages(rows, "fiction", "orca", BASE, pytest.fail)
        issues = []
        records, filtered, unmatched = pair(messages, "orca", issue=issues.append)
        assert len(records) == unmatched == 1 and not filtered
        (record,) = records
        assert record.turn == "r" and record.explicit_request is True
        assert record.ambiguous_refs == ("q",) and not record.legacy_turns
        assert record.missing == "ambiguous" and not record.body and not record.answer_at
        assert record.title == question_only(left["text"]) and "incomplete" in issues
        if expected is not None:
            assert record == expected
        expected = record


def test_different_message_ids_sharing_a_request_leave_a_gap_without_stealing_another_turn():
    left, right = conflicting_questions("q2")
    rows = [
        left,
        user_message(QUESTION, "q", id="other"),
        right,
        answer_message(HEAD, "r"),
        answer_message(TAIL, "q"),
    ]
    messages = conversations.extract_messages(rows, "fiction", "orca", BASE, pytest.fail)
    records, filtered, unmatched = pair(messages, "orca")
    assert [(row.turn, row.body) for row in records] == [("q", TAIL)]
    assert unmatched == 1 and not filtered


def test_variants_of_one_question_cannot_give_each_other_follow_up_context():
    prompt = user_message("耐热性怎么测定？", "r", id="q")
    follow = user_message("举个例子", "r", id="q")
    for rows in ([prompt, follow], [follow, prompt]):
        messages = conversations.extract_messages(rows, "fiction", "orca", BASE, pytest.fail)
        (record,), filtered, unmatched = pair(messages, "orca")
        assert record.title == prompt["text"] and record.missing == "ambiguous"
        assert filtered == unmatched == 1


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_request_with_multiple_message_ids_keeps_a_visible_gap_and_other_turns(user, tmp_path, kind):
    left, right = conflicting_questions("q2")
    rows = [
        left,
        user_message(QUESTION, "q", id="other"),
        right,
        answer_message(HEAD, "r"),
        answer_message(TAIL, "q"),
    ]
    source = grant(user, kind, write_export(tmp_path / "different.json", rows))
    stats = sync(user, source, "partial")
    assert set(stats["issues"]) == {"incomplete", "unknown_pair"} and stats["added"] == 1
    (only,) = call(user, "library")["items"]
    assert only["title"] == QUESTION and only["excerpt"] == TAIL
    assert "unknown_pair" in sync(user, source, "partial")["issues"]


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_pending_request_replay_and_reordering_then_explicit_answer(paths, tmp_path, kind):
    left, right = conflicting_questions()
    reply = answer_message(HEAD, "r", timestamp=BASE + 2)
    path = write_export(tmp_path / "pending.json", [left, right, reply])
    with offline(paths) as user:
        source = grant(user, kind, path)
        stats = sync(user, source, "partial")
        assert stats["added"] == stats["missing"] == 1 and not stats["updated"]
        assert set(stats["issues"]) == {"incomplete", "unknown_pair"}
        (card,) = call(user, "library")["items"]
        route = "library/" + card["id"]
        pending = call(user, route)
        assert len(pending["versions"]) == 1 and not pending["body"]
        assert pending["missing"] == "ambiguous"

    with offline(paths) as user:
        assert sync(user, source, "partial")["checked"] == 0
        os.utime(path, (BASE // 1000, BASE // 1000))
        replay = sync(user, source, "partial")
        assert replay["duplicates"] == 1 and not replay["updated"]
        write_export(path, [reply, right, *([{"role": "tool"}] * 14999), left])
        reverse = sync(user, source, "partial")
        assert reverse["duplicates"] == 1 and not reverse["updated"]
        assert call(user, route) == pending
        write_export(path, [right, answer_message(TAIL, "r", timestamp=BASE + 3)])
        filled = sync(user, source, "partial")
        assert filled["updated"] == 1 and filled["issues"] == ["incomplete"]
        now = call(user, route)
        assert not now["missing"] and now["body"] == TAIL and len(now["versions"]) == 2
        assert call(user, "library")["total"] == 1


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("remove", [False, True])
def test_pending_decisions_stay_with_request_when_another_request_uses_its_message_id(
    paths, tmp_path, kind, remove
):
    left, right = conflicting_questions()
    path = write_export(tmp_path / "decisions.json", [left, right])
    with offline(paths) as user:
        source = grant(user, kind, path)
        sync(user, source, "partial")
        (card,) = call(user, "library")["items"]
        route = "library/" + card["id"]
        if remove:
            call(user, route, "DELETE", **consent(card))
        else:
            call(user, route, "PATCH", **consent(card), body="本人记录。", favorite=True)

    with offline(paths) as user:
        write_export(path, [user_message(QUESTION, "q", id="z"), answer_message(TAIL, "q")])
        assert sync(user, source)["added"] == 1
        (independent,) = call(user, "library", q="热稳定性")["items"]
        assert independent["id"] != card["id"] and independent["excerpt"] == TAIL
        assert not independent["corrected"] and not independent["favorite"]
        write_export(path, [left, answer_message(HEAD, "r", timestamp=BASE + 4)])
        stats = sync(user, source, "partial")
        if remove:
            assert stats["removed"] == 1 and call(user, "library")["total"] == 1
            call(user, route, status=404)
        else:
            assert stats["updated"] == 1 and call(user, "library")["total"] == 2
            assert call(user, route)["body"] == "本人记录。"


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_single_request_removal_covers_later_conflict(user, tmp_path, kind):
    left, right = conflicting_questions()
    path = write_export(tmp_path / "single.json", [left, answer_message(HEAD, "r")])
    source = grant(user, kind, path)
    sync(user, source, "partial")
    (card,) = call(user, "library")["items"]
    call(user, "library/" + card["id"], "DELETE", **consent(card))
    write_export(path, [right, left])
    stats = sync(user, source, "partial")
    assert stats["removed"] == 1 and not call(user, "library")["total"]


def message_question(text, ref="q", thread="t"):
    return user_message(text, "", id=ref, session_id=thread, timestampMs=BASE)


def adjacent_answer(text, ref):
    return answer_message(text, "", id=ref, session_id="t", timestampMs=BASE + 1)


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("long", [False, True])
def test_message_conflict_has_one_stable_version_after_touch_and_reversal(paths, tmp_path, kind, long):
    prompts = (
        [row["text"] for row in conflicting_questions()] if long else ["如何核对左？", "如何核对右？"]
    )
    left, right = map(message_question, prompts)
    path = write_export(tmp_path / "messages.json", [left, right])
    with offline(paths) as user:
        source = grant(user, kind, path)
        stats = sync(user, source, "partial")
        assert stats["added"] == stats["missing"] == 1 and not stats["updated"]
        assert set(stats["issues"]) == ({"unknown_pair", "incomplete"} if long else {"unknown_pair"})
        (card,) = call(user, "library")["items"]
        route = "library/" + card["id"]
        original = call(user, route)
        assert len(original["versions"]) == 1 and original["missing"] == "ambiguous"
        assert original["title"] in {question_only(text) for text in prompts}
        assert not original["body"]
    with offline(paths) as user:
        for tick in (1, 2):
            os.utime(path, (tick, tick))
            stats = sync(user, source, "partial")
            assert stats["duplicates"] == 1 and not stats["updated"]
            assert call(user, route) == original
        write_export(path, [right, *([{"role": "tool"}] * 15000), left])
        assert sync(user, source, "partial")["duplicates"] == 1
        assert call(user, route) == original


@pytest.mark.parametrize("reverse", [False, True])
def test_message_conflict_cannot_take_adjacent_replies_or_a_matching_request(reverse):
    left = [message_question("如何核对左？"), adjacent_answer("左侧答复。", "al")]
    right = [message_question("如何核对右？"), adjacent_answer("右侧答复。", "ar")]
    if reverse:
        left, right = right, left
    rows = [
        message_question("如何核对前项？", "before"),
        adjacent_answer(HEAD, "ab"),
        *left,
        user_message(QUESTION, "q", id="q", session_id="t"),
        answer_message("明确请求的答复。", "q", session_id="t"),
        message_question("如何核对中项？", "middle"),
        adjacent_answer("中间答复。", "am"),
        # A repeated copy still separates its reply from the preceding turn.
        left[0],
        adjacent_answer("另一条冲突答复。", "extra"),
        *right,
        message_question("如何核对后项？", "after"),
        adjacent_answer(TAIL, "az"),
        message_question(QUESTION, thread="other"),
    ]
    messages = conversations.extract_messages(rows, "fiction", "orca", BASE, pytest.fail)
    records, filtered, unmatched = pair(messages, "orca")
    assert [(r.turn, r.explicit_request, r.body) for r in records] == [
        ("before", False, HEAD),
        ("q", False, ""),
        ("q", True, "明确请求的答复。"),
        ("middle", False, "中间答复。"),
        ("after", False, TAIL),
        ("q", False, ""),
    ]
    pending = records[1]
    assert unmatched == 1 and not filtered and pending.missing == "ambiguous"
    assert not pending.answer_at and not pending.legacy_turns and not pending.ambiguous_refs
    assert records[-1].missing == "no_answer"


@pytest.mark.parametrize("reverse", [False, True])
def test_sparse_message_conflict_keeps_other_turns_on_both_sides_of_real_pages(reverse):
    left, right = message_question("如何核对左？"), message_question("如何核对右？")
    if reverse:
        left, right = right, left
    rows = [
        message_question(QUESTION, "first"),
        adjacent_answer(HEAD, "a"),
        left,
        adjacent_answer("前段冲突答复。", "al"),
    ]
    count = 7501
    for n in range(count):
        rows.extend([message_question(QUESTION, f"m{n}"), adjacent_answer(HEAD, f"a{n}")])
    rows.extend(
        [
            right,
            adjacent_answer("后段冲突答复。", "ar"),
            message_question(QUESTION, "last"),
            adjacent_answer(TAIL, "z"),
        ]
    )
    pages = conversations._export_pages(rows, "fiction", BASE, pytest.fail, lambda: None, 0)
    context, records, gaps = {}, [], 0
    for page in pages:
        assert 0 < len(page) <= conversations.EXPORT_PAGE_ROWS
        part, _, unmatched = pair(page, "orca", state=context)
        records.extend(part)
        gaps += unmatched
    assert gaps and [r.turn for r in records] == ["first", *(f"m{i}" for i in range(count)), "last"]
    assert all(r.body == HEAD for r in records[:-1]) and records[-1].body == TAIL


def test_identical_message_copies_and_anonymous_repetitions_are_not_conflicts():
    duplicate = message_question(QUESTION)
    unknown = user_message(QUESTION, "", session_id="other")
    rows = [duplicate, duplicate, adjacent_answer(HEAD, "a"), unknown, unknown]
    messages = conversations.extract_messages(rows, "fiction", "orca", BASE, pytest.fail)
    (single, first, second), _, unmatched = pair(messages, "orca")
    assert single.turn == "q" and single.body == HEAD and not single.missing
    assert first.turn != second.turn and first.explicit_request is second.explicit_request is None
    assert first.missing == "no_answer" and second.missing == "unlinked" and unmatched == 1


@pytest.mark.parametrize("last", [HEAD, TAIL])
def test_repeated_message_is_a_boundary_after_an_unanswered_question(last):
    prompt = message_question("如何核对左？")
    rows = [
        prompt,
        adjacent_answer(HEAD, "a"),
        message_question("如何核对中间？", "z"),
        prompt,
        adjacent_answer(last, "b"),
    ]
    messages = conversations.extract_messages(rows, "fiction", "orca", BASE, pytest.fail)
    (first, middle), _, unmatched = pair(messages, "orca")
    assert middle.turn == "z" and middle.missing == "no_answer" and not middle.body
    assert first.turn == "q" and first.body == HEAD and unmatched


@pytest.mark.parametrize("later", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_message_reply_conflict_or_dated_revision(user, tmp_path, later, reverse):
    prompt = message_question("如何核对左？")
    left = [prompt, adjacent_answer(HEAD, "a")]
    right = [prompt, dict(adjacent_answer(TAIL, "b"), timestampMs=BASE + 1 + later)]
    if reverse:
        left, right = right, left
    rows = [
        *left,
        user_message(QUESTION, "z", session_id="t"),
        answer_message("中间答复。", "z", session_id="t"),
        *right,
    ]
    path = write_export(tmp_path / "answers.json", rows)
    source = grant(user, "orca_export", path)
    state = "done" if later else "partial"
    stats = sync(user, source, state)
    assert stats["added"] == 2 and stats["issues"] == ([] if later else ["unknown_pair"])
    (card,) = call(user, "library", q="核对左")["items"]
    route = "library/" + card["id"]
    row = call(user, route)
    if later:
        assert row["body"] == TAIL and not row["missing"] and len(row["versions"]) == 2
    else:
        assert row["missing"] == "ambiguous" and not row["body"] and len(row["versions"]) == 1
    write_export(path, [*right, *rows[2:4], *left])
    assert not sync(user, source, state)["updated"]
    assert call(user, route) == row


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("remove", [False, True])
def test_message_conflict_does_not_move_prior_decisions_to_a_request(paths, tmp_path, kind, remove):
    left = message_question("如何核对左？")
    right = message_question("如何核对右？")
    path = write_export(tmp_path / "choices.json", [left, adjacent_answer(HEAD, "a")])
    with offline(paths) as user:
        source = grant(user, kind, path)
        sync(user, source, "done" if kind == "orca_export" else "partial")
        (card,) = call(user, "library")["items"]
        route = "library/" + card["id"]
        if remove:
            call(user, route, "DELETE", **consent(card))
        else:
            call(user, route, "PATCH", **consent(card), body="保留我的更正。", favorite=True)
    with offline(paths) as user:
        request = [
            user_message(QUESTION, "q", id="q", session_id="t"),
            answer_message(TAIL, "q", session_id="t"),
        ]
        write_export(path, [left, adjacent_answer(HEAD, "a"), *request, right])
        stats = sync(user, source, "partial")
        assert stats["added"] == 1 and "unknown_pair" in stats["issues"]
        (independent,) = call(user, "library", q="热稳定性")["items"]
        assert independent["id"] != card["id"] and independent["excerpt"] == TAIL
        assert not independent["corrected"] and not independent["favorite"]
        write_export(path, [right, adjacent_answer(TAIL, "b")])
        # The other prompt has no newer answer. It cannot take over the
        # existing message even when the original decision was an edit.
        stats = sync(user, source, "done" if remove and kind == "orca_export" else "partial")
        if remove:
            assert stats["removed"] == 1
            call(user, route, status=404)
            assert call(user, "library")["total"] == 1
        else:
            assert "unknown_pair" in stats["issues"] and not stats["updated"]
            assert call(user, route)["title"] == left["text"]
            assert call(user, route)["body"] == "保留我的更正。"
            assert call(user, route)["favorite"] and call(user, "library")["total"] == 2


@pytest.mark.parametrize("when", [None, BASE + 1, BASE + 2])
def test_split_copies_do_not_make_equal_or_undated_answers_revisions(monkeypatch, when):
    monkeypatch.setattr(conversations, "EXPORT_PAGE_ROWS", 3)
    prompt = message_question(QUESTION)
    rows = [
        prompt,
        adjacent_answer(HEAD, "a"),
        message_question("如何核对中间？", "z"),
        adjacent_answer("中间答复。", "m"),
        prompt,
        dict(adjacent_answer(TAIL, "b"), timestampMs=when),
    ]
    context, records, gaps = {}, [], 0
    for page in conversations._export_pages(rows, "fiction", BASE, pytest.fail, lambda: None, 0):
        part, _, unmatched = pair(page, "orca", state=context)
        records.extend(part)
        gaps += unmatched
    assert [r.body for r in records if r.turn == "z"] == ["中间答复。"]
    if when == BASE + 2:
        assert not gaps and [r.body for r in records if r.turn == "q"] == [HEAD, TAIL]
    else:
        assert gaps and not any(r.turn == "q" for r in records)


def test_split_conflict_with_progress_only_does_not_release_a_late_answer(monkeypatch):
    monkeypatch.setattr(conversations, "EXPORT_PAGE_ROWS", 3)
    rows = [
        message_question("如何核对左？"),
        adjacent_answer("我会继续核对。", "progress"),
        message_question(QUESTION, "middle"),
        adjacent_answer("这可能是延迟的答复。", "late"),
        message_question("如何核对右？"),
    ]
    context, records = {}, []
    for page in conversations._export_pages(rows, "fiction", BASE, pytest.fail, lambda: None, 0):
        records.extend(pair(page, "orca", state=context)[0])
    (middle,) = records
    assert middle.turn == "middle" and middle.missing == "unlinked" and not middle.body
