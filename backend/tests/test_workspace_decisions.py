"""Read-only workspace answers follow individual decisions, including across restarts."""

import pytest
import test_workspace_origins as origins
from test_workspace_origins import PREFIX, action, load, reply

local = origins.local
FIRST = "- 风险：等待实地测量\n- 截止日：2026-08-20\n- 下一步：绘制地形"
NEW = "- 风险：缺少图册\n- 截止日：2026-08-21\n- 下一步：整理图集"
FIELDS = {
    "risk": ("风险", "等待实地测量", "缺少图册"),
    "due": ("截止日期", "2026-08-20", "2026-08-21"),
    "next_step": ("下一步", "绘制地形", "整理图集"),
}
QUEUE = "还有哪些待核对的变化？"


def review(c, card, verb, fields=None):
    changes = [p["id"] for p in card["pending"] if fields is None or p["field"] in fields]
    req = dict(id=card["id"], version=card["version"], action=verb, confirm=True, changes=changes)
    res = c.post(PREFIX + "review", json=req)
    res.raise_for_status()
    return res.json()["cards"][0]


def changed(c, local):
    local.write(10, FIRST)
    saved = review(c, action(c, load(c), "follow"), "accept")
    assert not saved["pending"]
    local.write(11, NEW)
    return load(c)


def check_fields(c, card, ignored):
    assert set(card["dismissed"]) == ignored
    assert {p["field"] for p in card["pending"]} == set(FIELDS) - ignored
    summary = reply(c, card, QUEUE)["answer"]
    if ignored == set(FIELDS):
        assert "没有待核对" in summary
    for key, (label, old, new) in FIELDS.items():
        text = reply(c, card, "现在的项目" + label + "是什么？")["answer"]
        assert old in text and "采纳" in text
        assert (label in summary) == (key not in ignored)
        assert new not in summary
        if key in ignored:
            assert "已忽略来源中的新建议" in text and "原采纳记录不变" in text and new not in text
            assert "待核对" not in text and "需本人核对" not in text
        else:
            assert new in text and "待核对" in text and text.index(old) < text.index(new)
        for other, (other_label, _, other_new) in FIELDS.items():
            if other != key:
                assert other_label not in text and other_new not in text
    assert load(c, refresh=False) == card


@pytest.mark.parametrize(
    "ignored", [set(), {"risk"}, {"due"}, {"next_step"}, {"risk", "next_step"}, set(FIELDS)]
)
def test_questions_follow_each_decision_without_reading_new_input(local, ignored):
    with local.open() as c:
        card = changed(c, local)
        if ignored:
            card = review(c, card, "ignore", ignored)
        check_fields(c, card, ignored)
        local.write(12, "- 下一步：尚未重新读取")
        check_fields(c, card, ignored)
        local.write(12, NEW)
    with local.open() as c:
        check_fields(c, load(c, refresh=False), ignored)
        current = load(c)
        check_fields(c, current, ignored)
        if ignored:
            check_fields(c, action(c, current, "reopen"), set())


@pytest.mark.parametrize("field", FIELDS)
def test_personal_questions_and_basis_are_not_commands_or_activity(local, field):
    label, old, new = FIELDS[field]
    with local.open() as c:
        pending = changed(c, local)
        card = review(c, pending, "ignore")
        for q in (
            "已采纳的" + label + "是什么？",
            "我已采纳的" + label + "是什么？",
            label + "的依据是什么？",
        ):
            result = reply(c, card, q)
            assert old in result["answer"] and new not in result["answer"]
            assert "本人核对记录" in result["evidence"] and "会话" not in result["answer"]
            assert all(v not in result["answer"] for key, (_, v, _) in FIELDS.items() if key != field)
        assert load(c, refresh=False) == card


def test_personal_record_only_even_when_new_values_are_pending(local):
    with local.open() as c:
        card = changed(c, local)
        for key, (label, old, new) in FIELDS.items():
            record = reply(c, card, "我已采纳的" + label + "是什么？")
            assert old in record["answer"] and new not in record["answer"]
            assert record["evidence"] == "本人核对记录"
            basis = reply(c, card, label + "的依据是什么？")
            assert "本人核对记录" in basis["evidence"]
            assert card["facts"]["origins"][key] in basis["evidence"]
            assert "待核对" in basis["answer"]
        assert load(c, refresh=False) == card


def test_ignored_without_prior_approval_is_not_a_fact(local):
    with local.open() as c:
        local.write(10, NEW)
        candidate = load(c)
        for label, _, new in FIELDS.values():
            preview = reply(c, candidate, label + "呢？")["answer"]
            assert new in preview and "未采纳" in preview and "待核对" not in preview
        card = review(c, action(c, candidate, "follow"), "ignore")
        for label, _, new in FIELDS.values():
            result = reply(c, card, label + "呢？")["answer"]
            assert new not in result and "已忽略" in result and "采纳" in result
            assert new not in reply(c, card, "我已采纳的" + label + "是什么？")["answer"]
        assert "没有待核对" in reply(c, card, QUEUE)["answer"]
        assert load(c, refresh=False) == card


