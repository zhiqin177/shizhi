"""FR1. Only fictional progress files, in-process HTTP and an isolated register."""

import pytest
from library_support import grant, launch, project, wait
from test_progress import decide, detail, progress_inputs, propose, supporting
from test_research_replay import offline
from test_workspace import FakeProduct, follow, pick, refresh

from app.models.workspace import CaptureBase
from app.repositories.database import database
from app.services.projects import parse_progress
from app.services.research import timestamp
from app.services.workspace import Register
from app.tools.documents import ReadIssue
from app.tools.workspace import parse_facts
from app.tools.workspace_example import EXAMPLE, FLOW, HISTORY

NAME = EXAMPLE.name
TITLE = f"# {NAME} · 项目状态\n"
CURRENT = "## 当前阶段\n- 阶段：阶段2-2\n- 下一步：验证插入目录。\n"
DATE = "截止日：2024-01-01"
CONFIRMED = "2026-12-28"
CLOCK = timestamp("2026-12-24 12:15")
HIDDEN = [
    "### 已废弃\n" + DATE,
    "### 示例\n#### 原计划\n" + DATE,
    "<!--\n" + DATE + "\n-->",
    "<!-- 文档注释\n### 当前安排\n" + DATE + "\n-->",
    "```md\n" + DATE + "\n```",
    "~~~~text\n~~~\n" + DATE + "\n~~~~",
    "    " + DATE,
    "\t" + DATE,
    "## 阶段历史\n" + DATE,
]
FOREIGN = [
    "# 其他产品 · 项目状态\n",
    "\ufeff\n<!--\n# 示例 · 项目状态\n-->\n# 其他产品｜项目状态\n",
    TITLE + "- 项目名称：其他产品\n",
    TITLE + "## 项目信息\n项目名：其他产品\n",
    TITLE + "## 项目信息\n- **project**: Other\n",
    "# 项目状态\n项目：其他产品\n",
]


def capture(summary):
    return parse_facts(NAME, summary, FLOW, HISTORY, modified=CLOCK, now=CLOCK)


def submit(user, path, text):
    card = project(user, NAME, due=CONFIRMED)
    path.write_text(text, encoding="utf8")
    source = grant(user, "progress_file", path, card["id"])
    result = wait(user, launch(user, source))
    saved = detail(user, card)
    assert saved["due"] == CONFIRMED
    assert not user.calls and not user.accounts.calls
    return saved, result


@pytest.mark.parametrize("block", HIDDEN)
def test_progress_file_ignores_noncurrent_fields(user, tmp_path, block):
    saved, result = submit(user, tmp_path / "progress.md", TITLE + CURRENT + block)
    assert result["state"] == "done"
    assert [item["fields"] for item in saved["changes"]] == [
        {"stage": "阶段2-2", "next_step": "验证插入目录。"}
    ]


@pytest.mark.parametrize("block", HIDDEN)
def test_workspace_ignores_noncurrent_fields(block):
    facts = capture(TITLE + CURRENT + block)
    assert facts.progress.next_step == "验证插入目录。"
    assert facts.progress.due is None and "due" not in facts.origins


@pytest.mark.parametrize("heading", ["## 阶段历史", "# 阶段历史", "## 代码示例", "### 已废弃"])
def test_no_active_block_cannot_create_a_date(user, tmp_path, heading):
    saved, result = submit(user, tmp_path / "old.md", heading + "\n" + DATE)
    assert not saved["changes"]
    assert "no_fields" in result["stats"]["issues"]
    with pytest.raises(ReadIssue, match="no_fields"):
        capture(heading + "\n" + DATE)


@pytest.mark.parametrize("prefix", FOREIGN)
def test_reject_wrong_identity_at_every_level(user, tmp_path, prefix):
    text = prefix + CURRENT + DATE
    saved, result = submit(user, tmp_path / "wrong.md", text)
    assert not saved["changes"] and "wrong_project" in result["stats"]["issues"]


@pytest.mark.parametrize("prefix", FOREIGN)
def test_workspace_rejects_wrong_identity_before_current(prefix):
    with pytest.raises(ReadIssue, match="wrong_project"):
        capture(prefix + CURRENT + DATE)


