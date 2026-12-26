"""Pending workspace evidence follows the authorized handoff, never a personal source."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from test_workspace import LOCALE, PREFIX, fake_checkout, login, parse
from test_workspace_flow import api, reply

from app.models.library import Project, ProjectEvent, Proposal
from app.services.research import timestamp
from app.tools.documents import ReadIssue

STEP = "检查样本。"
IN_LAST = "- 上次停在：刚复查。下一步：" + STEP
DIRECT = "- 下一步：" + STEP
LAST = "项目状态 · 上次停在"
NEXT = "项目状态 · 下一步"


def triple(day, text, *, stage="2-6"):
    return (
        f"# {LOCALE} · 项目状态\n## 当前阶段\n- 阶段：{stage} 核对\n- 最近更新：2026-06-{day}\n{text}\n",
        "阶段=阶段2-6\n状态=做中\n",
        "2026-06-08 12:00  阶段2-5 验收通过 → 阶段2-6\n",
    )


@pytest.mark.parametrize("opening,closing", [("（", "）"), ("(", ")")])
@pytest.mark.parametrize(
    "inside,after,expected",
    [
        ("", " 核对", "核对"),
        ("", " 核对（试读）", "核对（试读）"),
        ("", " 核对(试读)", "核对(试读)"),
        ("，核对（试读）", "", "核对（试读）"),
        (",核对(试读)", "", "核对(试读)"),
        ("，核对（试读）", " 复查(样例)", "核对（试读） 复查(样例)"),
        (",核对(试读)", " 复查（样例）", "核对(试读) 复查（样例）"),
    ],
)
def test_template_caption_keeps_its_own_parentheses(opening, closing, inside, after, expected):
    stage = f"2 后端 MVP{opening}第 6 阶段{inside}{closing}"
    summary, flow, history = triple(10, DIRECT, stage=stage)
    facts = parse(summary.replace(stage + " 核对", stage + after), flow, history)
    assert facts.progress.stage == "阶段 2-6 · " + expected
    assert facts.progress.next_step == STEP
    assert facts.recorded_phase == "阶段2-6" and not facts.conflicts


@pytest.fixture
def handoff(tmp_path, monkeypatch):
    producer, docs = fake_checkout(tmp_path, monkeypatch)
    source = producer.CurrentProduct()
    summary, flow, history = triple(10, "- 下一步：复核坐标")
    for name, text in zip(producer.FILES, (summary, flow, history), strict=True):
        (docs / name).write_bytes(text.encode())

    def read(text, *, reject=None):
        (docs / "项目状态.md").write_bytes(text.encode())
        if reject:
            with monkeypatch.context() as guard:
                guard.setattr(producer, "local_activity", lambda *_: pytest.fail("unexpected index"))
                with pytest.raises(ReadIssue, match=reject):
                    source()
            return
        return source().facts

    return summary, flow, history, read


@pytest.mark.parametrize(
    "heading",
    [
        "## **当前阶段**",
        "  ##   当前进度 ##",
        f"## 项目信息\n项目名称：{LOCALE}\n下一步：旧稿\n## 当前阶段",
    ],
)
def test_handoff_uses_visible_current_heading(handoff, heading):
    summary, flow, history, read = handoff
    text = summary.replace("## 当前阶段", heading)
    assert read(text) == parse(text, flow, history) == parse(summary, flow, history)


@pytest.mark.parametrize(
    "start,end",
    [("~~~md", "~~~"), ("````", "````"), ("<!--", "-->"), ("<pre>", "</pre>"), ("<code>", "</code>")],
)
def test_handoff_hidden_headings_do_not_truncate_or_supply_evidence(handoff, start, end):
    summary, flow, history, read = handoff
    sample = f"{start}\n## 旧记录\n项目名：别的项目\n下一步：旧稿\n风险：密码：示例\n"
    text = summary.replace("- 阶段：", sample + end + "\n- 阶段：")
    facts = read(text)
    assert facts == parse(text, flow, history) == parse(summary, flow, history)
    assert facts.progress.next_step == "复核坐标" and not facts.progress.risk
    read(summary + sample, reject="invalid_text")


def test_handoff_preserves_identity_and_rejects_competing_sections(handoff):
    summary, flow, history, read = handoff
    other = "## **项目信息**\n项目名称：别的项目\n"
    for text, error in [
        (summary.replace("## 当前阶段", other + "## 当前阶段"), "wrong_project"),
        (summary + other, "wrong_project"),
        (summary + "## **当前阶段**\n下一步：旧稿", "invalid_text"),
        ("## 阶段历史\n下一步：旧稿", "no_fields"),
    ]:
        with pytest.raises(ReadIssue, match=error):
            parse(text, flow, history)
        read(text, reject=error)


def test_handoff_rejects_short_assignments_but_keeps_product_copy(handoff):
    _, flow, history, read = handoff
    for template in ("{}", "说明，{}", "说明：{}", "说明。{}", "说明（{}）", "说明【{}】", "说明 {}"):
        for label in ("密码", "数据库密码", "**密钥**", "邀请码", "DB_PASSWORD", "API Key"):
            text, *_ = triple(10, "- 下一步：" + template.format(label + "：□"))
            with pytest.raises(ReadIssue, match="sensitive"):
                parse(text, flow, history)
            read(text, reject="sensitive")
    for phrase in ("复核密码重置的说明", "测试输入邀请码流程", "确认密码要求：至少 8 位"):
        text, *_ = triple(10, "- 下一步：" + phrase)
        assert read(text).progress.next_step == phrase


@pytest.mark.parametrize(
    "tail",
    ["", "  ## **决策台账**\n下一步：旧稿\n## 阶段历史\n" + "历史\n" * 12000],
    ids=["end", "ledger"],
)
def test_handoff_counts_raw_prefix_including_hidden_lines(handoff, tail):
    summary, flow, history, read = handoff
    prefix = summary.replace("\n", "\r\n") + "<!--\r\n## 旧记录\r\n"
    end = "\r\n-->\r\n  \r\n"
    text = prefix.ljust(32768 - len(end), "字") + end
    assert read(text + tail) == parse(summary, flow, history)
    read(text + "\n" + tail, reject="too_large")


def test_handoff_budget_counts_comments_before_visible_heading(handoff):
    summary, flow, history, read = handoff
    for start in ("<!--", "<!--\n"):
        text = (summary + start).ljust(32765, "字") + "-->"
        tail = "## 阶段历史\n下一步：旧稿\n"
        assert read(text + tail) == parse(summary, flow, history)
        read("\n" + text + tail, reject="too_large")
    read(summary + "## 阶段历史\n" + "x" * (512 * 1024), reject="too_large")


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    producer, docs = fake_checkout(tmp_path, monkeypatch)

    def write(day, text, *, stage="2-6"):
        for name, content in zip(producer.FILES, triple(day, text, stage=stage), strict=True):
            (docs / name).write_text(content, encoding="utf8")

    @contextmanager
    def open_app():
        with api(producer.CurrentProduct(), tmp_path.resolve() / "review") as client:
            login(client)
            yield client

    return SimpleNamespace(write=write, open=open_app)


def load(client, *, refresh=True):
    if refresh:
        result = client.post(PREFIX + "refresh", json={"mode": "current", "confirm": True})
    else:
        result = client.get(PREFIX + "state")
    result.raise_for_status()
    return result.json()["cards"][0]


def steps(card):
    return [p for p in card["pending"] if p["field"] == "next_step"]


def action(client, card, verb, status=200):
    body = dict(id=card["id"], version=card["version"], confirm=True, action=verb)
    path = "decide"
    if verb in ("accept", "ignore"):
        path = "review"
        (only,) = steps(card)
        body["changes"] = [only["id"]]
    result = client.post(PREFIX + path, json=body)
    assert result.status_code == status
    if status == 200:
        return result.json()["cards"][0]


def proof(day, origin):
    return dict(
        kind="progress_file",
        source_id=None,
        label="本机项目交接 · " + origin,
        observed_at=timestamp(f"2026-06-{day}"),
    )


def check_pending(client, card, day, origin):
    (item,) = steps(card)
    expected = proof(day, origin)
    assert card["facts"]["origins"]["next_step"] == origin
    assert item["proposed"] == STEP and item["evidence"] == expected["label"]
    with client.app.state.db() as db:
        row = db.get(Proposal, item["id"])
        assert row.state == "pending" and row.evidence == [expected]
        assert row.effective_at == expected["observed_at"] == card["facts"]["clock"]
        return row.version


def check_saved(client, expected, decision="accepted"):
    with client.app.state.db() as db:
        p = db.scalar(select(Project))
        events = db.scalars(select(ProjectEvent).where(ProjectEvent.action == decision)).all()
        assert len(events) == 1 and events[0].evidence == [expected]
        source = db.get(Proposal, events[0].proposal_id)
        assert source.state == decision and source.evidence == [expected]
        if decision == "accepted":
            assert p.next_step == STEP and p.provenance["next_step"] == [expected]
        else:
            assert not p.next_step and "next_step" not in p.provenance


@pytest.mark.parametrize(
    "first,second,origin,day",
    [
        (IN_LAST, DIRECT, NEXT, 11),
        (DIRECT, IN_LAST, LAST, 11),
        (DIRECT, DIRECT, NEXT, 11),
        (IN_LAST, IN_LAST, LAST, 11),
        (IN_LAST, DIRECT, NEXT, 10),
    ],
)
def test_same_text_tracks_current_location_and_source_date_across_restart(
    local, first, second, origin, day
):
    local.write(10, first)
    with local.open() as c:
        old = action(c, load(c), "follow")
        local.write(day, second)
        current = load(c)
        action(c, old, "accept", 409)
        action(c, old, "ignore", 409)
        version = check_pending(c, current, day, origin)
        repeated = load(c)
        assert repeated["version"] == current["version"]
        assert check_pending(c, repeated, day, origin) == version
    with local.open() as c:
        preview = load(c, refresh=False)
        assert preview["pending"] == current["pending"]
        result = action(c, preview, "accept")
        assert not steps(result)
        check_saved(c, proof(day, origin))
    with local.open() as c:
        assert not steps(load(c))
        check_saved(c, proof(day, origin))


@pytest.mark.parametrize(
    "marker", ["未定", "暂无", "无", "", "待定。", "未定。", "待填写", "...", "未定／暂无／无"]
)
def test_explicit_unknown_blocks_fallback_and_removes_only_pending_suggestion(local, marker):
    local.write(10, IN_LAST)
    with local.open() as c:
        before = action(c, load(c), "follow")
        local.write(11, IN_LAST + "\n- 下一步：" + marker)
        now = load(c)
        assert not steps(now) and not now["facts"]["progress"]["next_step"]
        assert "next_step" not in now["facts"]["origins"]
        assert "没有可靠的下一步" in reply(c, now, "下一步呢？")["answer"]
        action(c, before, "accept", 409)
        assert [p["field"] for p in now["pending"]] == ["stage"]
    with local.open() as c:
        assert not steps(load(c, refresh=False))
        local.write(12, IN_LAST)
        check_pending(c, load(c), 12, LAST)


def test_old_inferred_value_cannot_be_accepted_after_reopening_with_explicit_none(local):
    # Recreate the fields and proof that the old parser stored for this summary.
    local.write(10, IN_LAST + "\n" + DIRECT)
    with local.open() as c:
        stale = action(c, load(c), "follow")
        check_pending(c, stale, 10, NEXT)
    local.write(10, IN_LAST + "\n- 下一步：无")
    with local.open() as c:
        action(c, stale, "accept", 409)
        latest = load(c, refresh=False)
        assert not steps(latest) and not latest["saved"]["next_step"]
        assert latest["history"] == stale["history"]
    with local.open() as c:
        assert not steps(load(c))


def test_only_missing_field_falls_back_and_real_instruction_wins():
    for key in ("下一步", "下一步行动", "next_step"):
        f = parse(*triple(10, IN_LAST + f"\n- {key}：无障碍测试。"))
        assert f.progress.next_step == "无障碍测试。" and f.origins["next_step"] == NEXT
        assert not parse(*triple(10, IN_LAST + f"\n- {key}：无")).progress.next_step
    assert not parse(*triple(10, "- 上次停在：正在核对。下一步：未定。")).progress.next_step
    plan = "无障碍测试 / 检查样本。"
    assert parse(*triple(10, "- 下一步：" + plan)).progress.next_step == plan


def test_next_step_evidence_refers_to_the_current_field_not_activity(local):
    with local.open() as c:
        for day, (text, source) in enumerate(
            [(IN_LAST, LAST), (DIRECT, NEXT), (IN_LAST + "\n- 下一步：未定", "")], 10
        ):
            local.write(day, text)
            current = load(c)
            if "上次停在" in text:
                assert current["facts"]["last"] == "刚复查。下一步：" + STEP
            for question in ("下一步呢？", "下一步的依据是什么？"):
                result = reply(c, current, question)
                assert result["evidence"] == (source or "项目状态")
                if source:
                    assert STEP in result["answer"]
                else:
                    assert "没有可靠的下一步" in result["answer"] and STEP not in result["answer"]
            assert reply(c, current, "识别依据是什么？")["evidence"] == "工作区与产品标识"


@pytest.mark.parametrize("choice", ["accept", "ignore"])
def test_reviewed_history_is_not_relabelled_or_reopened_for_the_same_value(local, choice):
    local.write(10, IN_LAST)
    with local.open() as c:
        previous = action(c, action(c, load(c), "follow"), choice)
        for day, field in [(11, DIRECT), (12, DIRECT), (13, IN_LAST)]:
            local.write(day, field)
            current = load(c)
            assert not steps(current)
            assert current["history"] == previous["history"]
            assert current["saved"] == previous["saved"]
    with local.open() as c:
        item = load(c)
        assert not steps(item)
        if choice == "ignore":
            assert item["dismissed"] == ["next_step"]
            check_pending(c, action(c, item, "reopen"), 13, LAST)
            check_saved(c, proof(10, LAST), "ignored")
        else:
            local.write(14, IN_LAST + "\n- 下一步：暂无")
            current = load(c)
            assert current["saved"]["next_step"] == STEP and not steps(current)
            check_saved(c, proof(10, LAST))


@pytest.mark.parametrize("choice", ["accept", "ignore"])
@pytest.mark.parametrize("label", [LAST, NEXT])
def test_legacy_stale_proof_detected_even_when_saved_facts_equal_input(local, choice, label):
    local.write(11, DIRECT)
    with local.open() as c:
        stale = action(c, load(c), "follow")
        key = steps(stale)[0]["id"]
        old = proof(10, label)
        with c.app.state.db() as db:
            # Earlier builds stored the new facts and left the pending origin behind.
            item = db.get(Proposal, key)
            item.evidence = [old]
            item.effective_at = old["observed_at"]
            db.commit()
    with local.open() as c:
        display = load(c, refresh=False)
        assert steps(display)[0]["evidence"] == proof(11, NEXT)["label"]
        with c.app.state.db() as db:
            assert db.get(Proposal, key).evidence == [old]
        action(c, stale, choice, 409)
        fixed = load(c)
        assert fixed["version"] > stale["version"]
        check_pending(c, fixed, 11, NEXT)
        action(c, fixed, choice)
    with local.open() as c:
        assert not steps(load(c))
        check_saved(c, proof(11, NEXT), "accepted" if choice == "accept" else "ignored")
