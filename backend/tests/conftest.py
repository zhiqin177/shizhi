"""Offline fixtures. Every test owns a separate .env and SQLite database."""

import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.config import Paths
from app.main import create_app
from app.schemas.contracts import Account, Accounts
from app.tools.providers import Reply

ORIGIN = "http://127.0.0.1:8421"
PREFIX = "/api/v1/"
HEADERS = {"X-Shizhi-Action": "1"}


class FakeAccounts:
    def __init__(self):
        now = datetime.now(UTC)
        self.calls = 0
        self.current = Accounts(
            chatgpt=Account(
                provider="chatgpt",
                state="available",
                installed=True,
                authenticated=True,
                model="sample-model",
                plan="demo",
                checked_at=now,
                detail="模拟",
            ),
            deepseek=Account(
                provider="deepseek",
                state="metered",
                installed=True,
                authenticated=True,
                version="0.3.0",
                checked_at=now,
                detail="模拟",
            ),
        )

    def refresh(self):
        self.calls += 1
        return self.current


def answer(job, cfg, usage):
    usage.input_tokens, usage.output_tokens = 42, 15
    output = {"items": [{"text": m.text, "refs": [m.ref]} for m in job.materials]}
    return Reply(json.dumps(output, ensure_ascii=False), usage)


def open_client(app):
    return TestClient(app, base_url=ORIGIN, headers=HEADERS, client=("127.0.0.1", 42010))


def sign_in(client):
    secret = client.app.state.config.read().invite
    response = client.post(PREFIX + "session", json={"invite_code": secret})
    assert response.status_code == 200
    assert secret not in response.text
    return response


@pytest.fixture
def paths(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", str(tmp_path))
    return Paths.local()


@pytest.fixture
def context(paths):
    accounts = FakeAccounts()
    calls = []

    def generate(job, cfg, usage):
        calls.append(job.model_copy(deep=True))
        return answer(job, cfg, usage)

    app = create_app(paths, accounts=accounts, generate=generate)
    with open_client(app) as client:
        yield SimpleNamespace(
            client=client, state=app.state, calls=calls, accounts=accounts, paths=paths
        )


@pytest.fixture
def user(context):
    sign_in(context.client)
    return context


def preview(user, provider="chatgpt", categories=None, **extra):
    data = {
        "provider": provider,
        "categories": ["project"] if categories is None else categories,
        **extra,
    }
    response = user.client.post(PREFIX + "jobs", json=data)
    assert response.status_code == 201
    return response.json()


def confirm(user, job, **extra):
    consent = {"revision": job["revision"], "confirm": True, **extra}
    return user.client.post(PREFIX + "jobs/" + job["id"] + "/confirm", json=consent)


def wait_result(user, job):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        value = user.client.get(PREFIX + "jobs/" + job["id"]).json()
        if value["state"] not in ("running", "queued"):
            return value
        time.sleep(0.02)
    pytest.fail("local task did not settle")


def save(user, **fields):
    settings = user.client.get(PREFIX + "settings").json()
    return user.client.put(
        PREFIX + "settings/api",
        json={
            "revision": settings["revision"],
            "enabled": True,
            "base_url": "https://api.example.com/v1",
            "model": "unit-test",
            "api_key": "sample-value",
            **fields,
        },
    )


@pytest.fixture
def t(paths, tmp_path):
    from app.services.research import SHANGHAI

    start = int(datetime(2026, 12, 31, 8, 59, tzinfo=SHANGHAI).timestamp() * 1000)
    state = SimpleNamespace(now=start, folder=tmp_path / "Grok", paths=paths)
    state.folder.mkdir()
    app = create_app(
        paths,
        clock=lambda: state.now,
        accounts=FakeAccounts(),
        generate=lambda *_: pytest.fail("model invoked by reading"),
    )
    with open_client(app) as client:
        state.client = client
        state.state = app.state
        sign_in(client)
        yield state