def test_current_metadata_and_later_comments_do_not_supply_facts(user, tmp_path):
    text = (
        TITLE
        + "## 项目信息\n项目名称："
        + NAME
        + "\n"
        + DATE
        + "\n<!--\n## 当前进度\n项目：其他产品\n-->\n"
        + CURRENT
        + "```md\n## 阶段历史\n"
        + DATE
        + "\n```\n截止日：2026-12-30 <!-- 仅供核对 -->\n"
    )
    saved, result = submit(user, tmp_path / "ok.md", text)
    assert result["state"] == "done"
    assert saved["changes"][0]["fields"]["due"] == "2026-12-30"
    assert str(capture(text).progress.due) == "2026-12-30"
    reviewed = decide(user, saved)
    assert reviewed["due"] == "2026-12-30"
    assert reviewed["events"][0]["previous"]["due"] == CONFIRMED


def test_no_auto_clear_and_plain_form_still_needs_confirmation(user, tmp_path):
    text = f"项目名：{NAME}\n- **下一步**：比较甲乙\n截止日：未定"
    saved, _ = submit(user, tmp_path / "simple.txt", text)
    assert saved["changes"][0]["fields"] == {"next_step": "比较甲乙", "due": None}
    assert decide(user, saved)["due"] is None
    facts = capture(TITLE + CURRENT + "截止日：未定")
    assert facts.progress.due is None and "due" not in facts.origins


@pytest.mark.parametrize("kind", ["progress_file", "progress_drop"])
@pytest.mark.parametrize(
    "value,dates",
    [(word + end, {"due": None}) for word in ("未定", "待定", "暂无", "无") for end in ("", "。")]
    + [("未知", {}), ("未知。", {}), (None, {}), ("2026-08-21", {"due": "2026-08-21"})],
)
def test_deadline_evidence_keeps_next_step(user, tmp_path, kind, value, dates):
    text = TITLE + "## 当前阶段\n- 最近更新：2026-05-12\n- 下一步：记录回访\n"
    if value is not None:
        text += f"- 截止日期：{value}\n"
    facts = capture(text)
    assert facts.progress.next_step == "记录回访"
    assert facts.progress.model_dump(mode="json")["due"] == dates.get("due")
    assert ("due" in facts.origins) == bool(dates.get("due"))

    card = project(user, NAME, due=CONFIRMED)
    folder = tmp_path / "来源"
    folder.mkdir()
    path = folder / "进度.md"
    path.write_text(text, encoding="utf8")
    source = grant(user, kind, path if kind == "progress_file" else folder, card["id"])
    result = wait(user, launch(user, source))
    assert result["state"] == "done" and not result["stats"]["issues"]
    saved = detail(user, card)
    assert saved["due"] == CONFIRMED
    assert [c["fields"] for c in saved["changes"]] == [{"next_step": "记录回访", **dates}]
    reviewed = decide(user, saved)
    assert reviewed["next_step"] == "记录回访" and reviewed["due"] == dates.get("due", CONFIRMED)
    assert not user.calls and not user.accounts.calls


@pytest.mark.parametrize("kind", ["progress_file", "progress_drop"])
def test_unknown_does_not_replace_pending_date_or_advance_its_clock(paths, tmp_path, kind):
    with offline(paths) as user:
        card, main, drop = progress_inputs(user, tmp_path)
        source = main if kind == "progress_file" else drop
        propose(user, source, 12, "截止日：2026-08-22", "下一步：核对准备")
        propose(user, source, 14, "截止日：未知。", "下一步：记录回访")
        assert propose(user, source, 11, "截止日：未定。", "下一步：旧稿")["ignored"] == 1
        live = detail(user, card)
        assert live["pending"] == 2 and live["due"] == "2026-08-20"
        assert supporting(live, due="2026-08-22")["effective_at"] == timestamp("2026-05-12")
        step = supporting(live, next_step="记录回访")
        assert decide(user, live, change=step)["due"] == "2026-08-20"
        propose(user, source, 13, "截止日：未定。")
    with offline(paths) as user:
        live = detail(user, card)
        assert live["due"] == "2026-08-20" and live["next_step"] == "记录回访"
        assert [c["fields"] for c in live["changes"]] == [{"due": None}]
        assert decide(user, live, "ignore")["due"] == "2026-08-20"


@pytest.mark.parametrize(
    "value",
    [
        "2026-02-30",
        "上周五",
        "2026-08-21。",
        "未定。另约",
        "未知。。",
        "未定！",
        "未知。\n期限：2026-08-21",
        "无。\n截止日：无",
        "未定。\n最近更新：未知。",
    ],
)
def test_deadline_markers_do_not_relax_other_validation(value):
    with pytest.raises(ReadIssue, match="invalid_text"):
        parse_progress("memo.txt", f"下一步：回访\n截止日：{value}".encode(), NAME, CLOCK)


