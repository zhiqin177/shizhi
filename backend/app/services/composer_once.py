"""Durable one-shot receipts for explicitly submitted desktop requests. No content."""

from contextlib import contextmanager

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.tables import Audit
from app.repositories import audit, sessions
from app.repositories.owned import writing


def check_session(state, owner, cookie, cfg):
    if state.demonstration or sessions.owner_for(state.db, cookie, cfg.invite) != owner:
        raise AppError("login_required", "请重新登录。", 401)


@contextmanager
def receipt(state, owner, key, action):
    # BEGIN IMMEDIATE serializes the check and reservation, even after restart.
    # A process crash can leave the outcome unknown, never a replayable request.
    with writing(state.db) as db:
        if db.scalar(select(Audit.id).filter_by(owner_id=owner, job_id=key, action=action).limit(1)):
            raise conflict()
        audit.log(db, owner, action, "confirmed", key)
    status = "stopped"
    try:
        yield
        status = "done"
    finally:
        with writing(state.db) as db:
            audit.log(db, owner, action + "_finish", status, key)


@contextmanager
def reserve(lock):
    if not lock.acquire(blocking=False):
        raise AppError("busy", "上一项任务仍在进行，请稍后再试。", 409)
    try:
        yield
    finally:
        lock.release()
