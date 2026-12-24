import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from conftest import PREFIX

from app.core.config import BACKEND
from app.tools import accounts, process

VERSION = "0.3.0-rc.4"


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(accounts, "executable", lambda name: "/mock/" + name)
    monkeypatch.setattr(accounts, "version", lambda path: VERSION)


def test_no_client_or_detection_during_open(user, monkeypatch):
    monkeypatch.setattr(accounts, "executable", lambda name: None)
    user.state.accounts = accounts.AccountMonitor()
    assert user.client.get(PREFIX + "settings").status_code == 200
    assert not user.state.accounts.current
    result = user.client.post(PREFIX + "providers/check", json={}).json()
    for row in result.values():
        assert not row["installed"] and row["state"] == "missing" and row["authenticated"] is None
    assert not user.calls


@pytest.mark.parametrize(
    ("identity", "limits", "model", "state"),
    [
        (None, None, None, "signed_out"),
        ("apiKey", None, None, "other_auth"),
        ("chatgpt", None, None, "unknown"),
        ("chatgpt", {"primary": {"windowDurationMins": 300, "usedPercent": 100}}, None, "exhausted"),
        (
            "chatgpt",
            {
                "primary": {"windowDurationMins": 300, "usedPercent": 1},
                "secondary": {"windowDurationMins": 10080, "usedPercent": 100},
            },
            None,
            "exhausted",
        ),
        ("chatgpt", {"spendControlReached": True}, None, "exhausted"),
        ("chatgpt", {"primary": {"windowDurationMins": 10080, "usedPercent": 60}}, None, "unknown"),
        (
            "chatgpt",
            {"primary": {"windowDurationMins": 10080, "usedPercent": 60}},
            "test-gpt",
            "available",
        ),
        ("chatgpt", {"primary": {"windowDurationMins": 10, "usedPercent": -2}}, "test-gpt", "unknown"),
    ],
)
def test_chatgpt_status_is_bound_to_official_report(
    installed, monkeypatch, identity, limits, model, state
):
    queries = []

    def rpc(index, method, params):
        queries.append(method)
        output = {
            "initialize": {},
            "account/read": {
                "account": None
                if not identity
                else {"type": identity, "planType": "plus", "email": "private"}
            },
            "account/rateLimits/read": {"rateLimitsByLimitId": {"codex": limits}},
            "model/list": {"data": [{"isDefault": True, "model": model}]},
        }
        return output[method]

    @contextmanager
    def pipe(args, timeout):
        assert args == ["/mock/codex", "app-server", "--stdio"] and timeout > 0
        yield SimpleNamespace(rpc=rpc, send=lambda data: queries.append(data["method"]))

    monkeypatch.setattr(accounts, "client", pipe)
    data = accounts.probe("chatgpt")
    assert data.state == state and data.installed
    assert "private" not in data.model_dump_json() and "email" not in data.model_dump_json()
    assert "account/read" in queries and all("turn" not in item for item in queries)
    if state == "available":
        assert data.plan == "plus" and data.model == model and data.windows[0].used_percent == 60


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ({"status": "signed_out"}, "signed_out"),
        ({"status": "unknown"}, "unknown"),
        ({"status": "verified"}, "unknown"),
        ({"status": "verified", "recharge": [{"currency": "CNY", "balance": "0"}]}, "exhausted"),
        ({"status": "verified", "bonus": [{"currency": "USD", "balance": "1.23"}]}, "metered"),
        ({"status": "verified", "recharge": [{"currency": "CNY", "balance": "3.51"}]}, "metered"),
        ({"status": "verified", "recharge": [{"currency": "CNY", "balance": "NaN"}]}, "unknown"),
        ({"status": "verified", "recharge": [{"currency": "other", "balance": "1"}]}, "unknown"),
    ],
)
def test_deepseek_status_distinguishes_prepaid_from_subscription(
    installed, monkeypatch, response, expected
):
    def harness(binary, version, timeout):
        assert binary == "/mock/dsh" and version == VERSION and timeout > 0
        return response

    monkeypatch.setattr(accounts, "harness_request", harness)
    state = accounts.probe("deepseek")
    assert state.state == expected
    if expected == "metered":
        assert state.plan == "prepaid" and state.authenticated and state.wallets