def test_json_unknown_is_absent_but_explicit_null_still_proposes_clear():
    def fields(raw):
        return parse_progress("memo.json", raw.encode(), NAME, CLOCK)[0]

    assert fields('{"due":"未知。","下一步":"回访"}') == {"next_step": "回访"}
    assert fields('{"due":null}') == fields('{"due":"暂无。"}') == {"due": None}
    with pytest.raises(ReadIssue, match="no_fields"):
        fields('{"due":"未知"}')
    for key in ("due", "deadline"):
        with pytest.raises(ReadIssue, match="invalid_text"):
            fields(f'{{"due":"未知。","{key}":"2026-08-21"}}')


def test_workspace_never_proposes_a_hidden_date_after_confirmation(tmp_path):
    folder = tmp_path / "trial"
    folder.mkdir()
    with database(folder) as db:
        CaptureBase.metadata.create_all(db.kw["bind"])
        source = FakeProduct()
        reg = Register(db, source)
        source.transform = lambda c: c.model_copy(
            update={"facts": capture(TITLE + CURRENT + "期限：" + CONFIRMED)}
        )
        before = follow(reg)
        assert before.saved.due is None
        assert str(pick(reg, before).saved.due) == CONFIRMED
        source.transform = lambda c: c.model_copy(
            update={"facts": capture(TITLE + CURRENT + "### 已废弃\n" + DATE)}
        )
        after = refresh(reg)
        assert str(after.saved.due) == CONFIRMED
        assert not any(x.field == "due" for x in after.pending)


@pytest.mark.parametrize(
    "text",
    [
        TITLE + CURRENT + "~~~\n" + DATE,
        TITLE + CURRENT + "<!--\n" + DATE,
        TITLE + CURRENT + "## 当前进度\n" + DATE,
    ],
)
def test_unclosed_or_competing_blocks_are_not_trusted(text):
    with pytest.raises(ReadIssue, match="invalid_text"):
        parse_progress("progress.md", text.encode(), NAME, CLOCK)
    with pytest.raises(ReadIssue, match="invalid_text"):
        capture(text)


@pytest.mark.parametrize("label", ["最近更新", "更新日期", "更新时间"])
def test_copying_an_older_draft_later_cannot_replace_newer_suggestions(user, tmp_path, label):
    import os

    from library_support import sync

    source_file = tmp_path / "status.md"
    card = project(user, NAME, due=CONFIRMED, next_step="本人已选")

    def write(date, step, deadline, delay):
        text = (
            TITLE
            + "## 当前阶段\n"
            + f"- {label}：{date}\n- 下一步：{step}\n- 截止日：{deadline}\n"
            + "## 阶段历史\n最近更新：2025-01-01\n"
        )
        source_file.write_text(text, encoding="utf8")
        mtime = (timestamp("2026-04-10 10:30") + delay * 1000) * 1_000_000
        os.utime(source_file, ns=(mtime, mtime))
        return text

    first = write("2026-03-29", "新安排", "2026-06-23", 0)
    grant_row = grant(user, "progress_file", source_file, card["id"])
    assert sync(user, grant_row)["added"] == 1
    original = detail(user, card)
    second = write("2026-02-16", "旧安排", "2026-06-17", 60)
    stats = sync(user, grant_row)
    actual = detail(user, card)
    assert actual["due"] == CONFIRMED and actual["next_step"] == "本人已选"
    print(label, stats["ignored"], actual["changes"][0]["fields"])
    assert stats["ignored"] == 1
    assert actual["changes"] == original["changes"]
    assert actual["changes"][0]["fields"] == {"next_step": "新安排", "due": "2026-06-23"}
    assert original["changes"][0]["evidence"][0]["observed_at"] == timestamp("2026-03-29")
    assert capture(first).clock == timestamp("2026-03-29")
    assert capture(second).clock == timestamp("2026-02-16")
    assert decide(user, actual)["due"] == "2026-06-23"


