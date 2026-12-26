"""Stage 2-7 submission tests. Only the approved input fixture is read from the project.
Every batch marker and reply lives in pytest's temporary directory. No real client is launched.
"""

import io
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest


@pytest.fixture
def offline(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import smoke_ingest as run

    folder = tmp_path.resolve()
    source = "example_preview.json"
    (folder / source).write_bytes((run.FOLDER / source).read_bytes())
    monkeypatch.setattr(run, "FOLDER", folder)
    monkeypatch.setattr(run, "EVIDENCE", folder / "evidence")
    monkeypatch.setattr(run, "FLOW", folder / "stage.txt")
    run.EVIDENCE.mkdir()
    run.FLOW.write_text("阶段=阶段2-7\n状态=自检没过\n")
    account = SimpleNamespace(
        provider="chatgpt",
        model="offline-test",
        state="available",
        authenticated=True,
        windows=[SimpleNamespace(used_percent=12)],
    )
    _, materials = run.payload()
    claims = [("P2", "5 MW"), ("P1", "5 mW"), ("P3", "3 片"), ("P5", "周三上午"), ("P4", "48 小时")]
    refs = {m.ref: m.text for m in materials}
    body = {
        "points": [
            {"key": f"Q{i}", "ref": ref, "answer": answer, "quote": refs[ref]}
            for i, (ref, answer) in enumerate(claims, 1)
        ]
    }
    seen = SimpleNamespace(
        account=account, probes=0, calls=[], records=[], body=body, failure=None, mutate=False
    )

    def probe(provider):
        assert provider == "chatgpt"
        seen.probes += 1
        return account

    @contextmanager
    def driver(args, timeout, *, cwd):
        assert timeout > 0 and args[:2] == ["fake-cli", "exec"]
        assert args[args.index("--model") + 1] == "offline-test"
        assert args[args.index("--sandbox") + 1] == "read-only"
        assert {
            "--ignore-user-config",
            "--ephemeral",
            "--no-subagents",
            'web_search="disabled"',
            'forced_login_method="chatgpt"',
            "project_doc_max_bytes=0",
            "model_providers.shizhi_chatgpt.request_max_retries=0",
            "model_providers.shizhi_chatgpt.stream_max_retries=0",
        } <= set(args)
        disabled = {args[i + 1] for i, flag in enumerate(args) if flag == "--disable"}
        assert {"hooks", "apps", "memories", "plugins", "shell_tool", "unified_exec"} <= disabled
        schema = Path(args[args.index("--output-schema") + 1])
        assert schema.parent == Path(cwd)
        assert json.loads(schema.read_text()) == run.SHAPE

        def send(payload):
            assert run.checksum(payload) == run.TRANSPORT
            seen.calls.append(1)

        def events():
            yield {"type": "turn.started"}
            if isinstance(seen.failure, Exception):
                raise seen.failure
            yield {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": seen.failure or json.dumps(seen.body)},
            }
            yield {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 20}}

        stream = iter(events())

        def line():
            item = next(stream, None)
            return json.dumps(item).encode() if item else None

        if seen.mutate:
            (folder / source).write_text("{}")
        process = SimpleNamespace(stdin=io.BytesIO(), wait=lambda timeout: 0)
        yield SimpleNamespace(process=process, line=line, send=send)

    def record(job, ok, **kwargs):
        assert kwargs["stage"] == "阶段2-7" and kwargs["evidence"] == run.EVIDENCE
        seen.records.append((job.state, ok, job.usage.structure, job.usage.retries))

    monkeypatch.setattr(run.accounts, "probe", probe)
    monkeypatch.setattr(run.providers, "probe", probe)
    monkeypatch.setattr(
        run.providers, "executable", lambda name: "fake-cli" if name == "codex" else None
    )
    monkeypatch.setattr(run.providers, "client", driver)
    monkeypatch.setattr(run, "append_record", record)
    yield run, seen
    assert not list(run.EVIDENCE.iterdir())


def test_exact_transport_single_use_and_offline_readback(offline):
    run, seen = offline
    result = run.once()
    assert result["points"] == seen.body["points"]
    assert result["usage"]["input_tokens"] == 10 and result["usage"]["output_tokens"] == 20
    assert "request_id" not in result["usage"]
    assert seen.records == [(run.State.DONE, True, "valid", 0)]
    assert run.replay() == result
    with pytest.raises(run.Stop):
        run.once()
    assert seen.calls == [1] and seen.probes == 2


