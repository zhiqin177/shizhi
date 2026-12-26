import hmac
import secrets
import time

from sqlalchemy import delete, func, select

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.tables import Audit, BrowserSession
from app.repositories.audit import log

COOKIE = "shizhi_session"
LIFETIME = 12 * 60 * 60


def digest(token: str, invite: str) -> str:
    return hmac.digest(invite.encode(), token.encode(), "sha256").hex()


def login(factory, supplied: str, invite: str) -> str:
    now = int(time.time())
    error = None
    token = secrets.token_urlsafe(32)
    with factory.begin() as db:
        attempts = db.scalar(
            select(func.count())
            .select_from(Audit)
            .where(
                Audit.owner_id == OWNER,
                Audit.action == "login",
                Audit.result == "denied",
                Audit.at > now - 60,
            )
        )
        if attempts >= 8:
            error = AppError("rate_limited", "尝试过多，请稍等一分钟再试。", 429)
        elif not hmac.compare_digest(supplied.encode(), invite.encode()):
            log(db, OWNER, "login", "denied")
            error = AppError("bad_invite", "邀请码不正确，请重新从本机启动入口复制。", 401)
        else:
            db.execute(
                delete(BrowserSession).where(
                    BrowserSession.owner_id == OWNER, BrowserSession.expires_at <= now
                )
            )
            db.add(
                BrowserSession(digest=digest(token, invite), owner_id=OWNER, expires_at=now + LIFETIME)
            )
            log(db, OWNER, "login", "ok")
    if error:
        raise error
    return token


def owner_for(factory, token: str | None, invite: str) -> str:
    with factory() as db:
        return active_owner(db, token, invite)


def active_owner(db, token: str | None, invite: str) -> str:
    """Use the caller's transaction to recheck an already queued operation."""
    if token and len(token) < 128:
        owner = db.scalar(
            select(BrowserSession.owner_id).where(
                BrowserSession.digest == digest(token, invite),
                BrowserSession.owner_id == OWNER,
                BrowserSession.expires_at > int(time.time()),
            )
        )
        if owner:
            return owner
    raise AppError("login_required", "请先使用本机邀请码登录。", 401)


def logout(factory, owner: str, token: str, invite: str):
    with factory.begin() as db:
        db.execute(
            delete(BrowserSession).where(
                BrowserSession.owner_id == owner, BrowserSession.digest == digest(token, invite)
            )
        )
        log(db, owner, "logout", "ok")
