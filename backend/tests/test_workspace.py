"""Project recognition, versioned evidence and human review. All workspaces are synthetic."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select

from app.api.workspace import COOKIE
from app.core.errors import AppError
from app.models.library import Project
from app.models.workspace import CaptureBase, WorkspaceLink
from app.repositories import sessions
from app.repositories.database import database
from app.schemas.workspace import Activity, Ask, Choice, FieldSelection, Refresh, Scenario, Scope
from app.services.research import digest, timestamp
from app.services.workspace import Register
from app.tools import workspace as local
from app.tools.documents import ReadIssue
from app.tools.workspace_example import EXAMPLE, FLOW, HISTORY, SUMMARY, sample_capture
from workspace_trial.web import application, prepare

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
ORIGIN = "http://127.0.0.1:8477"
PREFIX = "/api/v1/workspace/"
OWNER = "test-one"
LOCALE = "棠页阅读"
NOW = timestamp("2026-12-24 16:00")


def parse(summary=SUMMARY, flow=FLOW, history=HISTORY, **kwargs):
    return local.parse_facts(LOCALE, summary, flow, history, now=NOW, **kwargs)


def rejected(reason, call, *args, **kwargs):
    with pytest.raises(ReadIssue) as info:
        call(*args, **kwargs)
    assert info.value.code == reason


def test_evidence_from_current_section_only_and_no_invented_dates():
    f = parse()
    assert f.state == "checking" and f.accepted == "阶段2-1" and f.phase == "阶段2-2"
    assert f.recorded_phase == f.phase
    assert f.accepted_on == "2026-11-12 09:00"
    assert f.progress.stage == "阶段 2-2 · 原句定位"
    assert f.progress.due is None
    assert f.origins == {"stage": "流程状态与项目状态", "next_step": "项目状态 · 下一步"}
    assert f.clock == timestamp("2026-11-12T16:00:00Z")
    assert not f.conflicts
    assert "旧方案" not in f.model_dump_json()


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("阶段 2-2", "阶段2-2"),
        ("2-2 原句定位", "阶段2-2"),
        ("2 后端（第 2 阶段，原句定位）", "阶段2-2"),
        ("阶段 3 前端", "阶段3"),
        ("1 技术适配", "阶段1"),
        ("待核对", ""),
        ("正在测试阶段3-1的旧任务", ""),
    ],
)
def test_phase_syntax(raw, expected):
    assert local.phase_of(raw) == expected


@pytest.mark.parametrize(
    "status,state", [("做中", "doing"), ("等验收", "checking"), ("自检没过", "failed")]
)
def test_status_is_not_pass(status, state):
    f = parse(flow=FLOW.replace("等验收", status), history="2026-11-12 11:01  阶段2-2 自检通过")
    assert f.state == state and not f.accepted
    assert not f.accepted_on


def test_most_recent_explicit_event_even_out_of_order():
    f = parse(
        history=HISTORY
        + "2026-11-01 08:55  阶段1 验收通过 → 阶段2-1\n"
        + "2026-11-13 10:00  阶段2-2 自检通过\n2026-11-14 09:00  阶段2-2 等验收\n"
    )
    assert f.accepted == "阶段2-1" and f.accepted_on.endswith("09:00")


@pytest.mark.parametrize(
    "needle,replacement,reason",
    [
        ("棠页阅读", "橙页阅读", "wrong_project"),
        ("## 当前阶段", "## 过去", "no_fields"),
        ("## 当前阶段", "## 过去\n## 当前阶段", "invalid_text"),
        ("- 阶段：", "- 阶段：相互矛盾\n- 阶段：", "invalid_text"),
        ("- 阶段：", "- 项目名称：别的项目\n- 阶段：", "wrong_project"),
        ("- 阶段：", "- 风险：<b>错误</b>\n- 阶段：", "sensitive"),
        ("- 阶段：", "- 风险：来自/Users/example/fake\n- 阶段：", "sensitive"),
        ("- 阶段：", "- 风险：密码：测试禁止记录\n- 阶段：", "sensitive"),
        ("- 阶段：", "- 风险：\u202e伪装\n- 阶段：", "sensitive"),
        ("- 阶段：", "- 风险：" + ("字" * 501) + "\n- 阶段：", "invalid_text"),
        ("- 阶段：", "~~~\n- 阶段：", "invalid_text"),
        ("- 阶段：", "- 截止日期：上周五\n- 阶段：", "invalid_text"),
        ("- 阶段：", "- 期限：2026-02-30\n- 阶段：", "invalid_text"),
        ("2026-11-13", "2099-11-13", "invalid_text"),
        ("2026-11-13", "2026-11-31", "invalid_text"),
        ("2026-11-13", "2026-11-00", "invalid_text"),
        ("2026-11-13", "2026-11-13 29:00", "invalid_text"),
        ("2026-11-13", "周三", "invalid_text"),
    ],
)
def test_corrupt_or_ambiguous_header_fail_closed(needle, replacement, reason):
    rejected(reason, parse, SUMMARY.replace(needle, replacement))


@pytest.mark.parametrize(
    "value",
    [
        "上周五。",
        "2026-02-30",
        "2026-08-20。",
        "待定。另约",
        "未知／2026-08-20",
        "未定（预计下周）",
        "无期限，待确认",
        "。",
        "未知。\n- 期限：2026-08-20",
        "2026-08-20\n- 期限：未知。",
    ],
)
def test_unknown_deadline_cannot_hide_other_content(value):
    rejected("invalid_text", parse, SUMMARY.replace("- 阶段：", f"- 截止日：{value}\n- 阶段："))


def test_unknown_deadline_is_specific_to_due_and_still_requires_other_facts():
    rejected("invalid_text", parse, SUMMARY.replace("2026-11-13", "待定。"))
    rejected("sensitive", parse, SUMMARY.replace("- 阶段：", "- 截止日：未知。<b>\n- 阶段："))
    rejected("no_fields", parse, "## 当前阶段\n- 截止日：未知。", "", "", modified=NOW)
    facts = parse(SUMMARY.replace("- 阶段：", "- 截止日：未知。\n- 风险：未知。\n- 阶段："))
    assert facts.progress.risk == "未知。" and "due" not in facts.origins


@pytest.mark.parametrize(
    "flow,history",
    [
        (FLOW + FLOW, HISTORY),
        ("阶段=阶段2-2", HISTORY),
        (FLOW.replace("等验收", "已上线"), HISTORY),
        (FLOW, HISTORY.replace("2026", "2099")),
        (FLOW, HISTORY.replace("11-12", "11-32")),
    ],
)
def test_no_invalid_gate_record(flow, history):
    rejected("invalid_text", parse, flow=flow, history=history)


def test_fallback_summary_and_clean_links():
    f = parse(
        "# 项目状态\n## 当前状态\n- **进度摘要**：已自检。下一步：核对[摘记](https://example.com)。\n- 截止日：未定\n",
        flow="",
        history="",
        modified=NOW - 600,
    )
    assert f.progress.next_step == "核对摘记。" and f.origins["next_step"].endswith("上次停在")
    assert f.state == "unknown" and not f.accepted and f.clock == NOW - 600 and not f.progress.due
    assert "https://" not in f.model_dump_json()


def test_conflicting_phase_suppresses_entire_update():
    f = sample_capture("conflict").facts
    assert f.phase == "阶段2-2" and f.recorded_phase == "阶段2-3"
    assert set(f.conflicts) == {"stage", "next_step", "due"}
    assert not f.progress.model_dump(exclude_unset=True) and not f.origins


def test_evidence_ignores_cwd_as_contents_and_only_counts_matching_sessions(tmp_path):
    root = tmp_path.resolve()
    product = root / "projects" / "a_%"
    index = root / "local.sqlite"
    with closing(sqlite3.connect(index)) as db:
        db.execute("CREATE TABLE sessions(id INTEGER PRIMARY KEY,agent TEXT,session_id TEXT,cwd TEXT)")
        db.executemany(
            "INSERT INTO sessions(agent,session_id,cwd) VALUES(?,?,?)",
            [
                ("codex", "opaque-a", str(root)),
                ("codex", "opaque-a", str(product / "backend")),
                ("codex", "opaque-b", str(root)),
                ("dsh", "opaque-c", str(product)),
                ("deepseek-harness", "opaque-c", str(product)),
                ("codex", "opaque-d", str(product) + "more"),
                ("codex", "opaque-e", str(product.parent / "another")),
                ("codex", "opaque-f", str(product.parent / "a_Q")),
            ],
        )
        db.commit()
    before = index.stat().st_mtime_ns
    output = local.session_inventory(index, root, product, match=True, busy=True)
    assert [(x.engine, x.sessions, x.direct) for x in output.runners] == [
        ("Codex", 2, 1),
        ("DeepSeek Harness", 1, 1),
    ]
    assert output.workspace_match and set(output.notices) == {"scope_only", "index_busy"}
    assert index.stat().st_mtime_ns == before and list(root.iterdir()) == [index]
    assert str(root) not in output.model_dump_json() and "opaque" not in output.model_dump_json()


def test_index_only_reads_a_table(tmp_path):
    root = tmp_path.resolve()
    index = root / "view.sqlite"
    with closing(sqlite3.connect(index)) as db:
        db.execute("CREATE VIEW sessions AS SELECT 1")
    rejected("unreadable", local.session_inventory, index, root, root / "app")


def test_untrusted_runner_and_incomplete_evidence_are_not_exposed():
    a = local.summarize_sessions(
        [
            ("untrusted-command", "s", True),
            ("dsh", "s", True),
            ("codex", None, True),
            (None, "s", False),
            ("codex", "", False),
        ]
    )
    assert a.notices == ["partial"] and sum(x.sessions for x in a.runners) == 2
    assert "untrusted-command" not in a.model_dump_json()
    large = local.summarize_sessions(("codex", str(j), True) for j in range(10002))
    assert large.runners[0].sessions == 10000 and large.notices == ["partial"]


def test_no_index_permission_does_not_read_metadata(monkeypatch, tmp_path):
    def off():
        raise ReadIssue("index_off")

    monkeypatch.setattr(local, "require_orca_index", off)
    monkeypatch.setattr(local, "local_location", lambda _: pytest.fail("unexpected lookup"))
    assert local.local_activity(tmp_path, tmp_path / "p") == Activity(notices=["index_off"])


def fake_checkout(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import current_product as producer

    root = tmp_path.resolve()
    (root / "kit.sh").touch()
    project = root / "projects" / LOCALE
    docs = project / "docs"
    docs.mkdir(parents=True)
    for name, data in zip(producer.FILES, (SUMMARY, FLOW, HISTORY), strict=True):
        (docs / name).write_text(data, encoding="utf8")
    monkeypatch.setattr(producer, "BACKEND", project / "backend")
    monkeypatch.setattr(producer, "local_activity", lambda *_args: Activity())
    return producer, docs


def test_reader_only_uses_three_named_files(tmp_path, monkeypatch):
    producer, docs = fake_checkout(tmp_path, monkeypatch)
    (docs / "其他文档.md").write_text("not a project")
    source = producer.CurrentProduct()
    assert source().facts == parse() and source.scope.mode == "current"
    assert str(tmp_path) not in source().model_dump_json()
    copied = docs / "项目状态.md"
    copy = docs / "原始.md"
    copied.rename(copy)
    copied.symlink_to(copy)
    with pytest.raises(ReadIssue):
        source()


def test_reader_detects_replacement_between_read_and_use(tmp_path, monkeypatch):
    producer, docs = fake_checkout(tmp_path, monkeypatch)

    def replace(*_args):
        (docs / "流程状态.txt").write_text("new")
        return Activity()

    monkeypatch.setattr(producer, "local_activity", replace)
    rejected("changed", producer.CurrentProduct())


class FakeProduct:
    def __init__(self, workspace="root", product="product", name=LOCALE):
        self.scope = Scope(
            mode="current", workspace=digest(workspace), product=digest(product), name=name
        )
        self.scenario = "start"
        self.fail = None
        self.transform = None
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if self.fail:
            raise self.fail
        c = sample_capture(self.scenario).model_copy(update={"scope": self.scope})
        return self.transform(c) if self.transform else c


@pytest.fixture
def trial(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    dbdir = tmp_path.resolve() / "empty"
    dbdir.mkdir()
    with database(dbdir) as db:
        CaptureBase.metadata.create_all(db.kw["bind"])
        yield Register(db, FakeProduct())


def choose(reg, card, action, user=OWNER):
    return reg.action(
        user, Choice(id=card.id, version=card.version, confirm=True, action=action)
    ).cards[0]


def pick(reg, card, action="accept", fields=None, *, ids=None, user=OWNER):
    changes = ids or [d.id for d in card.pending if not fields or d.field in fields]
    return reg.action(
        user,
        FieldSelection(id=card.id, version=card.version, confirm=True, action=action, changes=changes),
        reviewing=True,
    ).cards[0]


def refresh(reg, mode="current", user=OWNER):
    return reg.refresh(user, mode).cards[0]


def ask(reg, card, q, user=OWNER):
    return reg.ask(user, Ask(id=card.id, version=card.version, question=q))


def conflict(call, *args, status=409, **kwargs):
    with pytest.raises(AppError) as caught:
        call(*args, **kwargs)
    assert caught.value.status == status


def follow(reg, mode="current"):
    return choose(reg, refresh(reg, mode), "follow")


def test_candidate_and_follow_are_distinct_from_field_consent(trial):
    c = refresh(trial)
    assert c.status == "candidate" and not c.pending and not c.saved.stage
    assert [e.action for e in c.history] == ["candidate"]
    again = refresh(trial)
    assert again.id == c.id and again.version == c.version
    active = choose(trial, c, "follow")
    assert active.status == "active" and not active.saved.stage
    assert [d.field for d in active.pending] == ["stage", "next_step"]
    assert all(not d.changed for d in active.pending)
    first = pick(trial, active, fields=["stage"])
    assert first.saved.stage and not first.saved.next_step
    assert [d.field for d in first.pending] == ["next_step"]
    assert first.pending == refresh(trial).pending
    done = pick(trial, first)
    assert not done.pending and done.saved.next_step and not done.saved.due
    assert sum(e.action == "accepted" for e in done.history) == 2
    with trial.db() as db:
        record = db.scalar(select(Project).where(Project.owner_id == OWNER))
        assert record.provenance["stage"] and record.provenance["next_step"]
        row = db.scalar(select(WorkspaceLink))
        assert "session_id" not in str(row.activity) and row.identity == local.identity(
            trial.source.scope
        )


def test_same_scope_one_candidate_independent_of_runner_or_display_name(trial):
    original = refresh(trial)
    trial.source = FakeProduct(name="棠页·改名")
    trial.source.transform = lambda c: c.model_copy(update={"activity": Activity()})
    changed = refresh(trial)
    assert original.id == changed.id
    assert changed.activity == Activity() and changed.version == original.version
    assert choose(trial, original, "follow").id == original.id


@pytest.mark.parametrize("other", [("another", "product"), ("root", "sibling")])
def test_same_name_different_scope_remains_separate_and_cannot_be_asked_or_modified(trial, other):
    c = refresh(trial)
    twin = Register(trial.db, FakeProduct(*other))
    assert not twin.state(OWNER, "current").cards
    second = refresh(twin)
    assert c.id != second.id and c.name == second.name
    assert [r.id for r in twin.state(OWNER, "current").cards] == [second.id]
    conflict(choose, twin, c, "follow")
    conflict(ask, twin, c, "阶段")
    with trial.db() as db:
        assert db.scalar(select(func.count()).select_from(WorkspaceLink)) == 2


def test_owner_and_sample_boundaries(trial):
    sample = follow(trial, "example")
    real = follow(trial)
    assert sample.name == real.name and sample.pending and real.pending
    assert all(d.evidence == "虚构演练 · " + sample.facts.origins[d.field] for d in sample.pending)
    assert all(d.evidence == "本机项目交接 · " + real.facts.origins[d.field] for d in real.pending)
    other = refresh(trial, user="another-person")
    assert len({sample.id, real.id, other.id}) == 3
    conflict(choose, trial, real, "pause", "another-person", status=404)
    conflict(ask, trial, real, "下一步", "another-person", status=404)
    conflict(pick, trial, real, user="another-person", status=404)
    conflict(pick, trial, real, ids=[real.pending[0].id, sample.pending[1].id])
    assert not refresh(trial).saved.stage
    pick(trial, sample)
    assert not refresh(trial).saved.stage and not refresh(trial, user="another-person").pending


@pytest.mark.parametrize("action", ["resume", "reopen", "pause", "restore"])
def test_wrong_state_rejected(trial, action):
    conflict(choose, trial, refresh(trial), action)


def test_do_not_read_hidden_or_paused_products(trial):
    hide = choose(trial, refresh(trial), "hide")
    assert hide.status == "hidden"
    calls = trial.source.calls
    assert refresh(trial).status == "hidden"
    assert trial.source.calls == calls
    c = choose(trial, hide, "restore")
    assert trial.source.calls == calls + 1 and c.status == "candidate"
    active = choose(trial, c, "follow")
    partial = pick(trial, active, fields=["stage"])
    pause = choose(trial, partial, "pause")
    assert not pause.pending
    trial.source.scenario = "change"
    calls = trial.source.calls
    assert refresh(trial).saved == partial.saved and trial.source.calls == calls
    assert "上次核对" in ask(trial, pause, "最近").answer
    current = choose(trial, pause, "resume")
    assert trial.source.calls == calls + 1 and current.saved == partial.saved
    assert [d.field for d in current.pending] == ["next_step", "due"]


def test_only_changed_fields_and_explicit_deadline(trial):
    old = pick(trial, follow(trial))
    trial.source.scenario = "change"
    changed = refresh(trial)
    assert [d.field for d in changed.pending] == ["next_step", "due"]
    step, limit = changed.pending
    assert step.changed and step.before == old.saved.next_step and "相同句子" in step.proposed
    assert not limit.changed and limit.before is None and limit.proposed == "2026-11-18"
    kept = pick(trial, changed, fields=["due"])
    assert str(kept.saved.due) == "2026-11-18" and kept.saved.next_step == old.saved.next_step
    assert "上次采纳" in ask(trial, kept, "下一步呢").answer
    applied = pick(trial, kept)
    assert not applied.pending and "相同句子" in applied.saved.next_step
    assert any(
        x.before.next_step == old.saved.next_step and x.after.next_step == step.proposed
        for x in applied.history
    )


def test_ignore_one_field_does_not_silently_reappear(trial):
    skip = pick(trial, follow(trial), "ignore", ["next_step"])
    assert skip.dismissed == ["next_step"]
    assert refresh(trial).pending == skip.pending
    trial.source.fail = ReadIssue("unreadable")
    assert not refresh(trial).pending
    trial.source.fail = None
    assert [x.field for x in refresh(trial).pending] == ["stage"]
    restored = choose(trial, refresh(trial), "reopen")
    assert not restored.dismissed and len(restored.pending) == 2
    skip = pick(trial, restored, "ignore")
    assert not skip.pending
    trial.source.scenario = "change"
    new = refresh(trial)
    assert [x.field for x in new.pending] == ["next_step", "due"] and new.dismissed == ["stage"]


def test_decline_stale_previews_before_follow_and_accept(trial):
    c = refresh(trial)
    trial.source.scenario = "change"
    conflict(choose, trial, c, "follow")
    updated = refresh(trial)
    assert updated.status == "candidate" and updated.version > c.version
    active = choose(trial, updated, "follow")
    trial.source.scenario = "conflict"
    conflict(pick, trial, active)
    new = refresh(trial)
    assert not new.saved.next_step and not new.pending and new.facts.conflicts
    assert "不一致" in ask(trial, new, "当前进度").answer


def test_no_new_data_on_source_errors_and_old_values_remain(trial):
    old = pick(trial, follow(trial))
    trial.source.scenario = "change"
    new = refresh(trial)
    for failure, reason in [
        (ReadIssue("changed"), "changed"),
        (OSError("personal path"), "unavailable"),
    ]:
        trial.source.fail = failure
        report = trial.refresh(OWNER, "current")
        assert report.warning == reason
        stale = report.cards[0]
        assert stale.error == reason and stale.saved == old.saved and not stale.pending
        assert "personal path" not in report.model_dump_json()
        conflict(pick, trial, new)
    trial.source.fail = None
    assert len(refresh(trial).pending) == 2
    trial.source.scenario = "start"
    stale = refresh(trial)
    assert stale.error == "stale" and stale.saved == old.saved and not stale.pending
    assert "上次核对" in ask(trial, stale, "现在进度").answer


def test_missing_or_mismatched_source_does_not_add_project(trial):
    trial.source.fail = ReadIssue("no_fields")
    assert not trial.refresh(OWNER, "current").cards
    trial.source.fail = None
    trial.source.transform = lambda c: c.model_copy(update={"scope": EXAMPLE})
    board = trial.refresh(OWNER, "current")
    assert not board.cards and board.warning == "wrong_project"


def test_single_session_without_product_files_cannot_create_candidate(trial):
    from app.schemas.workspace import Facts

    activity = local.summarize_sessions([("codex", "one", True)], workspace_match=True)
    trial.source.transform = lambda c: c.model_copy(
        update={"facts": Facts(progress={}, clock=NOW), "activity": activity}
    )
    board = trial.refresh(OWNER, "current")
    assert not board.cards and board.warning == "no_fields"
    trial.source.transform = None
    card = refresh(trial)
    assert card.status == "candidate"
    assert "任务请求本身不能证明" in ask(trial, card, "识别依据").answer


def test_multiple_tabs_commit_once(trial):
    c = follow(trial)

    def submit(action):
        try:
            return pick(trial, c, action).version
        except AppError as exc:
            return -exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(submit, ["accept", "ignore"]))
    assert sorted(result) == [-409, c.version + 1]
    current = refresh(trial)
    assert not current.pending and bool(current.saved.stage) != bool(current.dismissed)


def test_example_conflicts_version_and_recovery(trial):
    c = pick(trial, follow(trial, "example"))
    command = Scenario(confirm=True, version=c.version, example="conflict")
    held = trial.scenario(OWNER, command).cards[0]
    assert held.saved == c.saved and held.facts.conflicts and not held.pending
    conflict(trial.scenario, OWNER, command)
    paused = choose(trial, held, "pause")
    conflict(trial.scenario, OWNER, Scenario(confirm=True, version=paused.version, example="change"))
    resumed = choose(trial, paused, "resume")
    change = trial.scenario(
        OWNER, Scenario(confirm=True, version=resumed.version, example="change")
    ).cards[0]
    assert len(change.pending) == 2 and not change.facts.conflicts
    assert trial.source.calls == 0


def test_restart_recovers_personal_decisions_across_independent_instances(tmp_path):
    folder = tmp_path.resolve() / "check"
    folder.mkdir()
    source = FakeProduct()
    with database(folder) as db:
        CaptureBase.metadata.create_all(db.kw["bind"])
        r = Register(db, source)
        c = pick(r, follow(r), fields=["stage"])
        c = pick(r, c, "ignore")
        hidden = choose(r, refresh(r, "example"), "hide")
    with database(folder) as db:
        CaptureBase.metadata.create_all(db.kw["bind"])
        r = Register(db, source)
        assert r.state(OWNER, "current").cards[0] == c
        assert refresh(r, "example") == hidden
        assert not refresh(r).pending and c.dismissed == ["next_step"]
        assert choose(r, refresh(r), "reopen").pending[0].field == "next_step"


@pytest.mark.parametrize(
    "question,expected",
    [
        ("做到哪了？", "阶段2-1"),
        ("通过验收了么？", "等待本人验收"),
        ("下一步怎么做", "插入目录"),
        ("截止时间呢", "没有明确"),
        ("DDL", "没有明确"),
        ("识别依据", "DeepSeek"),
        ("做什么产品", "长文"),
        ("有哪些风险", "没有待核对"),
        ("替我删除", "没有修改"),
        ("未来天气", "依据不足"),
    ],
)
def test_ask_is_grounded_only_in_selected_snapshot(trial, question, expected):
    c = refresh(trial)
    result = ask(trial, c, question)
    assert expected in result.answer and result.evidence
    assert trial.state(OWNER, "current").cards[0] == c and trial.source.calls == 1


def test_explicit_consent_all_writes_and_no_extra_data():
    for model, body in [
        (Refresh, {"mode": "current"}),
        (Choice, {"id": "0" * 32, "version": 1, "action": "hide"}),
        (Scenario, {"example": "start", "version": 1}),
        (FieldSelection, {"id": "0" * 32, "version": 1, "action": "accept", "changes": ["2" * 32]}),
    ]:
        assert model.model_validate({**body, "confirm": True}).confirm
        for bad in [1, None, False, "yes", "true"]:
            with pytest.raises(ValidationError):
                model.model_validate({**body, "confirm": bad})
        with pytest.raises(ValidationError):
            model.model_validate({**body, "confirm": True, "owner": "any"})


def test_duplicate_or_empty_choice_is_invalid():
    for ids in [[], ["9" * 32] * 2, [str(j) * 32 for j in range(5)], ["bad"]]:
        with pytest.raises(ValidationError):
            FieldSelection(id="0" * 32, version=1, confirm=True, action="accept", changes=ids)


@pytest.fixture
def http(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    app = application(FakeProduct(), tmp_path.resolve() / "test")
    with TestClient(
        app, base_url=ORIGIN, client=("127.0.0.1", 44888), headers={"X-Shizhi-Action": "1"}
    ) as client:
        yield client


def login(client):
    cfg = client.app.state.config.read()
    client.cookies.set(COOKIE, sessions.login(client.app.state.db, cfg.invite, cfg.invite))


def error(response, status):
    assert response.status_code == status
    assert list(response.json()) == ["error"]
    assert set(response.json()["error"]) == {"code", "message"}


def test_unauthenticated_reads_no_scans(http):
    assert http.get(PREFIX + "access").json() == {"ready": False}
    http.cookies.set("shizhi_demo", "unrelated")
    http.cookies.set(sessions.COOKIE, "different")
    error(http.get(PREFIX + "state"), 401)
    for path in ["refresh", "review", "decide", "ask", "scenario"]:
        error(http.post(PREFIX + path, json={"mode": "current", "confirm": True}), 401)
    assert http.app.state.register.source.calls == 0
    login(http)
    assert http.get(PREFIX + "access").json() == {"ready": True}


def test_static_and_api_restrict_origins_and_payloads(http):
    login(http)
    body = {"mode": "current", "confirm": True}
    for headers, status in [
        ({"Origin": "https://example.org"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Host": "example.org"}, 403),
        ({"Content-Type": "text/plain"}, 415),
        ({"X-Shizhi-Action": "0"}, 403),
    ]:
        error(http.post(PREFIX + "refresh", json=body, headers=headers), status)
    error(http.post(PREFIX + "refresh", json={**body, "padding": "p" * 8200}), 413)
    for unsafe in [
        {"confirm": 1},
        {"confirm": False},
        {"mode": "another"},
        {"path": "~"},
        {"cwd": "test"},
        {"provider": "api"},
        {"owner_id": "other"},
        {"url": "example.org"},
    ]:
        error(http.post(PREFIX + "refresh", json={**body, **unsafe}), 422)
    for path in [
        "/api/v1/login",
        "/api/v1/library",
        "/docs",
        "/openapi.json",
        "/project-assets/.env",
        "/phone",
    ]:
        error(http.get(path), 404)
    page = http.get("/today")
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert "no-store" in page.headers["cache-control"] and "<script defer" in page.text
    assert http.app.state.register.source.calls == 0


def test_full_json_protocol_and_two_tabs(http):
    login(http)
    body = {"mode": "current", "confirm": True}
    assert http.get(PREFIX + "state").json()["cards"] == []
    result = http.post(PREFIX + "refresh", json=body)
    assert result.status_code == 200
    c = result.json()["cards"][0]
    assert not any(x in result.text for x in ("cwd", "agent_id", "session_id", "owner_id", "/Users/"))
    grant = {"id": c["id"], "version": c["version"], "confirm": True, "action": "follow"}
    one = http.post(PREFIX + "decide", json=grant)
    assert one.status_code == 200
    error(http.post(PREFIX + "decide", json=grant), 409)
    new = one.json()["cards"][0]
    decision = {
        **grant,
        "version": new["version"],
        "action": "accept",
        "changes": [new["pending"][0]["id"]],
    }
    error(http.post(PREFIX + "review", json={**decision, "confirm": False}), 422)
    applied = http.post(PREFIX + "review", json=decision)
    assert applied.status_code == 200 and applied.json()["cards"][0]["saved"]["stage"]
    error(http.post(PREFIX + "review", json=decision), 409)
    card = http.get(PREFIX + "state").json()["cards"][0]
    ref = {"id": card["id"], "version": card["version"]}
    for q in ["   ", "密码：这部分不能入库", "问" * 301]:
        error(http.post(PREFIX + "ask", json={**ref, "question": q}), 422)
    a = http.post(PREFIX + "ask", json={**ref, "question": "下一步呢"})
    assert a.status_code == 200 and "插入目录" in a.json()["answer"]
    assert http.get(PREFIX + "state").json()["cards"][0] == card
    http.cookies.clear()
    error(http.get(PREFIX + "state"), 401)


def test_trial_dir_refuses_another_database_or_user_instance(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", str(root))
    with pytest.raises(RuntimeError):
        prepare(root / "demo")
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR")
    real = root / "foreign"
    real.mkdir()
    (real / "data").mkdir()
    with pytest.raises(RuntimeError):
        prepare(real)
    assert not (real / ".env").exists()
    link = root / "redirect"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(RuntimeError):
        prepare(link)
    safe = root / "trial"
    cfg = prepare(safe)
    (cfg.paths.data / "shizhi.sqlite3").symlink_to(real / "data/nope")
    with pytest.raises(RuntimeError):
        prepare(safe)
    assert not (real / "data/nope").exists()


def test_combined_question_and_personal_record_distinguished(trial):
    c = refresh(trial)
    q = ask(trial, c, "现在做的是哪个项目、方向是什么、做到哪了，接下来要做什么？")
    assert all(k in q.answer for k in ["棠页阅读", "长文", "阶段2-1", "阶段 2-2", "插入目录"])
    assert "还没有采纳" in ask(trial, c, "我采纳了哪些？").answer
    active = choose(trial, c, "follow")
    stage = pick(trial, active, fields=["stage"])
    saved = ask(trial, stage, "已采纳哪些内容？")
    assert "原句定位" in saved.answer and "插入目录" not in saved.answer
    trial.source.scenario = "change"
    conflict(pick, trial, stage, "ignore")
    assert refresh(trial).dismissed == []


def test_missing_acceptance_cannot_silently_revert_prior_evidence(trial):
    original = pick(trial, follow(trial))

    def drop_history(c):
        return c.model_copy(
            update={"facts": c.facts.model_copy(update={"accepted": "", "accepted_on": ""})}
        )

    trial.source.transform = drop_history
    stale = refresh(trial)
    assert stale.error == "stale" and stale.saved == original.saved
    assert stale.facts.accepted == original.facts.accepted
    trial.source.transform = None
    assert not refresh(trial).error


def test_reject_local_config_values_in_questions(http):
    login(http)
    c = http.post(PREFIX + "refresh", json={"mode": "current", "confirm": True}).json()["cards"][0]
    body = {"id": c["id"], "version": c["version"], "question": http.app.state.config.read().invite}
    response = http.post(PREFIX + "ask", json=body)
    error(response, 422)
    assert response.json()["error"]["code"] == "unsafe_text"
