"""A per-browser profile and trial-only tables, in an exclusively locked, isolated instance."""

import os
import secrets
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import JSON, BigInteger, Index, String, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import BACKEND, Config, Paths
from app.core.errors import AppError
from app.models.library import now_ms, uid
from app.repositories import sessions
from app.repositories.database import database
from app.repositories.owned import writing

ROOT = BACKEND.parent / "data" / "reading-2-5"
COOKIE = "shizhi_reading_25"
MARK = "shizhi-independent-reading-v1"
AGE = 30 * 24 * 3600


class TrialBase(DeclarativeBase):
    pass


class Profile(TrialBase):
    __tablename__ = "trial_v1_readers"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    session: Mapped[str] = mapped_column(String(64), unique=True)
    expires: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(default=1)
    sources: Mapped[dict] = mapped_column(JSON, default=dict)


class Exchange(TrialBase):
    __tablename__ = "trial_v1_exchanges"
    __table_args__ = (Index("ix_trial_action", "owner_id", "request", unique=True),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(String(32))
    request: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))
    page: Mapped[str] = mapped_column(String(48))
    created_at: Mapped[int] = mapped_column(BigInteger, default=now_ms)
    data: Mapped[dict] = mapped_column(JSON)
    saved: Mapped[bool] = mapped_column(default=False)


class Run(TrialBase):
    __tablename__ = "trial_v1_runs"
    __table_args__ = (Index("ix_trial_run", "owner_id", "article", "version", "choice"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(String(32))
    article: Mapped[str] = mapped_column(String(32))
    version: Mapped[str] = mapped_column(String(64))
    choice: Mapped[int]
    revision: Mapped[str] = mapped_column(String(32), default=uid)
    config: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[int] = mapped_column(BigInteger, default=now_ms)
    confirmed_at: Mapped[int | None] = mapped_column(BigInteger)
    ended_at: Mapped[int | None] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(128), default="")
    usage: Mapped[dict] = mapped_column(JSON, default=dict)
    answer: Mapped[dict | None] = mapped_column(JSON)
    code: Mapped[str] = mapped_column(String(48), default="")
    # Only an explicitly verified, immutable public fixture may be demonstrated across profiles.
    showcase: Mapped[bool] = mapped_column(default=False)


def prepare(root: Path) -> Config:
    root = root.absolute()
    if "SHIZHI_INSTANCE_DIR" in os.environ:
        raise RuntimeError("试读不接受个人库位置。")
    data, marker, env = root / "data", root / "trial-id", root / ".env"
    folder = BACKEND.parent / "data"
    if root.resolve() in (folder.resolve(), BACKEND.parent.resolve(), BACKEND.resolve()):
        raise RuntimeError("不能使用个人目录。")
    for p in (
        folder,
        root,
        data,
        marker,
        env,
        data / "service.lock",
        data / "shizhi.sqlite3",
        data / "shizhi.sqlite3-wal",
        data / "shizhi.sqlite3-shm",
    ):
        if p.is_symlink() or (p.is_file() and p.stat().st_nlink != 1):
            raise RuntimeError("体验位置含不可用的链接。")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if marker.exists():
        if marker.read_text() != MARK:
            raise RuntimeError("未识别试读库。")
    else:
        if any(root.iterdir()):
            raise RuntimeError("拒绝复用其他数据目录。")
        with marker.open("x", encoding="utf-8") as file:
            file.write(MARK)
    config = Config(Paths(data, env))
    cfg = config.read()
    if cfg.public.has_key or cfg.public.enabled or cfg.public.metered_allowed:
        raise RuntimeError("试读仅允许使用既有 ChatGPT 订阅。")
    return config


@contextmanager
def open_instance(root):
    config = prepare(root)
    with database(config.paths.data) as db:
        TrialBase.metadata.create_all(db.kw["bind"])
        yield config, db


def profile(state, token: str | None, *, create=False):
    invite = state.config.read().invite
    if token and len(token) < 128:
        with state.db() as db:
            owner = db.scalar(
                select(Profile.id).where(
                    Profile.session == sessions.digest(token, invite), Profile.expires > now_ms()
                )
            )
            if owner:
                return owner, None
    if not create:
        raise AppError("no_trial", "试读已过期，请刷新页面。", 401)
    value = secrets.token_urlsafe(32)
    with writing(state.db) as db:
        row = Profile(session=sessions.digest(value, invite), expires=now_ms() + AGE * 1000)
        db.add(row)
        db.flush()
        return row.id, value
