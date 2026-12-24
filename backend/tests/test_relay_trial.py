"""Validate the optional trial without making a network connection or opening SSH."""

import importlib
import socket
import time

import pytest

from app.core.config import BACKEND
from app.core.errors import AppError


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND.parent / "scripts"))
    return tuple(
        importlib.import_module(name)
        for name in ("relay", "relay_trust", "smoke_briefs", "demo_briefs")
    )


@pytest.mark.parametrize(
    "host,entry,expected",
    [
        ("localhost.run", '{"address":"demo123.lhr.life"}', "https://demo123.lhr.life"),
        ("localhost.run", "https://demo123.lhr.life/", "https://demo123.lhr.life"),
        ("localhost.run", "https://demo123.lhr.life.example.org", None),
        ("localhost.run", "https://example.org", None),
        ("localhost.run", "https://admin.localhost.run", None),
        (
            "free.pinggy.io",
            "https://trial-1.run.pinggy-free.link",
            "https://trial-1.run.pinggy-free.link",
        ),
        ("free.pinggy.io", "https://trial-1.free.pinggy.net", "https://trial-1.free.pinggy.net"),
        ("free.pinggy.io", "https://example.run.pinggy-free.link.example.org", None),
        ("free.pinggy.io", "https://example.lhr.life", None),
    ],
)
def test_only_approved_domains(modules, host, entry, expected):
    assert modules[0].public_origin(host, entry) == expected


def test_native_ssh_ignores_personal_config_and_agent(modules):
    relay, trust, _, _ = modules
    for host in relay.PROVIDERS:
        command = relay.transport_command(host, 38671)
        assert command[:3] == ["/usr/bin/ssh", "-F", "/dev/null"]
        assert command.count("-R") == 1
        assert command[command.index("-R") + 1].endswith(":127.0.0.1:38671")
        for arg in [
            "IdentityAgent=none",
            "IdentityFile=none",
            "PubkeyAuthentication=no",
            "ForwardAgent=no",
            "StrictHostKeyChecking=yes",
            "BatchMode=yes",
        ]:
            assert arg in command
        for disallowed in (0, 80, 443, 8421, 99999):
            with pytest.raises(ValueError):
                relay.transport_command(host, disallowed)
    with pytest.raises(ValueError):
        relay.transport_command("a.example", 38671)
    for host, kind in trust.PUBLISHED:
        for raw in ("invalid!", "YWJjZA==", ""):
            assert trust.known_host("HOSTNAME", host, kind, raw) == ""
        assert trust.known_host("ORDER", host, kind, "") == ""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        for until in (time.time() - 1, time.time() + 3605):
            with pytest.raises(ValueError):
                with relay.transport(relay.PROVIDERS[0], sock, until):
                    pytest.fail("The guard must run before any attempt to contact the network.")


def test_timeout_terminates_only_the_trial_process(modules):
    class Process:
        stopped = False

        def poll(self):
            return 1 if self.stopped else None

        def terminate(self):
            assert not self.stopped
            self.stopped = True

        def wait(self, timeout):
            assert self.stopped and timeout <= 3

    process = Process()
    modules[0].stop(process)
    modules[0].stop(process)
    assert process.stopped


def test_only_the_published_noon_example_is_eligible(modules, tmp_path, monkeypatch):
    _, _, smoke, demo = modules
    from app.schemas.briefs import Reading
    from app.services import agent

    monkeypatch.setattr(agent, "probe", lambda *_: pytest.fail("provider probe"))
    noon = demo.recent_noon()
    config = demo.prepare(tmp_path.resolve(), noon)
    with smoke.service(config.paths) as client:
        smoke.invoke(client, "POST", "session", invite_code=config.read().invite)
        preview = smoke.snapshot(client, noon)
        assert [m.ref for m in preview] == ["R1", "R2", "R3", "P1", "P2"]
        assert "25 日" in preview[3].text and "未定" in preview[4].text
        data = Reading.model_validate(smoke.invoke(client, "GET", "briefs?cutoff=" + str(noon)))
        for key, val in [
            ("state", "withdrawn"),
            ("late", True),
            ("missing", True),
            ("excerpt", "新的内容"),
        ]:
            updated = data.model_copy(deep=True)
            setattr(updated.items[0], key, val)
            with pytest.raises((AppError, ValueError)):
                smoke.materials(updated)
        data.actions[0].due = "2026-12-27"
        with pytest.raises((AppError, ValueError)):
            smoke.materials(data)
        assert smoke.invoke(client, "GET", "jobs")["jobs"] == []
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", str(tmp_path))
    with pytest.raises(SystemExit, match="禁止使用"):
        smoke.once()


@pytest.mark.parametrize(
    "bad",
    [
        "http://reader.example.org",
        "https://reader.example.org/unused",
        "https://reader.example.org?a=3",
        "https://127.0.0.1:8421",
        "https://user@reader.example.org",
        "file:///etc",
    ],
)
def test_personal_receiver_requires_one_explicit_https_origin(modules, bad):
    from app.core.errors import AppError

    host = importlib.import_module("reader_host")
    with pytest.raises((AppError, ValueError)):
        host.trusted(bad)


def test_personal_and_demo_modes_are_independent(paths, modules, monkeypatch):
    from conftest import open_client, sign_in

    from app.main import create_app

    host = importlib.import_module("reader_host")
    with pytest.raises(ValueError):
        host.trusted("https://reader.example.org", port=8421)
    with open_client(
        create_app(paths, reader=host.trusted("https://reader.example.org", port=0))
    ) as client:
        sign_in(client)
        assert client.get("/api/v1/phones").json()["mode"] == "trusted"
        assert client.get("/api/v1/reading").status_code == 404
        with pytest.raises(RuntimeError):
            with host.preview(client.app.state):
                pass
    with open_client(create_app(paths)) as client:
        sign_in(client)
        assert client.get("/api/v1/phones").json()["mode"] == "disabled"