@pytest.mark.parametrize(
    "marker", ["待定", "待定。", "未定。", "无明确期限。", "未知", "未知？", "无期限！", "暂未明确。"]
)
def test_unknown_deadline_keeps_candidate_and_saved_date(local, marker):
    local.write(10, f"- 截止日期：{marker}\n- 下一步：绘制地形")
    with local.open() as c:
        board = c.post(PREFIX + "refresh", json={"mode": "current", "confirm": True}).json()
        assert not board["warning"] and len(board["cards"]) == 1
        first = board["cards"][0]
        assert first["status"] == "candidate" and first["facts"]["progress"]["due"] is None
        assert "due" not in first["facts"]["origins"]
        followed = action(c, first, "follow")
        assert all(p["field"] != "due" for p in followed["pending"])

        local.write(11, "- 截止日：2026-08-20\n- 下一步：绘制地形")
        saved = review(c, load(c), "accept")
        assert saved["saved"]["due"] == "2026-08-20"
        local.write(12, f"- 期限：{marker}\n- 下一步：整理图集")
        card = load(c)
        assert not card["error"] and card["facts"]["progress"]["due"] is None
        assert "due" not in card["facts"]["origins"]
        assert card["saved"] == saved["saved"] and card["history"] == saved["history"]
        assert [(p["field"], p["proposed"]) for p in card["pending"]] == [("next_step", "整理图集")]
    with local.open() as c:
        assert load(c, refresh=False) == card
        assert "2026-08-20" in reply(c, card, "截止日期是什么？")["answer"]
        assert review(c, load(c), "accept")["saved"]["due"] == "2026-08-20"


@pytest.mark.parametrize("absent", ["- 项目方向：绘图", "- 下一步：未定\n- 截止日期：暂无\n- 风险：无"])
def test_source_no_longer_says_does_not_clear_saved_values(local, absent):
    with local.open() as c:
        previous = review(c, changed(c, local), "ignore")
        local.write(12, absent)
        card = load(c)
        assert not card["pending"] and card["saved"] == previous["saved"]
    with local.open() as c:
        card = load(c, refresh=False)
        for label, old, new in FIELDS.values():
            answer = reply(c, card, label + "呢？")
            assert old in answer["answer"] and new not in answer["answer"]
            assert "采纳" in answer["answer"] and "来源" in answer["answer"]
            assert "没有可靠" not in answer["answer"] and "待核对" not in answer["answer"]
            assert "本人核对记录" in answer["evidence"]
        assert load(c, refresh=False) == card


@pytest.mark.parametrize(
    "previous,current",
    [
        ("阶段 2-5", "阶段 2-6"),
        ("`阶段 2-5`", "`阶段 2-6`"),
        ("`2-5`", "`2-6`"),
        ("阶段 2.5", "阶段 2.6"),
        ("阶段２－５", "阶段２－６"),
        ("阶段 2–5", "阶段 2–6"),
        ("阶段 2‑5", "阶段 2‑6"),
        ("阶段 2—5", "阶段 2—6"),
        ("阶段 ２‐５", "阶段 ２‐６"),
        ("阶段 2−5", "阶段 2−6"),
        ("第 2-5 阶段", "第 2-6 阶段"),
        ("【阶段 2-5】", "【阶段 2-6】"),
        ("阶段 `2-5`", "阶段 `2-6`"),
    ],
)
def test_stage_prefix_blocks_the_whole_preview_until_recovery(local, previous, current):
    with local.open() as c:
        valid = changed(c, local)
        # Same day and same proposed fields. Only the stage heading changes.
        local.write(11, NEW, stage=previous)
        action(c, valid, "accept", 409)
        blocked = load(c, refresh=False)
        assert blocked["facts"]["recorded_phase"] == "阶段2-5"
        assert set(blocked["facts"]["conflicts"]) == {"stage", *FIELDS}
        assert not blocked["pending"] and not blocked["facts"]["origins"]
        assert blocked["saved"] == valid["saved"] and blocked["history"] == valid["history"]
        for label, old, new in FIELDS.values():
            answer = reply(c, blocked, label + "呢？")["answer"]
            assert "不一致" in answer and old in answer and new not in answer
    with local.open() as c:
        assert load(c, refresh=False) == blocked
        local.write(12, NEW, stage=current)
        recovered = load(c)
        assert recovered["id"] == valid["id"] and recovered["saved"] == valid["saved"]
        assert recovered["facts"]["recorded_phase"] == "阶段2-6"
        assert recovered["facts"]["progress"]["stage"] == "阶段 2-6 · 核对"
        assert not recovered["facts"]["conflicts"]
        assert {d["field"] for d in recovered["pending"]} == set(FIELDS)
        action(c, valid, "accept", 409)
        assert review(c, recovered, "accept", {"due"})["saved"]["due"] == "2026-08-21"


