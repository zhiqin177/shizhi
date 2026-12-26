"""Exercise the 2-8 batch in isolation. No subprocess, account, live model or evidence log."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest


@pytest.fixture
def examination(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import smoke_provenance as run

    root = tmp_path.resolve()
    preview = root / "example_preview.json"
    preview.write_bytes((run.FOLDER / preview.name).read_bytes())
    monkeypatch.setattr(run, "FOLDER", root)
    monkeypatch.setattr(run, "EVIDENCE", root / "empty")
    monkeypatch.setattr(run, "FLOW", root / "stage.txt")
    run.EVIDENCE.mkdir()
    run.FLOW.write_text("阶段=阶段2-8\n状态=自检没过\n", encoding="utf-8")
    account = SimpleNamespace(
        provider="chatgpt",
        model="offline-test",
        state="available",
        authenticated=True,
        windows=[SimpleNamespace(used_percent=12)],
    )
    stats = SimpleNamespace(
        sent=0,
        probes=0,
        simulated=[],
        quota=account,
        preview=preview,
        alter=False,
        fail=False,
    )

    def probe(name):
        assert name == "chatgpt"
        stats.probes += 1
        return account

    def attempt(batch, cfg, usage, *, instruction, output_schema):
        assert batch.model == account.model and not cfg.public.metered_allowed
        assert output_schema == run.SHAPE
        system, user = run.providers.messages(batch, instruction)
        wire = system["content"] + "\n材料数组\n" + user["content"]
        assert run.checksum(wire) == run.TRANSPORT
        assert not any(w in wire for w in (".md", "locator", "observed_at", "edition_id", "views"))
        if stats.alter:
            preview.write_text("{}")
        run.accounts.check_dispatch()
        stats.sent += 1
        usage.attempted = True
        if stats.fail:
            raise TimeoutError("offline")
        usage.input_tokens, usage.output_tokens = 12, 34
        return SimpleNamespace(usage=usage, text=json.dumps(stats.rows, ensure_ascii=False))

    def record(job, verified, **kwargs):
        assert kwargs["stage"] == "阶段2-8" and kwargs["evidence"] == run.EVIDENCE
        stats.simulated.append((verified, job.usage.structure, job.usage.retries))

    monkeypatch.setattr(run.accounts, "probe", probe)
    monkeypatch.setattr(run.providers, "chatgpt", attempt)
    monkeypatch.setattr(run, "append_record", record)
    instruction, materials = run.payload()
    assert instruction and not stats.sent and not stats.probes
    refs = {row.ref: row.text for row in materials}
    correct = (("P2", "5 MW"), ("P1", "5 mW"), ("P4", "4 台"), ("P5", "48 小时"), ("P3", "周四下午"))
    stats.rows = {
        "points": [
            {"key": f"Q{n}", "answer": answer, "ref": ref, "quote": refs[ref]}
            for n, (ref, answer) in enumerate(correct, 1)
        ]
    }
    yield run, stats
    assert not list(run.EVIDENCE.iterdir())


def test_simultaneous_attempts_and_readback_are_single_use(examination):
    run, s = examination
    gate = Barrier(2, timeout=5)

    def submit():
        gate.wait()
        try:
            return run.once(run.SAMPLE)
        except (SystemExit, run.Stop):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(submit) for _ in range(2)]
        results = [f.result(timeout=10) for f in calls]
    assert results.count(None) == 1
    assert run.replay()["points"] == s.rows["points"]
    assert s.sent == s.probes == 1 and s.simulated == [(True, "valid", 0)]
    with pytest.raises(run.Stop):
        run.once(run.SAMPLE)


@pytest.mark.parametrize(
    "why", ["no_approval", "quota", "uncertain", "changed", "late", "stage", "reserved"]
)
def test_fail_closed_before_submission(examination, why):
    run, s = examination
    if why == "quota":
        s.quota.windows[0].used_percent = 100
    if why == "uncertain":
        s.quota.windows = []
    if why == "changed":
        data = json.loads(s.preview.read_text())
        data["inputs"]["materials"][0]["text"] = "替换原句"
        s.preview.write_text(json.dumps(data))
    if why == "late":
        s.alter = True
    if why == "stage":
        run.FLOW.write_text("阶段=阶段2-7\n")
    if why == "reserved":
        marker = run.FOLDER / "data" / "smoke" / (run.BATCH + ".json")
        marker.parent.mkdir(parents=True)
        marker.write_text("{")
    with pytest.raises((run.Stop, KeyError, SystemExit)):
        run.once("wrong" if why == "no_approval" else run.SAMPLE)
    assert not s.sent and not s.simulated
    assert s.probes == int(why in {"quota", "uncertain", "late"})


@pytest.mark.parametrize("case", ["unit", "source", "quote", "timeout", "time", "order", "extra"])
def test_bad_results_never_create_a_pass_and_do_not_retry(examination, case):
    run, s = examination
    points = s.rows["points"]
    if case == "unit":
        points[0]["answer"] = "5 mW"
    if case == "source":
        points[1]["ref"] = "P2"
    if case == "quote":
        points[2]["quote"] = "蓝桥组手工校订后的数量为 9 台。"
    if case == "time":
        points[4]["answer"] = "周四上午"
    if case == "order":
        points.reverse()
    if case == "extra":
        points[3]["extra"] = 1
    s.fail = case == "timeout"
    with pytest.raises((run.Stop, ValueError, TimeoutError)):
        run.once(run.SAMPLE)
    with pytest.raises(SystemExit):
        run.once(run.SAMPLE)
    assert s.probes == s.sent == 1
    assert len(s.simulated) == 1 and not s.simulated[0][0] and s.simulated[0][2] == 0
    assert not (run.FOLDER / "real_check.json").exists()
