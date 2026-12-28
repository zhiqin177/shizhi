"""Keep the phone listener physically separate from the desktop listener."""

import socket
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import uvicorn
from app.reader import reader_app
from app.services.phone_keys import Vault
from app.services.phones import Endpoint


@contextmanager
def listener():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(32)
        yield sock


@contextmanager
def run_reader(state, sock, mode, origin, *, formal=False):
    endpoint = Endpoint(mode, origin, Vault(state.config.read().invite, origin))
    application = reader_app(state.db, endpoint, state.scheduler.clock, formal=formal)
    service = uvicorn.Server(
        uvicorn.Config(
            application,
            proxy_headers=False,
            access_log=False,
            log_level="warning",
            ws="none",
            server_header=False,
            limit_concurrency=24,
            timeout_keep_alive=5,
            timeout_graceful_shutdown=3,
        )
    )
    worker = threading.Thread(
        target=service.run, kwargs={"sockets": [sock]}, daemon=True, name="phone-reader"
    )
    worker.start()
    try:
        deadline = time.monotonic() + 8
        while not service.started:
            if not worker.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("手机阅读服务未能启动。")
            time.sleep(0.02)
        yield endpoint
    finally:
        service.should_exit = True
        worker.join(timeout=6)


@contextmanager
def preview(state, *, formal=False):
    if not state.demonstration:
        raise RuntimeError("本机预览只对虚构体验开放。")
    with (
        listener() as sock,
        run_reader(
            state,
            sock,
            "preview",
            f"http://localhost:{sock.getsockname()[1]}",
            formal=formal,
        ) as endpoint,
    ):
        yield endpoint


def trusted(origin, *, port=8422, formal=False):
    """Attach a loopback-only reader for an owner's separately managed HTTPS relay.

    This path never creates the relay or reads SSH configuration. The administrator has to
    opt in at launch. The public trial runner cannot select the personal database.
    """
    from urllib.parse import urlsplit

    from app.core.config import normalize_url

    if normalize_url(origin) != origin or urlsplit(origin).path or port in (8421, 8423):
        raise ValueError("请使用本人确认的独立 HTTPS 域名，不能带路径或参数。")

    @contextmanager
    def attach(state):
        if state.demonstration:
            raise RuntimeError("体验库使用独立入口。")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
            sock.listen(32)
            with run_reader(state, sock, "trusted", origin, formal=formal) as endpoint:
                yield endpoint

    return attach
