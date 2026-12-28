"""Explicit, offline local enrollment. No default recipient or HTTP registration."""

import fcntl
import hmac
import json
import os
import sqlite3
import stat
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import Field, SecretStr, StrictInt

from app.core.config import BACKEND, OWNER, Paths
from app.core.errors import AppError
from app.models.library import uid
from app.schemas.contracts import Model
from app.schemas.library import Identifier
from app.schemas.skill_receiving import Recipient
from app.schemas.topic_review import Digest
from app.services import skill_tasks as tasks
from app.tools.documents import protect_credentials

REGISTRY = "skill-receivers.v1.json"
ENDPOINT = "skill-receiver.live"
CAP = 524288


@dataclass(frozen=True, repr=False)
class _Credentials:
    invite: str
    api_key: str
    qwen_key: str


class Grant(Recipient):
    generation: Identifier
    after_row: StrictInt = Field(ge=0)


class Registry(Model):
    schema_version: Literal["skill.receivers.v1"] = "skill.receivers.v1"
    revision: Identifier
    grants: list[Grant] = Field(max_length=32)
    tag: Digest


class Credential(Model):
    generation: Identifier
    secret: SecretStr = Field(min_length=64, max_length=64)


def unsafe():
    return AppError("receiver_unsafe", "请核对本机实例、私有目录权限和收件授权。", 403)


def private_directory(folder: Path):
    if not folder.is_absolute() or folder.resolve(strict=True) != folder:
        raise unsafe()
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise unsafe()


def private_file(file: Path, *, directory=True):
    if directory:
        private_directory(file.parent)
    if file.resolve(strict=True) != file:
        raise unsafe()
    options = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW)
    with os.fdopen(os.open(file, options), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_size > CAP
        ):
            raise unsafe()
        raw = stream.read(CAP + 1)
        if len(raw) > CAP:
            raise unsafe()
        return raw


def save_private(file: Path, raw: bytes, *, replace=False):
    """Publish a complete private file. User destinations must be fresh and never in source."""
    folder = file.parent
    if not replace:
        if (
            not file.is_absolute()
            or file.resolve() != file
            or file.is_relative_to(BACKEND.parent)
            or any(os.path.lexists(p / ".git") for p in file.parents)
        ):
            raise unsafe()
        folder.mkdir(mode=0o700, exist_ok=True)
    private_directory(folder)
    if not file.name or file.is_symlink() or len(raw) > CAP:
        raise unsafe()
    fd, name = tempfile.mkstemp(dir=folder, prefix=".receiver-")
    try:
        with os.fdopen(fd, "wb") as writer:
            writer.write(raw)
            writer.flush()
            os.fsync(writer.fileno())
        if replace:
            os.replace(name, file)
        else:
            # Atomic no-clobber even if another command picked the same destination.
            os.link(name, file)
    finally:
        Path(name).unlink(missing_ok=True)


def _sign(paths, cfg, kind, value):
    payload = json.dumps(
        [kind, OWNER, str(paths.data), value], sort_keys=True, separators=(",", ":")
    ).encode()
    return hmac.digest(cfg.invite.encode(), payload, "sha256").hex()


def key_for(paths, cfg, grant):
    return _sign(paths, cfg, "skill.receiver.key.v1", grant.model_dump())


def registry(paths, cfg):
    file = paths.data / REGISTRY
    if not os.path.lexists(file):
        return []
    data = Registry.model_validate_json(private_file(file))
    # Bind to the latest durable owner decision. Restoring only an old JSON
    # registry after a revoke must never revive a prior recipient.
    file = paths.data / "shizhi.sqlite3"
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
        latest = db.execute(
            "SELECT job_id FROM audit WHERE owner_id=? AND action='skill_receiver' ORDER BY id DESC LIMIT 1",
            (OWNER,),
        ).fetchone()
    expected = _sign(
        paths, cfg, data.schema_version, [data.revision, [g.model_dump() for g in data.grants]]
    )
    if (
        not latest
        or latest[0] != data.revision
        or not hmac.compare_digest(expected, data.tag)
        or len({r.generation for r in data.grants}) != len(data.grants)
        or len({r.target.casefold() for r in data.grants}) != len(data.grants)
    ):
        raise unsafe()
    with protect_credentials(cfg):
        for grant in data.grants:
            tasks.check_text(grant.target)
    return data.grants