def test_correcting_the_stage_does_not_reverse_existing_decisions(local):
    with local.open() as c:
        accepted = review(c, changed(c, local), "accept", {"next_step"})
        decided = review(c, accepted, "ignore", {"risk"})
        local.write(11, NEW, stage="阶段 2—5")
        blocked = load(c)
        assert blocked["facts"]["conflicts"] and not blocked["pending"]
    with local.open() as c:
        assert load(c, refresh=False) == blocked
        local.write(12, NEW, stage="阶段 2—6")
        restored = load(c)
        for card in (blocked, restored):
            assert card["saved"] == decided["saved"]
            assert card["dismissed"] == decided["dismissed"] == ["risk"]
            assert card["history"] == decided["history"]
        assert [d["field"] for d in restored["pending"]] == ["due"]


@pytest.mark.parametrize("mode", ["pause", "conflict", "error"])
def test_paused_conflicting_and_unavailable_sources_do_not_become_fresh_decisions(local, mode):
    with local.open() as c:
        current = changed(c, local)
        if mode == "pause":
            card = action(c, current, "pause")
            local.write(12, "- 风险：不允许读取的更新")
            assert load(c) == card
        else:
            local.write(12, NEW, stage="2-4" if mode == "conflict" else "2-6")
            if mode == "error":
                local.write(12, NEW + "\n- 风险：冲突的第二行")
            card = load(c)
            assert card["facts"]["conflicts"] if mode == "conflict" else card["error"]
        for label, old, new in FIELDS.values():
            answer = reply(c, card, label + "呢？")["answer"]
            assert old in answer and new not in answer and "待核对" not in answer
            assert ("不一致" if mode == "conflict" else "上次核对") in answer
        assert "不允许读取" not in reply(c, card, "项目风险是什么？")["answer"]
        assert load(c, refresh=False) == card


@pytest.mark.parametrize("ending", ["。", "！", "？", ""])
def test_personal_summary_preserves_input_and_distinguishes_new_suggestion(local, ending):
    with local.open() as c:
        risk = "等地面测量" + ending
        step = "绘制地形" + ending
        local.write(10, f"- 风险：{risk}\n- 下一步：{step}\n- 截止日：2026-08-20")
        saved = review(c, action(c, load(c), "follow"), "accept")
        local.write(11, "- 风险：没有图册。")
        card = review(c, load(c), "ignore")
        for question in ("我采纳了哪些进度？", "已采纳的风险是什么？", "风险呢？"):
            answer = reply(c, card, question)["answer"]
            assert risk in answer and "没有图册" not in answer
            assert not any(mark + follow in answer for mark in "。！？" for follow in "。，")
            if "哪些" in question:
                assert step in answer and "2026-08-20" in answer
            if question == "风险呢？":
                assert "已忽略来源中的新建议" in answer and "原采纳记录不变" in answer
        assert card["saved"] == saved["saved"]
        assert card["saved"]["risk"] == risk and card["saved"]["next_step"] == step
        assert card["facts"]["progress"]["risk"] == "没有图册。"
        assert load(c, refresh=False) == card
    with local.open() as c:
        again = load(c, refresh=False)
        assert again["history"] == card["history"] and again["saved"] == saved["saved"]


def test_action_requests_require_buttons_even_when_phrased_as_questions(local):
    with local.open() as c:
        card = changed(c, local)
        for q in (
            "请采纳下一步",
            "可以帮我忽略新的风险吗？",
            "撤销已采纳的截止日期",
            "能否帮我改成 8 月 21 日？",
            "请删除我已采纳的下一步好吗？",
            "替我采纳风险可以吗？",
        ):
            assert "没有修改" in reply(c, card, q)["answer"]
        assert load(c, refresh=False) == card


def test_dismissed_action_does_not_drive_the_existing_project_summary(local):
    def terms(c):
        result = c.get(PREFIX + "desk/feed", params={"area": "项目相关"})
        result.raise_for_status()
        return result.json()["focus"]

    local.write(10, "- 下一步：核对图表")
    with local.open() as c:
        card = action(c, load(c), "follow")
        assert "图表" in terms(c)
        ignored = review(c, card, "ignore", {"next_step"})
        assert not terms(c)
        renewed = action(c, ignored, "reopen")
        assert "图表" in terms(c)
        review(c, renewed, "accept")
        local.write(11, "- 下一步：检查检索")
        review(c, load(c), "ignore")
        assert "图表" in terms(c) and "检索" not in terms(c)
