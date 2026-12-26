"""Exercise only an isolated, simulated approval and transport. No real account or log."""

import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import smoke_provenance_review as run

    root = tmp_path.resolve()
    for name in ("correction_input.json", "correction_observations.json", "补验材料与五问预览.md"):
        (root / name).write_bytes((run.FOLDER / name).read_bytes())
    (root / "data").mkdir()
    monkeypatch.setattr(run, "FOLDER", root)
    monkeypatch.setattr(run, "EVIDENCE", root / "temporary")
    monkeypatch.setattr(run, "FLOW", root / "state.txt")
    run.FLOW.write_text("阶段=阶段2-8\n状态=自检没过\n")
    run.EVIDENCE.mkdir()
    old = run.EVIDENCE / "冒烟记录.md"
    old.write_bytes(b"fictional predecessor")
    monkeypatch.setattr(run, "FIRST_LOG", sha256(old.read_bytes()).hexdigest())
    gate = run.EVIDENCE / "verify-输出.txt"
    gate.write_text(
        "\n".join(
            f"是否表第 {n} 项  虚构项：   " + ("待验（记录早于最近代码改动）" if n == 3 else "通过")
            for n in (2, 3, 4, 5, 6, 10)
        )
    )
    s = SimpleNamespace(
        sent=0,
        checks=0,
        records=[],
        mismatch=False,
        timeout=False,
        old=old,
        gate=gate,
        account=SimpleNamespace(
            provider="chatgpt",
            model="local-test",
            state="available",
            windows=[SimpleNamespace(used_percent=10)],
            authenticated=True,
        ),
    )

    def probe(provider):
        assert provider == "chatgpt"
        s.checks += 1
        return s.account

    def simulate(batch, cfg, usage, *, instruction, output_schema):
        assert not cfg.public.metered_allowed and output_schema == run.first.SHAPE
        assert batch.model == s.account.model and len(batch.materials) == 10
        system, user = run.first.providers.messages(batch, instruction)
        assert run.checksum(system["content"] + "\n材料数组\n" + user["content"]) == run.TRANSPORT
        if s.mismatch:
            (root / "correction_input.json").write_text("{}")
        run.first.accounts.check_dispatch()
        s.sent += 1
        usage.attempted = True
        if s.timeout:
            raise TimeoutError()
        return SimpleNamespace(usage=usage, text=json.dumps(s.rows, ensure_ascii=False))

    def record(job, verified, **options):
        assert options["stage"] == run.STAGE and options["evidence"] == run.EVIDENCE
        s.records.append((verified, job.usage.structure, job.usage.retries))

    monkeypatch.setattr(run.first.accounts, "probe", probe)
    monkeypatch.setattr(run.first.providers, "chatgpt", simulate)
    monkeypatch.setattr(run.first, "append_record", record)
    _, materials = run.payload()
    text = {m.ref: m.text for m in materials[:5]}
    expected = (
        ("P2", "已开放公测"),
        ("P1", "尚未开放公测"),
        ("P4", "5 MW"),
        ("P3", "5 mW"),
        ("P5", "周四下午"),
    )
    s.rows = {
        "points": [
            {"key": f"Q{i}", "ref": ref, "answer": value, "quote": text[ref]}
            for i, (ref, value) in enumerate(expected, 1)
        ]
    }
    assert not s.checks and not s.sent
    yield run, s


def test_concurrent_review_is_single_use_and_readback_never_resends(isolated):
    run, s = isolated
    simultaneous = Barrier(2, timeout=5)

    def send():
        simultaneous.wait()
        try:
            return run.once(run.DOCUMENT)
        except (SystemExit, run.Stop):
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        jobs = [workers.submit(send) for _ in range(2)]
        results = [job.result(timeout=10) for job in jobs]
    assert results.count(None) == 1
    assert run.replay()["points"] == s.rows["points"]
    with pytest.raises(run.Stop):
        run.once(run.DOCUMENT)
    assert s.checks == s.sent == 1 and s.records == [(True, "valid", 0)]
    assert s.old.read_bytes() == b"fictional predecessor"


@pytest.mark.parametrize(
    "reason",
    [
        "no_approval",
        "prior_approval",
        "draft",
        "input",
        "observations",
        "gate",
        "first_record",
        "stage",
        "late",
        "quota_unknown",
        "quota_empty",
        "reserved",
    ],
)
def test_rejects_outside_the_one_approved_case(isolated, reason):
    run, s = isolated
    approval = run.DOCUMENT
    if reason == "no_approval":
        approval = None
    elif reason == "prior_approval":
        approval = run.first.SAMPLE
    elif reason == "draft":
        (run.FOLDER / "补验材料与五问预览.md").write_text("另一份预览")
    elif reason == "input":
        path = run.FOLDER / "correction_input.json"
        path.write_text(path.read_text().replace("尚未开放公测", "已开放公测"))
    elif reason == "observations":
        path = run.FOLDER / "correction_observations.json"
        path.write_text(path.read_text().replace('"missing"', '"original"'))
    elif reason == "gate":
        s.gate.write_text(s.gate.read_text().replace("通过", "不通过", 1))
    elif reason == "first_record":
        s.old.write_text("other batch")
    elif reason == "stage":
        run.FLOW.write_text("阶段=阶段2-9\n状态=自检没过\n")
    elif reason == "late":
        s.mismatch = True
    elif reason == "quota_unknown":
        s.account.windows = []
    elif reason == "quota_empty":
        s.account.windows[0].used_percent = 100
    elif reason == "reserved":
        path = run.FOLDER / "data" / "smoke" / (run.BATCH + ".json")
        path.parent.mkdir()
        path.write_bytes(b"{")
    with pytest.raises((run.Stop, SystemExit, KeyError)):
        run.once(approval)
    assert s.checks == int(reason in {"late", "quota_unknown", "quota_empty"})
    assert not s.sent and not s.records and not (run.FOLDER / run.OUTPUT).exists()


@pytest.mark.parametrize("mistake", ["negation", "copy", "answer", "unit", "quote", "extra", "timeout"])
def test_rejects_unfaithful_or_failed_reply_without_a_second_attempt(isolated, mistake):
    run, s = isolated
    values = s.rows["points"]
    if mistake == "negation":
        values[1]["answer"] = "已开放公测"
    if mistake == "copy":
        values[3]["ref"] = "P4"
    if mistake == "answer":
        values[4]["answer"] = "周四上午"
    if mistake == "unit":
        values[2]["answer"] = "5 mW"
    if mistake == "quote":
        values[1]["quote"] = values[1]["quote"].replace("尚未", "")
    if mistake == "extra":
        values[1]["source"] = "unreviewed"
    s.timeout = mistake == "timeout"
    with pytest.raises((run.Stop, ValueError, TimeoutError)):
        run.once(run.DOCUMENT)
    with pytest.raises(SystemExit):
        run.once(run.DOCUMENT)
    assert s.sent == s.checks == 1 and len(s.records) == 1
    assert not s.records[0][0] and s.records[0][2] == 0
    assert not (run.FOLDER / run.OUTPUT).exists()
