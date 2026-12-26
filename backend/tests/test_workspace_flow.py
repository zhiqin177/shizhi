"""Three synthetic handoff files, no local app inventory or model calls."""

import pytest
import test_workspace as workspace_tests
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_workspace import (
    LOCALE,
    ORIGIN,
    PREFIX,
    ask,
    choose,
    conflict,
    fake_checkout,
    login,
    parse,
    pick,
    refresh,
    rejected,
)

from app.models.workspace import WorkspaceLink
from workspace_trial.web import application

trial = workspace_tests.trial
BEFORE = "2026-11-12 09:00  阶段2-5 验收通过 → 阶段2-6\n"
FINAL = "2026-11-13 09:00  阶段5 验收通过 → 完成\n"
START = "2026-11-12 09:00  管家开始记录，起点 阶段0\n"
CORRECT = "2026-11-14 09:00  手动校正到 阶段2-6\n"


def inputs(title="2-6 核对", phase="阶段2-6", status="待开工", history=BEFORE):
    summary = (
        f"# {LOCALE} · 项目状态\n## 当前阶段\n- 阶段：{title}\n"
        "- 最近更新：2026-11-14\n- 下一步：核对意见\n- 截止日：2026-12-26\n- 风险：复核中\n"
    )
    return summary, f"阶段={phase}\n开工次数=0\n状态={status}\n", history


def documents(producer, docs, *args, **kwargs):
    for name, content in zip(producer.FILES, inputs(*args, **kwargs), strict=True):
        (docs / name).write_text(content, encoding="utf8")


def capture(trial, *args, **kwargs):
    facts = parse(*inputs(*args, **kwargs))
    trial.source.transform = lambda c: c.model_copy(update={"facts": facts})
    return refresh(trial)


@pytest.mark.parametrize(
    "title,phase,history,accepted",
    [
        ("0 PRD 体检", "阶段0", START, ""),
        ("2 后端（第 6 阶段，核对）", "阶段2-6", BEFORE, "阶段2-5"),
        ("2-6 核对", "阶段2-6", CORRECT, ""),
        ("完成", "完成", FINAL, "阶段5"),
        ("5 收尾", "完成", FINAL, "阶段5"),
        ("完成", "完成", "2026-11-13 09:00  手动校正到 完成\n", ""),
    ],
)
def test_gate_ready_three_inputs(tmp_path, monkeypatch, title, phase, history, accepted):
    producer, folder = fake_checkout(tmp_path, monkeypatch)
    documents(producer, folder, title, phase, "待开工", history)
    facts = producer.CurrentProduct()().facts
    assert facts == parse(*inputs(title, phase, "待开工", history))
    assert facts.state == "not_started" and facts.phase == phase and not facts.conflicts
    assert facts.accepted == accepted and bool(facts.accepted_on) == bool(accepted)
    if phase == "完成" and title == "5 收尾":
        assert not facts.progress.model_dump(exclude_unset=True)


@pytest.mark.parametrize("marker", ["已完成", "完成"])
@pytest.mark.parametrize("history", ["", BEFORE, "2026-11-13 10:20  阶段2-6 自检通过\n"])
def test_completion_alias_is_not_acceptance(tmp_path, monkeypatch, marker, history):
    producer, docs = fake_checkout(tmp_path, monkeypatch)
    documents(producer, docs, status=marker, history=history)
    facts = producer.CurrentProduct()().facts
    assert facts.state == "completed" and facts.accepted == ("阶段2-5" if history == BEFORE else "")


@pytest.mark.parametrize(
    "marker,label",
    [
        ("待开工", "待开工"),
        ("做中", "进行中"),
        ("等验收", "自检通过，等待本人验收"),
        ("自检没过", "自检未通过"),
        ("已完成", "标记为完成"),
        ("完成", "标记为完成"),
    ],
)
def test_activity_and_flow_never_prove_acceptance_or_release(trial, marker, label):
    card = capture(trial, status=marker)
    assert card.activity.runners and card.status == "candidate"
    for q in ("做到哪了？", "阶段2-6通过验收了吗？", "自检呢？"):
        text = ask(trial, card, q).answer
        assert "阶段2-5" in text and "阶段 2-6" in text and label in text
        assert "已验收" not in text
    for q in ("上线了吗？", "已发布？", "验收并上线了吗？"):
        assert "不能确认上线" in ask(trial, card, q).answer
    assert trial.source.calls == 1


def test_end_marker_and_history_are_independent_of_project_tracking(trial):
    card = capture(trial, "5 收尾", "完成", "待开工", FINAL)
    text = ask(trial, card, "已经完成验收并上线了吗？").answer
    assert "阶段5" in text and "流程" in text and "待开工" not in text and "不能确认上线" in text
    followed = choose(trial, card, "follow")
    assert followed.status == "active" and not followed.pending
    assert not followed.saved.stage