@pytest.mark.parametrize("name", ["chatgpt", "deepseek"])
@pytest.mark.parametrize("error", [TimeoutError, PermissionError, ValueError])
def test_clients_fail_closed(installed, monkeypatch, name, error):
    def fail(*args):
        raise error("private-marker")

    monkeypatch.setattr(accounts, "version", fail)
    account = accounts.probe(name)
    assert account.installed and account.state == "unknown" and "private-marker" not in account.detail


def test_status_cache_is_not_permission(installed, monkeypatch, user):
    count = []

    def version(path):
        count.append(path)
        return None

    monkeypatch.setattr(accounts, "version", version)
    monitor = accounts.AccountMonitor()
    user.state.accounts = monitor
    for _ in range(2):
        assert user.client.post(PREFIX + "providers/check", json={}).status_code == 200
    assert len(count) == 2 and not user.calls


def test_transport_strips_overrides_and_limits_duration(monkeypatch):
    for key in ("OPENAI_API_KEY", "HTTP_PROXY", "MODEL_BASE_URL", "DSH_API_KEY", "SHIZHI_DSH_ACTION"):
        monkeypatch.setenv(key, "private")
        assert key not in process.environment()
    with process.client([sys.executable, "-c", "import time; time.sleep(.3)"], 0.05) as pipe:
        with pytest.raises(TimeoutError):
            pipe.line()
    assert pipe.process.poll() is not None


def test_client_rpc_and_truncated_frame():
    code = 'import json,sys;json.loads(input());print(json.dumps({"method":"skip"}));print(json.dumps({"id":1,"result":{"ok":True}}));sys.stdout.write("incomplete")'
    with process.client([sys.executable, "-c", code], 4) as pipe:
        assert pipe.rpc(1, "ping", {}) == {"ok": True}
        with pytest.raises(ValueError, match="truncated"):
            pipe.line()


def test_harness_node_bridge_never_exposes_account_fields():
    assert shutil.which("node"), "Node.js is needed for the offline SDK bridge test"
    source = """
    import {apply} from "./app/tools/harness.mjs";
    apply({deepseekAccount:{
      getState:async()=>({status:"credential-stored",name:"unused-profile"}),
      getBalance:async()=>({status:"ready",value:[{currency:"CNY",balance:"1.00",other:"private"}]})
    },llm:{stream(){throw new Error("must not generate")}}});
    """
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"]},
        timeout=6,
        check=True,
    )
    assert result.stdout.startswith("SHIZHI:")
    assert json.loads(result.stdout[7:]) == {
        "status": "verified",
        "recharge": [{"currency": "CNY", "balance": "1.00"}],
        "bonus": [],
    }


def test_harness_node_generation_only_uses_selected_service_and_no_tools():
    source = """
    import {apply} from "./app/tools/harness.mjs";
    apply({llm:{async *stream(args) {
        if(args.tools.length || args.provider!=="deepseek-account" || args.maxTokens!==300 ||
          args.messages[0].content[0].text!=="input") throw new Error("incorrect contract");
        yield {type:"text-delta", text:"output"};
        yield {type:"usage",usage:{inputTokens:3,outputTokens:2,cacheReadTokens:4}};
        yield {type:"finish",reason:{kind:"stop"},requestId:"req"};
    }}});
    """
    args = {"model": "deepseek-flash", "prompt": "input", "max_tokens": 300, "timeout": 5}
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source],
        cwd=BACKEND,
        input=json.dumps(args) + "\n",
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"], "SHIZHI_DSH_ACTION": "generate"},
        timeout=6,
        check=True,
    )
    output = json.loads(result.stdout.removeprefix("SHIZHI:"))
    assert output["status"] == "complete" and output["text"] == "output"
    assert output["request_id"] == "req" and output["input"] == 7 and output["output"] == 2
