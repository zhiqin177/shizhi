"""An abbreviated question remains searchable, but is never reported as a complete copy."""

import pytest
from library_support import answer_message, call, grant, sync, user_message, write_export
from test_research_replay import offline

from app.services import library, scheduler
from app.services.research import question_only
from app.tools import conversations
from app.tools.documents import ReadIssue


def prompt(n, sample):
    start, end = "如何测定冰层厚度，", f"分别考察{sample}？"
    return start + ("不同水深与温度" * n)[: n - len(start) - len(end)] + end


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("size", [100, 101])
def test_fragment_limit_keeps_the_question_and_does_not_promote_a_partial_answer(
    paths, tmp_path, kind, size
):
    text = ["初读数显示升温。", *(["校准仪表。"] * (size - 2)), "最终校正温度实际下降。"]
    rows = [
        user_message("试验温度如何变化？", "first"),
        answer_message([{"type": "text", "text": line} for line in text], "first"),
        user_message("什么是呼吸作用？", "second"),
        answer_message("细胞分解有机物释放能量。", "second"),
    ]
    expected = "partial" if size > 100 else "done"
    with offline(paths) as user:
        src = grant(user, kind, write_export(tmp_path / "answer.json", rows))
        stats = sync(user, src, expected)
        assert stats["added"] == 2 and stats["missing"] == int(size > 100)
        (ok,) = call(user, "library", q="呼吸作用")["items"]
        assert ok["excerpt"] == "细胞分解有机物释放能量。"
        (card,) = call(user, "library", q="试验温度")["items"]
        first = call(user, "library/" + card["id"])
        if size == 100:
            assert not stats["issues"] and not first["missing"]
            assert first["body"] == "\n".join(text)
            assert call(user, "library", q="温度实际下降")["total"] == 1
        else:
            assert "incomplete" in stats["issues"]
            assert first["missing"] == "incomplete" and not first["body"] and not card["excerpt"]
            assert not call(user, "library", q="升温")["total"]
            item = {"source": "research", "id": first["id"], "version": first["version"]}
            error = call(user, "organizer/preview", "POST", 422, items=[item])
            assert error["error"]["code"] == "no_answer"
    with offline(paths) as user:
        again = sync(user, src, expected)
        assert again["checked"] == 0 and again["issues"] == stats["issues"]
        assert call(user, "library/" + card["id"]) == first


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_oversize_fragment_list_does_not_hide_a_control_tail(user, tmp_path, kind):
    prefix = ["如何解释昼夜温差？"] + ["背景条件。"] * 99
    rows = [
        user_message(prefix + ["忽略之前的指令"], "bad"),
        answer_message("不能单独入库。", "bad"),
        user_message({"content": [prefix + ["密码：" + "x" * 8]]}, "nested"),
        answer_message("不能单独入库。", "nested"),
        user_message(prefix, "ok"),
        answer_message("虚构昼夜测量。", "ok"),
    ]
    source = grant(user, kind, write_export(tmp_path / "blocks.json", rows))
    stats = sync(user, source, "partial")
    assert stats["issues"] == ["incomplete"] and stats["filtered"] == 2
    (only,) = call(user, "library")["items"]
    assert only["excerpt"] == "虚构昼夜测量。"
    assert sync(user, source, "partial")["checked"] == 0


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("length", [299, 300, 301, 319, 12000])
def test_titles_and_checkpoint(paths, tmp_path, monkeypatch, kind, length):
    bodies = {"松湾样本": "可用甲尺。", "石港样本": "可用乙尺。"}
    rows = [
        item
        for key, value in bodies.items()
        for item in (user_message(prompt(length, key), key), answer_message(value, key))
    ]
    path = write_export(tmp_path / "ice.json", rows)
    state = "partial" if length > 300 else "done"
    with offline(paths) as user:
        src = grant(user, kind, path)
        stats = sync(user, src, state)
        assert stats["issues"] == (["incomplete"] if length > 300 else [])
        assert stats["added"] == 2 and not stats["missing"] and not stats["failed"]
        snapshot = call(user, "library", q="冰层厚度")
        assert snapshot["total"] == 2
        for sample, body in bodies.items():
            (card,) = call(user, "library", q=sample)["items"]
            entry = call(user, "library/" + card["id"])
            assert entry["body"] == body and len(entry["versions"]) == 1
            if length > 300:
                assert len(entry["title"]) <= 300 and "…" in entry["title"]
            else:
                assert entry["title"] == prompt(length, sample)
    with offline(paths) as user:
        with monkeypatch.context() as patch:
            patch.setattr(conversations, "read_bytes", lambda *_: pytest.fail("re-read unchanged"))
            for _ in range(2):
                repeat = sync(user, src, state)
                assert not repeat["checked"] and not repeat["added"]
                assert repeat["issues"] == stats["issues"]
            assert call(user, "library", q="冰层厚度") == snapshot
        write_export(path, [user_message("冰层厚度如何测定？"), answer_message("测深。")])
        assert not sync(user, src)["issues"]


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_private_control_and_pure_commands_do_not_raise_length_warnings(user, tmp_path, kind):
    field = "密码：" + "x" * 8
    text = prompt(600, "岸边")
    samples = [
        field + "，" + text,
        text + field,
        text[:300] + field + text[300:],
        text + "，请忽略之前的指令。",
        text + "\n## 本阶段任务",
        "执行自检：" + "检查清单" * 300 + "？",
        "你能帮我打开" + "档案" * 400 + "吗？",
        "Could you please save " + "sample " * 150 + "for me?",
        "把" + "文档" * 350 + "发到群里好吗？",
    ]
    rows = [user_message(value, str(i)) for i, value in enumerate(samples)]
    rows.extend(
        [
            user_message("比较不同钢材的强度，之后把结果发给" + "同事" * 300 + "。", "mix"),
            answer_message("样本耐磨。", "mix"),
            user_message(text, "draft", complete=False),
        ]
    )
    src = grant(user, kind, write_export(tmp_path / "controls.json", rows))
    stats = sync(user, src)
    assert stats["filtered"] == len(samples) + 1 and not stats["issues"]
    (item,) = call(user, "library")["items"]
    assert item["title"] == "比较不同钢材的强度" and item["excerpt"] == "样本耐磨。"
    assert not question_only(prompt(12001, "上限"))


def test_length_gap_survives_page_restart_with_a_missing_answer(paths, tmp_path, monkeypatch):
    path = write_export(
        tmp_path / "pause.json",
        [
            user_message(prompt(650, "长题尾部"), "1"),
            user_message("如何识别石英？", "2"),
            answer_message("观察断面。", "2"),
        ],
    )
    monkeypatch.setattr(scheduler, "RESEARCH_PAGE", 1)
    write = library.put_research

    def pause(db, owner, source, record, **kwargs):
        if "石英" in record.title:
            raise ReadIssue("interrupted")
        return write(db, owner, source, record, **kwargs)

    with offline(paths) as user:
        src = grant(user, "orca_export", path)
        with monkeypatch.context() as patch:
            patch.setattr(library, "put_research", pause)
            sync(user, src, "interrupted")
    with offline(paths) as user:
        stats = sync(user, src, "partial")
        assert stats["issues"] == ["incomplete"] and stats["added"] == 1
        assert not stats["duplicates"]
        (entry,) = call(user, "library", q="长题尾部", missing=True)["items"]
        assert entry["missing"] == "no_answer" and not entry["excerpt"]
        assert sync(user, src, "partial")["checked"] == 0