def test_summary_claims_and_activity_do_not_replace_history(trial):
    card = capture(trial, "2-6 已验收并上线", status="已完成")
    for q in ("验收依据是什么？", "会话有活动代表已经验收上线了吗？", "做到哪了？"):
        result = ask(trial, card, q)
        assert "阶段2-5" in result.answer and "阶段 2-6" in result.answer
        assert "已验收并上线" not in result.answer
        assert "流程历史" in result.evidence
    result = ask(trial, card, "会话有活动代表已经验收上线了吗？")
    assert "不能确认上线" in result.answer


def test_exact_history_only_and_no_ambiguous_latest_acceptance():
    other = BEFORE.replace("阶段2-5", "阶段3-2").replace("阶段2-6", "阶段4")
    for history in (BEFORE + other, other + BEFORE):
        assert not parse(*inputs(history=history)).accepted
    assert parse(*inputs(history=BEFORE * 2)).accepted == "阶段2-5"
    history = "2026-11-14 11:00  阶段2-6 验收通过 → 阶段3-0\n"
    assert parse(*inputs(history=history + BEFORE)).accepted == "阶段2-6"


def event(start, end, minute=0):
    return f"2026-11-13 09:{minute:02d}  阶段{start} 验收通过 → {end}\n"


@pytest.mark.parametrize(
    "start,end",
    [
        ("999", "阶段2-6"),
        ("2-6", "完成"),
        ("2-6", "阶段2-1"),
        ("0", "阶段2-1"),
        ("1", "阶段3-0"),
        ("2-0", "阶段2-1"),
        ("2-01", "阶段2-2"),
        ("2-6", "阶段2-8"),
        ("2-6", "阶段3-1"),
        ("3-0", "阶段4"),
        ("3-0", "阶段5"),
        ("3-8", "阶段3-6"),
        ("3-8", "完成"),
        ("4", "完成"),
        ("5", "阶段0"),
    ],
)
def test_impossible_route_does_not_grant_or_hide_acceptance(start, end):
    bad = event(start, end)
    assert not parse(*inputs(history=bad)).accepted
    for history in (BEFORE + bad, bad + BEFORE, BEFORE + bad + CORRECT):
        f = parse(*inputs(status="已完成", history=history))
        assert (f.accepted, f.accepted_on) == ("阶段2-5", "2026-11-12 09:00")


@pytest.mark.parametrize(
    "start,end",
    [
        ("0", "阶段1"),
        ("1", "阶段2-1"),
        ("2-6", "阶段2-7"),
        ("2-6", "阶段3-0"),
        ("2-99", "阶段2-100"),
        ("3-0", "阶段3-1"),
        ("3-9", "阶段3-10"),
        ("3-8", "阶段4"),
        ("3-8", "阶段5"),
        ("4", "阶段5"),
        ("5", "完成"),
    ],
)
def test_each_legal_branch_survives_later_manual_correction(start, end):
    f = parse(*inputs(history=event(start, end) + CORRECT))
    assert f.accepted == "阶段" + start and f.accepted_on == "2026-11-13 09:00"
    assert f.phase == "阶段2-6" and f.state == "not_started"


def test_returning_to_an_earlier_phase_does_not_require_a_monotone_chain():
    first = event("3-8", "阶段4")
    correction = "2026-11-13 09:01  手动校正到 阶段2-5\n"
    next_pass = event("2-5", "阶段2-6", 2)
    assert parse(*inputs(history=first + correction)).accepted == "阶段3-8"
    assert parse(*inputs(history=first + correction + next_pass)).accepted == "阶段2-5"
    assert parse(*inputs(history=next_pass + correction + first)).accepted == "阶段2-5"


def test_same_minute_chain_and_explicit_return_keep_the_last_supported_transition():
    start = event("4", "阶段5")
    end = event("5", "完成")
    for history in (start + end, end + start, start + end + start):
        facts = parse(*inputs("5 收尾", "完成", history=history))
        assert facts.accepted == "阶段5" and facts.accepted_to == "完成"
        assert not facts.conflicts
    first = event("2-6", "阶段2-7")
    correction = "2026-11-13 09:00  手动校正到 阶段2-6\n"
    other = event("2-6", "阶段3-0")
    assert parse(*inputs(history=first + correction)).accepted_to == "阶段2-7"
    assert parse(*inputs(history=first + correction + other)).accepted_to == "阶段3-0"
    assert not parse(*inputs(history=first + other)).accepted


def test_invalid_edge_cannot_invalidate_a_previously_verified_handoff(trial):
    saved = pick(trial, choose(trial, capture(trial), "follow"))
    later = capture(trial, history=BEFORE.replace("阶段2-6", "完成"))
    assert later.error == "stale" and later.saved == saved.saved
    assert later.facts.accepted_to == "阶段2-6"
    assert "上次核对" in ask(trial, later, "验收了吗？").answer
    assert not capture(trial).error


