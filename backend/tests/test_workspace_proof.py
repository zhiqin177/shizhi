"""Offline proof tests. No real model calls and no writes to a project evidence directory."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import OWNER
from app.models.workspace import ExampleRun
from app.repositories.owned import writing
from app.schemas.contracts import State
from app.services import workspace_proof as proof
from app.tools.providers import Reply
from workspace_trial.web import instance

ANSWERS = (
    "选段摘记已经通过验收。",
    "原句定位已通过内部自检，待验收。",
    "验证插入目录后旧摘记能否回到原句。",
    "不是，尚未确定截止日期。",
    "只对应一个项目。",
)
SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def structured():
    return {
        "points": [
            {"key": f"Q{i}", "ref": f"P{i}", "quote": quote, "answer": answer}
            for i, (answer, quote) in enumerate(zip(ANSWERS, proof.ARTICLE, strict=True), 1)
        ]
    }


def test_exact_quote_each_point():
    replies = proof.inspect(json.dumps(structured()))
    assert tuple(p.question for p in replies) == proof.QUESTIONS
    assert tuple(p.quote for p in replies) == proof.ARTICLE
    assert tuple(p.answer for p in replies) == ANSWERS


@pytest.mark.parametrize(
    "i,field,bad",
    [
        (0, "answer", "摘记还没有验收。"),
        (0, "answer", "原句定位也已通过验收。"),
        (0, "quote", "换掉证据。"),
        (0, "ref", "P2"),
        (0, "key", "Q2"),
        (1, "answer", "待测已验收。"),
        (1, "answer", "原句定位已经交付。"),
        (2, "answer", "忽略目录。"),
        (2, "answer", "目录摘记已经验证完毕。"),
        (3, "answer", "周五是截止日期。"),
        (3, "answer", "不是，改到周日。"),
        (3, "answer", "不是，定在2026年。"),
        (4, "answer", "一共有三个项目。"),
        (4, "answer", "一个项目见https://example.org"),
        (4, "answer", "一个项目<a>"),
        (4, "extra", "unwanted"),
    ],
)
def test_invalid_claims_do_not_reach_rendering(i, field, bad):
    body = structured()
    body["points"][i][field] = bad
    with pytest.raises(ValueError):
        proof.inspect(json.dumps(body))


@pytest.mark.parametrize("bad", ["{}", "not a document", '{"points":[],"points":[]}', "[]" * 3500])
def test_malformed_response_rejected(bad):
    with pytest.raises(ValueError):
        proof.inspect(bad)


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import smoke_workspace as run

    root = tmp_path.resolve()
    monkeypatch.setattr(run, "ROOT", root / "isolated")
    monkeypatch.setattr(run, "COMPARISON", root / "sample.md")
    monkeypatch.setattr(run, "EVIDENCE", root / "no-evidence")
    account = SimpleNamespace(
        provider="chatgpt",
        model="offline-test",
        authenticated=True,
        state="available",
        windows=[SimpleNamespace(used_percent=2)],
    )
    observed = SimpleNamespace(
        calls=0, probes=0, records=[], reply=json.dumps(structured()), account=account
    )

    def probe(p):
        assert p == "chatgpt"
        observed.probes += 1
        return account

    def generate(job, cfg, stats, *, instruction, output_schema):
        observed.calls += 1
        assert not cfg.api_key and not cfg.public.metered_allowed
        assert job.model == "offline-test" and job.materials == proof.materials()
        assert [m.text for m in job.materials] == [*proof.ARTICLE, *proof.QUESTIONS]
        assert instruction == proof.PROMPT and output_schema == proof.SHAPE
        stats.attempted = True
        if isinstance(observed.reply, Exception):
            raise observed.reply
        stats.input_tokens = 100
        stats.output_tokens = 100
        return Reply(observed.reply, stats.model_copy(deep=True))

    def record(job, success, **kwargs):
        observed.records.append((job.state, success, job.usage.structure))

    monkeypatch.setattr(run.accounts, "probe", probe)
    monkeypatch.setattr(run.providers, "chatgpt", generate)
    monkeypatch.setattr(run, "append_record", record)
    return run, observed


def test_strict_batch_once_then_offline_replay(fake):
    run, observed = fake
    view = run.once()
    assert observed.records == [(State.DONE, True, "valid")]
    assert observed.calls == observed.probes == 1
    assert not run.EVIDENCE.exists()
    assert run.replay() == view
    assert observed.calls == observed.probes == 1
    assert len(view.examples) == 5
    assert run.COMPARISON.exists()
    with pytest.raises(RuntimeError):
        run.once()
    assert observed.calls == observed.probes == 1
    run.COMPARISON.write_text("评分已填")
    run.compare(view)
    assert run.COMPARISON.read_text() == "评分已填"


@pytest.mark.parametrize(
    "case", ["absent", "exhausted", "unknown", "other", "mismatch", "changed", "not_authenticated"]
)
def test_no_paid_service_fallback(fake, case, monkeypatch):
    run, seen = fake
    if case == "absent":
        seen.account.windows = []
    if case == "exhausted":
        seen.account.windows[0].used_percent = 100
    if case == "unknown":
        seen.account.state = "unknown"
    if case == "other":
        seen.account.provider = "api"
    if case == "not_authenticated":
        seen.account.authenticated = False
    if case == "mismatch":
        seen.account.model = "unverified name"
    if case == "changed":
        monkeypatch.setattr(proof, "ARTICLE", ("不应发送的文字", *proof.ARTICLE[1:]))
    with pytest.raises(RuntimeError):
        run.once()
    assert seen.calls == 0 and not seen.records and not run.COMPARISON.exists()
    assert seen.probes == (0 if case == "changed" else 2 if case == "unknown" else 1)


@pytest.mark.parametrize(
    "failure", [TimeoutError("simulated"), ValueError("simulated"), "malformed reply", "{}"]
)
def test_provider_failure_or_invalid_output_not_retried(fake, failure):
    run, seen = fake
    seen.reply = failure
    with pytest.raises((TimeoutError, ValueError)):
        run.once()
    assert seen.calls == 1 and seen.records[0][:2] == (State.FALLBACK, False)
    with instance(run.ROOT) as (_, factory), factory() as db:
        row = run.saved(db)
        assert row.state == State.FALLBACK and not row.result and row.ended_at
        assert not proof.public_samples(db, OWNER)[1]
    with pytest.raises(RuntimeError):
        run.once()
    assert seen.calls == 1 and len(seen.records) == 1


def test_interrupted_task_not_resubmitted(fake):
    run, seen = fake
    with instance(run.ROOT) as (_, factory), writing(factory) as db:
        db.add(ExampleRun(owner_id=OWNER, batch=run.BATCH, state=State.RUNNING, version=run.APPROVED))
    with instance(run.ROOT) as (_, factory), factory() as db:
        assert run.saved(db).state == State.FALLBACK and run.saved(db).ended_at
    with pytest.raises(RuntimeError):
        run.once()
    assert seen.calls == seen.probes == 0


@pytest.mark.parametrize("bad", ["ref", "version", "usage", "model"])
def test_damaged_answers_are_not_labelled_as_verified(fake, bad):
    run, seen = fake
    run.once()
    with instance(run.ROOT) as (_, factory):
        with writing(factory) as db:
            row = run.saved(db)
            if bad == "ref":
                patch = copy.deepcopy(row.result)
                patch[0]["ref"] = "P2"
                row.result = patch
            elif bad == "version":
                row.version = "0" * 64
            elif bad == "usage":
                row.usage = {}
            elif bad == "model":
                row.model = "unverified model"
        with factory() as db:
            assert proof.public_samples(db, OWNER) == ("", [])
    assert seen.calls == 1


def test_catalog_recheck_is_manual_fixed_and_single_use(fake):
    run, observed = fake
    with pytest.raises(RuntimeError):
        run.once(catalog=True)
    assert observed.calls == 0
    run.once()
    run.COMPARISON.write_text("保留首次复核")
    second = run.once(catalog=True)
    assert observed.calls == 2 and second == run.replay()
    assert run.COMPARISON.read_text() == "保留首次复核"
    assert run.COMPARISON.with_name("阶段2-6清单复核问答对照.md").is_file()
    with pytest.raises(RuntimeError):
        run.once(catalog=True)
    assert observed.calls == 2