@pytest.mark.parametrize(
    "bad",
    [
        "2026-02-29",
        "2026-13-01",
        "2026-02-30",
        "20260230",
        "",
        "未定",
        "2999-01-01",
        "2026-04-01 28:00",
        "不是日期",
    ],
)
def test_invalid_explicit_update_is_not_a_fallback_to_file_time(bad):
    text = TITLE + CURRENT + f"最近更新：{bad}\n"
    with pytest.raises(ReadIssue, match="invalid_text"):
        parse_progress("status.md", text.encode(), NAME, CLOCK)
    with pytest.raises(ReadIssue, match="invalid_text"):
        capture(text)


@pytest.mark.parametrize("alias", ["更新日期", "更新时间", "updated_at", "最近更新"])
def test_contradictory_clocks_get_no_proposal(user, tmp_path, alias):
    text = TITLE + CURRENT + "最近更新：2026-03-29\n" + alias + "：2026-02-16\n"
    saved, result = submit(user, tmp_path / "dates.md", text)
    assert not saved["changes"] and "invalid_text" in result["stats"]["issues"]
    with pytest.raises(ReadIssue, match="invalid_text"):
        capture(text)


def test_only_a_missing_update_timestamp_uses_file_time():
    fields, clock = parse_progress("project.txt", "下一步：平面简表".encode(), NAME, CLOCK)
    assert fields == {"next_step": "平面简表"} and clock == CLOCK
    assert capture(TITLE + CURRENT).clock == CLOCK
    for label in ("最近更新", "更新时间", "更新日期"):
        text = TITLE + CURRENT + label + "：2026-03-29T08:15:00+08:00"
        result = parse_progress("date.md", text.encode(), NAME, CLOCK)
        assert result[1] == capture(text).clock == timestamp("2026-03-29T00:15:00Z")


@pytest.mark.parametrize(
    "markup", ["<pre><code>\n" + DATE + "\n</code></pre>", "<code>\n" + DATE + "\n</code>"]
)
def test_multiline_code_examples_cannot_propose_a_date(markup):
    text = TITLE + CURRENT + markup + "\n风险：明确风险"
    fields, _ = parse_progress("memo.md", text.encode(), NAME, CLOCK)
    facts = capture(text)
    assert "due" not in fields and facts.progress.due is None
    assert fields["risk"] == facts.progress.risk == "明确风险"


def test_wrong_name_in_an_information_subheading_is_not_hidden():
    text = TITLE + "### 项目信息\n- 项目名称：另一个产品\n" + CURRENT + DATE
    with pytest.raises(ReadIssue, match="wrong_project"):
        parse_progress("memo.md", text.encode(), NAME, CLOCK)
    with pytest.raises(ReadIssue, match="wrong_project"):
        capture(text)


@pytest.mark.parametrize("filename", ["paper.txt", "paper.md", "paper.json"])
def test_simple_form_explicit_date_and_malformed_metadata(filename):
    import json

    def read(mapping):
        raw = (
            json.dumps(mapping)
            if filename.endswith(".json")
            else "\n".join(f"{k}：{v}" for k, v in mapping.items())
        )
        return parse_progress(filename, raw.encode(), NAME, CLOCK)

    valid = {"项目": NAME, "最近更新": "2026-03-29", "下一步": "新安排", "截止日": "2026-06-23"}
    fields, when = read(valid)
    assert fields == {"next_step": "新安排", "due": "2026-06-23"}
    assert when == timestamp("2026-03-29")
    for change in ({"更新时间": "2026-02-16"}, {"最近更新": "2026-02-30"}):
        with pytest.raises(ReadIssue, match="invalid_text"):
            read({**valid, **change})
    assert read({"updated_at": CLOCK, "下一步": "保留数字时间"})[1] == CLOCK


def test_old_file_time_is_not_rewritten_when_explicit_dates_are_earlier(user, tmp_path):
    import os

    from library_support import sync

    card = project(user, NAME, due=CONFIRMED)
    path = tmp_path / "pending.md"
    path.write_text("下一步：待本人核对\n截止日：2026-08-04", encoding="utf8")
    tick = timestamp("2026-05-01") * 1_000_000
    os.utime(path, ns=(tick, tick))
    src = grant(user, "progress_file", path, card["id"])
    sync(user, src)
    pending = detail(user, card)["changes"]
    assert pending[0]["evidence"][0]["observed_at"] == timestamp("2026-05-01")
    path.write_text("最近更新：2026-03-29\n下一步：声明更新日\n截止日：2026-06-23", encoding="utf8")
    assert sync(user, src)["ignored"] == 1
    after = detail(user, card)
    assert after["changes"] == pending and after["due"] == CONFIRMED