def test_two_starts_cannot_both_send(offline):
    run, seen = offline
    ready = Barrier(2, timeout=5)

    def start():
        ready.wait()
        try:
            run.once()
        except (SystemExit, run.Stop):
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(start) for _ in range(2)]
        assert sum(f.result(timeout=10) for f in results) == 1
    assert seen.calls == [1] and seen.probes == 2
    assert seen.records == [(run.State.DONE, True, "valid", 0)]


def test_existing_reservation_after_interruption_prevents_dispatch(offline):
    run, seen = offline
    marker = run.FOLDER / "data" / "smoke" / (run.BATCH + ".json")
    marker.parent.mkdir(parents=True)
    marker.write_text("{")
    with pytest.raises(SystemExit):
        run.once()
    assert marker.read_text() == "{"
    assert not seen.calls and not seen.records and not seen.probes


@pytest.mark.parametrize("flag", ["enabled", "has_key", "metered_allowed", "base_url", "chatgpt_model"])
def test_no_custom_billing_or_provider_configuration(offline, flag):
    run, seen = offline
    public = SimpleNamespace(
        enabled=False, has_key=False, metered_allowed=False, base_url="", chatgpt_model=""
    )
    setattr(public, flag, "test" if flag in ("base_url", "chatgpt_model") else True)
    with pytest.raises(run.Stop):
        run.subscription(SimpleNamespace(public=public, api_key=""))
    assert not seen.calls and not seen.records and not seen.probes


@pytest.mark.parametrize(
    "state", ["unknown", "signed_out", "no_quota", "no_windows", "api", "bad_model"]
)
def test_unverified_subscription_cannot_send(offline, state):
    run, seen = offline
    if state == "unknown":
        seen.account.state = "unknown"
    if state == "signed_out":
        seen.account.authenticated = False
    if state == "no_quota":
        seen.account.windows.append(SimpleNamespace(used_percent=100))
    if state == "no_windows":
        seen.account.windows = []
    if state == "api":
        seen.account.provider = "api"
    if state == "bad_model":
        seen.account.model = "not a valid model"
    with pytest.raises(run.Stop):
        run.once()
    with pytest.raises(SystemExit):
        run.once()
    assert not seen.calls and not seen.records and seen.probes == 1


@pytest.mark.parametrize(
    "case", ["stage", "schema", "materials", "instruction", "before_send", "previous_batch"]
)
def test_authorization_boundary(offline, case, monkeypatch):
    run, seen = offline
    if case == "stage":
        run.FLOW.write_text("阶段=阶段2-6\n")
    if case == "schema":
        monkeypatch.setattr(run, "SHAPE", {"type": "string"})
    if case in {"materials", "instruction"}:
        file = run.FOLDER / "example_preview.json"
        copy = json.loads(file.read_text())
        copy["inputs"][case] += "extra" if case == "instruction" else [{"text": "extra"}]
        file.write_text(json.dumps(copy))
    if case == "before_send":
        seen.mutate = True
    if case == "previous_batch":
        (run.FOLDER / "real_check.json").write_text("{}")
    with pytest.raises((run.Stop, KeyError)):
        run.once()
    assert not seen.calls and not seen.records
    assert seen.probes == (2 if case == "before_send" else 0)


@pytest.mark.parametrize(
    "n,field,wrong",
    [
        (0, "answer", "5 mW"),
        (1, "answer", "5 MW"),
        (2, "answer", "12 片"),
        (3, "answer", "周三下午"),
        (4, "answer", "48 天"),
        (0, "ref", "P1"),
        (2, "key", "Q1"),
        (3, "quote", "二号窑安排在周三上午。"),
        (0, "answer", "5 MW\n"),
        (0, "extra", "none"),
    ],
)
def test_wrong_answer_or_attribution_is_not_a_pass(offline, n, field, wrong):
    run, seen = offline
    seen.body["points"][n][field] = wrong
    with pytest.raises((run.Stop, ValueError)):
        run.once()
    with pytest.raises(SystemExit):
        run.once()
    assert seen.calls == [1] and seen.records == [(run.State.FALLBACK, False, "invalid", 0)]
    assert not (run.FOLDER / "real_check.json").exists()


@pytest.mark.parametrize("failure", [TimeoutError("test"), "invalid", '{"points":[],"points":[]}'])
def test_interrupted_or_bad_response_stays_consumed(offline, failure):
    run, seen = offline
    seen.failure = failure
    with pytest.raises((ValueError, TimeoutError)):
        run.once()
    with pytest.raises(SystemExit):
        run.once()
    assert seen.calls == [1] and seen.records[0][:2] == (run.State.FALLBACK, False)
    assert not (run.FOLDER / "real_check.json").exists()
