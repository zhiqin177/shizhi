"""An opt-in, private Unix socket. No IP listener, browser registration, pickle or tool execution."""

import json
import os
import socket
import socketserver
import sqlite3
import struct
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from multiprocessing import AuthenticationError
from multiprocessing.connection import answer_challenge, deliver_challenge
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, ValidationError

from app.core.config import OWNER
from app.core.errors import AppError
from app.schemas.contracts import Model
from app.schemas.library import Identifier
from app.schemas.skill_receiving import Body, Delivery
from app.schemas.topic_review import Digest
from app.services import skill_receiving as receiving
from app.services.skill_enrollment import (
    CAP,
    ENDPOINT,
    Credential,
    key_for,
    private_directory,
    private_file,
    registry,
    save_private,
    unsafe,
)
from app.services.skill_tasks import Mailbox


class Waiting(Model):
    action: Literal["waiting"]


class Read(Model):
    action: Literal["read"]
    task_id: Identifier


class Ack(Model):
    action: Literal["ack"]
    task_id: Identifier
    binding: Digest


class Offer(Model):
    action: Literal["offer"]
    task_id: Identifier
    binding: Digest
    fragment: Body


command = TypeAdapter(Annotated[Waiting | Read | Ack | Offer, Field(discriminator="action")])


class Frames:
    """Bound both directions, including the standard-library mutual authentication messages."""

    def __init__(self, connection):
        self.socket = connection
        self.end = time.monotonic() + 15

    def _budget(self):
        left = self.end - time.monotonic()
        if left <= 0:
            raise TimeoutError
        self.socket.settimeout(left)

    def _read(self, n):
        data = bytearray()
        while len(data) < n:
            self._budget()
            part = self.socket.recv(n - len(data))
            if not part:
                raise EOFError
            data.extend(part)
        return bytes(data)

    def recv_bytes(self, maxlength=CAP):
        (size,) = struct.unpack("!I", self._read(4))
        if size < 1 or size > min(maxlength, CAP):
            raise ValueError
        return self._read(size)

    def send_bytes(self, raw):
        if not 0 < len(raw) <= CAP:
            raise ValueError
        self._budget()
        self.socket.sendall(struct.pack("!I", len(raw)) + raw)


def _perform(state, receiver, data):
    if isinstance(data, Waiting):
        return {"tasks": receiving.waiting(state, receiver)}
    if isinstance(data, Read):
        task = receiving.read_local(state, receiver, data.task_id)
        return {"delivery": task.model_dump() if task else None}
    if isinstance(data, Ack):
        accepted = receiving.acknowledge(state, receiver, data.task_id, data.binding)
        return {"acknowledged": True, "duplicate": not accepted}
    if isinstance(data, Offer):
        slot = receiving.offer(
            state, receiver, data.task_id, data.binding, **data.fragment.model_dump()
        )
        return {"fragment_id": slot, "approved": False}
    raise unsafe()


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        frames = Frames(self.request)
        state = self.server.state
        generation = frames.recv_bytes(32).decode("ascii")
        pair = self.server.grants.get(generation)
        if not pair:
            return
        grant, receiver = pair
        cfg = state.config.read()
        key = bytes.fromhex(key_for(state.config.paths, cfg, grant))
        deliver_challenge(frames, key)
        answer_challenge(frames, key)
        try:
            data = command.validate_json(frames.recv_bytes())
            if (
                not self.server.enabled
                or not any(r is receiver for r in state.skill_receivers)
                or state.demonstration
                or not getattr(state, "desktop_entry", None)
            ):
                raise unsafe()
            result = _perform(state, receiver, data)
        except AppError as error:
            result = {"error": {"code": error.code, "message": error.message}}
        except ValidationError:
            result = {"error": {"code": "invalid_input", "message": "请核对命令与分片。"}}
        frames.send_bytes(json.dumps(result, ensure_ascii=False).encode())


class _Socket(socketserver.UnixStreamServer):
    active = None

    def get_request(self):
        peer, address = super().get_request()
        self.active = peer
        return peer, address

    def close_request(self, request):
        self.active = None
        super().close_request(request)

    def stop(self):
        self.enabled = False
        peer = self.active
        if peer:
            try:
                peer.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.shutdown()

    def handle_error(self, request, client_address):
        # Never print client frames, authentication data, quotes or tracebacks.
        pass


def _open(stack, state):
    if (
        state.demonstration
        or not getattr(state, "desktop_entry", None)
        or state.desktop_entry.demo
        or state.skill_receivers
    ):
        return None
    paths = state.config.paths
    grants = registry(paths, state.config.read())
    if not grants:
        return None
    # macOS sockaddr_un is short. The private instance itself can be anywhere.
    parent = Path(tempfile.gettempdir()).resolve()
    if len(os.fsencode(parent)) > 67:
        parent = Path("/tmp").resolve()
    folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="szr-", dir=parent)))
    private_directory(folder)
    path = folder / "receiver.sock"
    server = stack.enter_context(_Socket(str(path), _Handler))
    path.chmod(0o600)
    server.state = state
    server.grants = {
        grant.generation: (
            grant,
            receiving.Receiver(
                Mailbox(OWNER, grant.role, grant.target, grant.project_id),
                grant.generation,
                grant.after_row,
            ),
        )
        for grant in grants
    }
    server.enabled = True
    endpoint = paths.data / ENDPOINT
    save_private(endpoint, os.fsencode(path), replace=True)
    stack.callback(endpoint.unlink, missing_ok=True)
    worker = threading.Thread(
        target=server.serve_forever, args=(0.1,), name="skill-local-receiver", daemon=True
    )
    worker.start()
    stack.callback(worker.join)
    stack.callback(server.stop)
    state.skill_receivers = tuple(receiver for _, receiver in server.grants.values())
    return server


@contextmanager
def receiver_host(state):
    """Only called by a formal desktop, after server and desktop ownership are established."""
    with ExitStack() as stack:
        try:
            server = _open(stack, state)
        except (OSError, AppError, ValueError, RuntimeError, sqlite3.Error):
            stack.close()
            print("本机收件端未启用，请核对安装授权。其余阅读功能可继续使用。", flush=True)
            server = None
        try:
            yield
        finally:
            if server:
                server.enabled = False
                state.skill_receivers = ()


def request(paths, credential, action):
    """Receivers need only their own private credential, never the owner's browser session."""
    auth = Credential.model_validate_json(private_file(credential))
    message = command.validate_python(action)
    endpoint = Path(os.fsdecode(private_file(paths.data / ENDPOINT)))
    private_directory(endpoint.parent)
    if (
        endpoint.name != "receiver.sock"
        or endpoint.is_symlink()
        or not endpoint.is_socket()
        or endpoint.stat().st_uid != os.getuid()
        or endpoint.stat().st_mode & 0o077
    ):
        raise unsafe()
    key = bytes.fromhex(auth.secret.get_secret_value())
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(4)
        connection.connect(str(endpoint))
        frames = Frames(connection)
        frames.send_bytes(auth.generation.encode())
        try:
            answer_challenge(frames, key)
            deliver_challenge(frames, key)
        except (AuthenticationError, EOFError, OSError):
            raise unsafe() from None
        frames.send_bytes(message.model_dump_json().encode())
        result = json.loads(frames.recv_bytes())
    if result.get("error"):
        raise AppError("receiver_refused", "收件请求未通过，请核对授权、任务和分片。", 409)
    if isinstance(message, Read) and result.get("delivery"):
        view = Delivery.model_validate(result["delivery"])
        if view.task_id != message.task_id or not view.binding or view.state != "queued":
            raise unsafe()
    return result