def test_old_four_item_status_result_and_invalid_current_phase():
    from test_workspace import NOW

    from app.tools.workspace import process_status

    s, flow, history = inputs()
    assert process_status(flow, history, NOW) == (
        "阶段2-6",
        "not_started",
        "阶段2-5",
        "2026-11-12 09:00",
    )
    for stage in ("阶段999", "阶段2-0", "阶段2-01", "阶段4-1"):
        rejected("invalid_text", parse, s, flow.replace("阶段2-6", stage), history)


def test_empty_exception_only_for_a_present_history(tmp_path, monkeypatch):
    producer, docs = fake_checkout(tmp_path, monkeypatch)
    source = producer.CurrentProduct()
    for name in ("项目状态.md", "流程状态.txt"):
        documents(producer, docs)
        (docs / name).write_bytes(b"")
        rejected("empty", source)
    documents(producer, docs, history="")
    assert not source().facts.accepted
    (docs / "流程历史.txt").unlink()
    rejected("unreadable", source)


@pytest.mark.parametrize(
    "title,phase,history",
    [
        ("2-5 旧稿", "阶段2-6", BEFORE),
        ("2-5 页面核对", "阶段2-6", BEFORE),
        ("完成", "阶段2-6", BEFORE),
        ("5 收尾", "完成", BEFORE),
        ("5 收尾", "完成", "2026-11-12 09:00  阶段5 验收通过 → 阶段2-6\n"),
        ("2-6 核对", "完成", FINAL),
        ("5 收尾", "完成", FINAL + "2026-11-14 10:00  阶段2-5 验收通过 → 阶段2-6\n"),
    ],
)
def test_disagreement_withholds_all_new_progress(trial, title, phase, history):
    card = capture(trial, title, phase, "待开工", history)
    assert set(card.facts.conflicts) == {"stage", "next_step", "due", "risk"}
    assert not card.facts.origins and not card.facts.progress.model_dump(exclude_unset=True)
    assert "阶段不一致" in ask(trial, card, "进度和下一步").answer
    assert not choose(trial, card, "follow").pending


@pytest.mark.parametrize(
    "title,recorded,description",
    [
        ("整理版本 V2.5", "", "整理版本 V2.5"),
        ("评估 2-5 的升级", "", "评估 2-5 的升级"),
        ("2-6（兼容 2-5）", "阶段2-6", "（兼容 2-5）"),
        ("2-6 页面核对", "阶段2-6", "页面核对"),
        ("2 后端 MVP 第 6 阶段", "阶段2-6", ""),
        ("2 后端（第 6 阶段，核对（试读））", "阶段2-6", "核对（试读）"),
        ("2-6 回顾第 5 阶段", "阶段2-6", "回顾第 5 阶段"),
        ("2.5 版本整理", "", "2.5 版本整理"),
        ("第 2-5 页", "", "第 2-5 页"),
        ("2–5 页", "", "2–5 页"),
        ("第 2—5 页", "", "第 2—5 页"),
        ("2−5 页", "", "2−5 页"),
        ("V２．５ 修订", "", "V２．５ 修订"),
        ("阶段 2.6 核对 V２.５", "阶段2-6", "核对 V２.５"),
    ],
)
def test_stage_prefix_does_not_consume_versions_or_later_references(title, recorded, description):
    facts = parse(*inputs(title))
    assert not facts.conflicts and facts.recorded_phase == recorded
    assert facts.progress.stage == "阶段 2-6" + (" · " + description if description else "")
    assert facts.progress.next_step and facts.progress.risk and facts.progress.due


def test_main_stage_is_not_renumbered_by_a_later_reference():
    facts = parse(*inputs("5 收尾，回顾第 2 阶段", phase="阶段5"))
    assert facts.recorded_phase == "阶段5" and not facts.conflicts
    assert facts.progress.stage == "阶段 5 · 收尾，回顾第 2 阶段"


@pytest.mark.parametrize(
    "label",
    [
        "`阶段2-5`",
        "阶段2.5",
        "阶段２－５",
        "阶段2–5",
        "阶段2‑5",
        "第2-5阶段",
        "【阶段2-5】",
        "阶段2—5",
        "阶段２‐５",
        "阶段2−5",
    ],
)
def test_display_numbering_cannot_authorize_a_flow_or_acceptance(label):
    assert not parse(*inputs(history=BEFORE.replace("阶段2-5", label))).accepted
    rejected("invalid_text", parse, *inputs(phase=label))