def _update(paths, cfg, grants, operation):
    revision = uid()
    tag = _sign(paths, cfg, "skill.receivers.v1", [revision, [g.model_dump() for g in grants]])
    doc = Registry(revision=revision, grants=grants, tag=tag)
    file = paths.data / "shizhi.sqlite3"
    # Only the event type and random revision enter the audit. An interrupted
    # write that leaves different revisions disables enrollment until reset.
    with closing(sqlite3.connect(file.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute(
            "INSERT INTO audit(owner_id,at,action,result,job_id) VALUES(?,?,?,?,?)",
            (OWNER, int(time.time()), "skill_receiver", operation, revision),
        )
        save_private(paths.data / REGISTRY, doc.model_dump_json().encode(), replace=True)


def administer(paths: Paths, operation, recipient, credential, *, password, confirm):
    """Only a stopped, initialized instance. Never migrate, create a DB or disturb a live writer."""
    if confirm is not True or operation not in ("install", "revoke", "disable"):
        raise unsafe()
    private_directory(paths.data)
    dbfile = paths.data / "shizhi.sqlite3"
    if (
        dbfile.is_symlink()
        or not dbfile.is_file()
        or dbfile.stat().st_uid != os.getuid()
        or dbfile.stat().st_nlink != 1
        or dbfile.stat().st_mode & 0o077
    ):
        raise unsafe()
    lock_file = paths.data / "service.lock"
    with os.fdopen(os.open(lock_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as lock:
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
            raise unsafe()
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise AppError("busy", "请先退出本机拾知，再更改收件授权。", 409) from None
        env = private_file(paths.env, directory=False)
        values = dotenv_values(stream=StringIO(env.decode()), interpolate=False)
        cfg = _Credentials(
            values.get("SHIZHI_INVITE_CODE") or "",
            values.get("MODEL_API_KEY") or "",
            values.get("SHIZHI_QWEN_API_KEY") or "",
        )
        if not password or not hmac.compare_digest(password.encode(), cfg.invite.encode()):
            raise unsafe()
        if operation == "disable":
            _update(paths, cfg, [], operation)
            return
        recipient = Recipient.model_validate(recipient)
        with protect_credentials(cfg):
            tasks.check_text(recipient.target)
        current = registry(paths, cfg)
        selected = [
            g
            for g in current
            if (g.role, g.target, g.project_id)
            == (recipient.role, recipient.target, recipient.project_id)
        ]
        if operation == "revoke":
            if len(selected) != 1:
                raise tasks.wrong_target()
            _update(paths, cfg, [g for g in current if g not in selected], operation)
            return
        if (
            not credential
            or len(current) >= 32
            or any(g.target.casefold() == recipient.target.casefold() for g in current)
        ):
            raise tasks.wrong_target()
        with closing(sqlite3.connect(dbfile.as_uri() + "?mode=ro", uri=True)) as db:
            if (
                recipient.project_id
                and not db.execute(
                    "SELECT 1 FROM projects WHERE owner_id=? AND id=? AND state='active'",
                    (OWNER, recipient.project_id),
                ).fetchone()
            ):
                raise tasks.wrong_target()
            after = db.execute("SELECT coalesce(max(rowid),0) FROM skill_tasks").fetchone()[0]
        grant = Grant(**recipient.model_dump(), generation=uid(), after_row=after)
        secret = dict(generation=grant.generation, secret=key_for(paths, cfg, grant))
        # On failure the new credential cannot authorize anything until its signed grant exists.
        save_private(credential, json.dumps(secret).encode())
        _update(paths, cfg, [*current, grant], operation)