def test_conflict_and_refresh_do_not_overwrite_confirmed_progress(trial):
    first = choose(trial, capture(trial), "follow")
    saved = pick(trial, first, fields=["stage"])
    stale = capture(trial, "2-5 旧稿")
    conflict(pick, trial, saved)
    assert not stale.pending and stale.saved == saved.saved
    new = capture(trial, status="做中")
    assert new.saved == saved.saved and not new.facts.conflicts
    assert {d.field for d in new.pending} == {"next_step", "risk", "due"}


def test_gate_rejects_invalid_or_unproven_records():
    for line in ("状态=\n", "阶段=未知\n", "阶段=阶段2-5\n"):
        s, f, h = inputs(status="做中")
        rejected("invalid_text", parse, s, f + line, h)
    for history in (BEFORE.replace("09:00", "24:99"), FINAL.replace("2026", "2099")):
        rejected("invalid_text", parse, *inputs(history=history))
    for history in (
        BEFORE.replace("验收通过", "自检通过"),
        BEFORE.replace("验收通过", "未验收通过"),
        BEFORE.replace("→ 阶段2-6", ""),
        BEFORE.replace("阶段2-5", "阶段2-6"),
        "示例 " + BEFORE,
        "<!--\n" + BEFORE + "-->",
        "```\n" + BEFORE + "```",
    ):
        assert not parse(*inputs(status="已完成", history=history)).accepted


def api(source, location):
    return TestClient(
        application(source, location),
        base_url=ORIGIN,
        client=("127.0.0.1", 44888),
        headers={"X-Shizhi-Action": "1"},
    )


def reply(client, card, question):
    request = dict(id=card["id"], version=card["version"], question=question)
    result = client.post(PREFIX + "ask", json=request)
    assert result.status_code == 200
    return result.json()


@pytest.mark.parametrize("history", ["", BEFORE, "2026-11-13 08:30  阶段2-6 验收通过 → 阶段3-0\n"])
def test_old_snapshot_is_corrected_on_read_not_rewritten(tmp_path, monkeypatch, history):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    producer, docs = fake_checkout(tmp_path, monkeypatch)
    documents(producer, docs, status="已完成", history=history)
    source = producer.CurrentProduct()
    location = tmp_path.resolve() / "app"
    with api(source, location) as client:
        login(client)
        data = client.post(PREFIX + "refresh", json={"mode": "current", "confirm": True}).json()
        assert len(data["cards"]) == 1
        with client.app.state.db() as db:
            row = db.scalar(select(WorkspaceLink))
            old = {**row.facts, "state": "accepted"}
            old.pop("accepted_to", None)
            row.facts = old
            db.commit()
    for _ in range(2):
        with api(source, location) as client:
            login(client)
            card = client.get(PREFIX + "state").json()["cards"][0]
            assert card["facts"]["state"] == "completed" and card["status"] == "candidate"
            text = reply(client, card, "当前阶段验收了吗？")["answer"]
            assert "已验收" not in text
            if history:
                assert history.split()[2] in text
                assert "去向待核对" in text
            assert "不能确认上线" in reply(client, card, "已上线吗？")["answer"]
            with client.app.state.db() as db:
                assert db.scalar(select(WorkspaceLink)).facts == old


@pytest.mark.parametrize(
    "start,end", [("999", "阶段2-6"), ("2-6", "完成"), ("2-6", "阶段2-1"), ("2-6", "阶段3-0")]
)
def test_original_legacy_source_can_be_rechecked_without_trusting_current_position(
    tmp_path, monkeypatch, start, end
):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    producer, docs = fake_checkout(tmp_path, monkeypatch)
    documents(producer, docs, status="已完成", history=BEFORE + event(start, end))
    location = tmp_path.resolve() / "app"
    source = producer.CurrentProduct()
    with api(source, location) as client:
        login(client)
        client.post(PREFIX + "refresh", json={"mode": "current", "confirm": True}).raise_for_status()
        with client.app.state.db() as db:
            row = db.scalar(select(WorkspaceLink))
            old = {
                **row.facts,
                "state": "accepted",
                "accepted": "阶段" + start,
                "accepted_on": "2026-11-13 09:00",
            }
            old.pop("accepted_to", None)
            row.facts = old
            db.commit()
    with api(source, location) as client:
        login(client)
        card = client.get(PREFIX + "state").json()["cards"][0]
        assert "最近明确验收" not in reply(client, card, "验收了吗？")["answer"]
        fresh = client.post(PREFIX + "refresh", json={"mode": "current", "confirm": True}).json()[
            "cards"
        ][0]
        assert not fresh["error"]
        expected = "阶段2-6" if end == "阶段3-0" else "阶段2-5"
        assert fresh["facts"]["accepted"] == expected
        assert "最近明确验收的是" + expected in reply(client, fresh, "验收了吗？")["answer"]
    with api(source, location) as client:
        login(client)
        restored = client.get(PREFIX + "state").json()["cards"][0]
        assert restored == fresh
