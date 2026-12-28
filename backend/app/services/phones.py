"""Owner confirmation is separate from a phone's request to read. Never trust a device ID alone."""

import hmac
import io
import json
import secrets
from dataclasses import dataclass, replace
from typing import Literal

import segno
from sqlalchemy import select

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.briefs import PairGrant, Phone
from app.models.library import now_ms, uid
from app.models.phone_scope import PhoneScope
from app.repositories.audit import log
from app.repositories.owned import owned, snapshot, writing
from app.schemas.briefs import GrantInfo, PhoneInfo, Phones
from app.services import phone_projection, phone_scope
from app.services.briefs import reading
from app.services.phone_feed import feed
from app.services.phone_keys import Vault, command, denied, encrypted_response
from app.tools.documents import private_text

PAIR_MS = 300_000
DEVICE_MS = 30 * 86_400_000
MAX_TRIES = 5


@dataclass(frozen=True)
class Endpoint:
    mode: Literal["preview", "relay", "trusted"]
    origin: str
    vault: Vault


def info(phone, at):
    return PhoneInfo(
        id=phone.id,
        label=phone.label,
        created_at=phone.created_at,
        expires_at=phone.expires_at,
        revoked_at=phone.revoked_at,
        state="revoked"
        if phone.revoked_at is not None
        else "expired"
        if at >= phone.expires_at
        else "active",
    )


def grant_info(grant, endpoint):
    return GrantInfo(
        id=grant.id,
        label=grant.label,
        expires_at=grant.expires_at,
        requested=bool(grant.proof),
        url=None if grant.proof else f"{endpoint.origin}/#pair={grant.id}.{grant.public_key}",
    )


def active_grant(db, owner, at):
    return db.scalar(select(PairGrant).where(PairGrant.owner_id == owner, PairGrant.expires_at > at))


def devices(db, owner, endpoint):
    at = now_ms()
    records = db.scalars(select(Phone).where(Phone.owner_id == owner).order_by(Phone.created_at.desc()))
    grant = active_grant(db, owner, at) if endpoint else None
    return Phones(
        mode=endpoint.mode if endpoint else "disabled",
        url=endpoint.origin if endpoint else None,
        grant=grant_info(grant, endpoint) if grant else None,
        devices=[info(row, at) for row in records],
    )


def require_endpoint(endpoint):
    if not endpoint:
        raise AppError("reader_disabled", "请先从电脑启动独立的阅读入口。", 409)
    return endpoint


def issue_code(factory, owner, endpoint, data):
    require_endpoint(endpoint)
    if private_text(data.label):
        raise AppError("invalid_label", "请用简短的设备名称，勿含凭据。", 422)
    with writing(factory) as db:
        at = now_ms()
        old = db.scalar(select(PairGrant).where(PairGrant.owner_id == owner))
        if old:
            if old.expires_at > at:
                raise AppError("pair_active", "已有配对进行中，请先取消原配对。", 409)
            db.delete(old)
            db.flush()
        identifier = uid()
        sealed, public = endpoint.vault.offer(identifier)
        grant = PairGrant(
            id=identifier,
            owner_id=owner,
            created_at=at,
            expires_at=at + PAIR_MS,
            sealed=sealed,
            public_key=public,
            label=data.label,
        )
        db.add(grant)
        log(db, owner, "pair", "offered")
        return grant_info(grant, endpoint)


def qr(db, owner, endpoint, identifier):
    require_endpoint(endpoint)
    grant = active_grant(db, owner, now_ms())
    if not grant or grant.id != identifier or grant.proof:
        raise AppError("pair_closed", "配对已结束，请刷新电脑页面。", 409)
    encoded = segno.make_qr(grant_info(grant, endpoint).url, error="m")
    stream = io.BytesIO()
    encoded.save(stream, kind="png", scale=7, border=4, dark="#122c27", light="white")
    return stream.getvalue()


def cancel(factory, owner, identifier):
    with writing(factory) as db:
        grant = owned(db, PairGrant, owner, identifier)
        db.delete(grant)
        log(db, owner, "pair", "cancelled")


def begin(factory, endpoint, request):
    # A scan creates only a pending challenge. The encrypted digits are returned once to
    # the phone. A later scan cannot replace the first phone's public key.
    require_endpoint(endpoint)
    with writing(factory) as db:
        grant = active_grant(db, OWNER, now_ms())
        if not grant or grant.id != request.id or grant.proof:
            raise denied()
        keys = endpoint.vault.exchange(grant, request.public_key)
        digits = f"{secrets.randbelow(1_000_000):06d}"
        grant.proof = endpoint.vault.proof(grant.id, digits)
        log(db, OWNER, "pair", "requested")
        challenge = json.dumps({"digits": digits, "expires_at": grant.expires_at}).encode()
        return encrypted_response(grant.id, keys, challenge)


def approve(factory, owner, endpoint, data):
    require_endpoint(endpoint)
    with writing(factory) as db:
        at = now_ms()
        grant = active_grant(db, owner, at)
        if not grant or data.grant_id != grant.id or not grant.proof:
            raise AppError("pair_closed", "手机尚未扫码，或本次配对已失效。", 409)
        expected = endpoint.vault.proof(grant.id, data.digits.get_secret_value())
        if hmac.compare_digest(grant.proof, expected):
            phone = Phone(
                id=grant.id,
                owner_id=owner,
                label=grant.label,
                created_at=at,
                expires_at=at + DEVICE_MS,
                sealed=grant.sealed,
            )
            db.add(phone)
            db.flush()
            db.add(PhoneScope(owner_id=owner, phone_id=phone.id))
            db.delete(grant)
            log(db, owner, "pair", "approved", phone.id)
            return info(phone, at)
        grant.failures += 1
        locked = grant.failures >= MAX_TRIES
        if locked:
            db.delete(grant)
        log(db, owner, "pair", "locked" if locked else "mismatch")
    # The failure count must commit even though the request fails.
    if locked:
        raise AppError("pair_locked", "核对失败次数已达上限，请重新生成二维码。", 429)
    raise AppError("wrong_digits", "与手机显示的数字不一致，请重新核对。", 422)


def disable(db, phone, at):
    if phone.revoked_at is None:
        phone.revoked_at = at
        phone.sealed = None
        phone_scope.clear(db, phone.owner_id, phone.id)
        log(db, phone.owner_id, "phone", "revoked", phone.id)


def revoke(factory, owner, identifier):
    with writing(factory) as db:
        phone = owned(db, Phone, owner, identifier)
        at = now_ms()
        disable(db, phone, at)
        return info(phone, at)


def device_query(identifier):
    return select(Phone).where(
        Phone.owner_id == OWNER,
        Phone.id == identifier,
        Phone.revoked_at.is_(None),
    )


def _authorized_payload(db, phone, query, now, *, advertise=False, news_format=False):
    """Use only after authenticating a live device in this snapshot."""
    scope = None
    if query.operation in ("read", "feed", "news", "projects") or (
        advertise and query.operation == "status"
    ):
        scope = phone_scope.resolve(db, phone)
        # A pre-0023 grant retains the old issue reader only. The opt-in
        # protocol hint cannot itself authorize a new data projection.
        if query.operation == "news" and (scope.legacy or not scope.public_news):
            raise denied()
        if scope.legacy and query.operation == "feed":
            raise denied()
        if not scope.legacy and (
            query.offset
            or (
                not scope.public_news
                and (query.before is not None or query.cutoff is not None or query.news_offset)
            )
        ):
            raise denied()
    if query.operation == "read":
        result = reading(
            db, OWNER, now=now, legacy_receipts=scope.legacy, **query.model_dump(exclude={"operation"})
        )
        if not scope.legacy:
            result = phone_projection.project(result, scope)
        # The 0006 wire format did not include minute-precision metadata.
        # Keep that contract byte-field compatible for pre-scope devices.
        projection = {"news": {"__all__": {"stated_time"}}} if scope.legacy else None
        payload = result.model_dump_json(exclude=projection).encode()
    elif query.operation == "news":
        payload = feed(db, OWNER, query, now, scope, originals=True).model_dump_json().encode()
    elif query.operation == "feed":
        payload = feed(db, OWNER, query, now, scope).model_dump_json().encode()
    elif query.operation == "projects":
        if query.model_fields_set != {"operation"}:
            raise denied()
        payload = phone_scope.project_page(scope).model_dump_json(exclude_none=True).encode()
    elif query.operation == "status":
        # Older devices see only the original status. Never
        # advertise grants, counts or scopes, and never outside encryption.
        info = {"paired": True}
        if advertise and not scope.legacy:
            features = ["phone.feed.v1", "phone.projects.v1"]
            if news_format and scope.public_news:
                features.append("phone.news.v1")
            info["capabilities"] = features
        payload = json.dumps(info, separators=(",", ":")).encode()
    elif query.operation == "logout":
        payload = None
    else:
        raise denied()
    return payload, scope


def _only_content_changed(previous, current, identifier):
    # A source edit need not touch the policy. One approval or withdrawal
    # increments it once. Multiple writes could have closed and reopened
    # a switch, even when the final values match. Fail closed in that case.
    if previous.legacy or current.version not in (previous.version, previous.version + 1):
        return False
    if any(
        scope.original_device != (identifier if scope.original_grants else "")
        for scope in (previous, current)
    ):
        return False
    updated = replace(
        previous,
        original_grants=current.original_grants,
        original_device=current.original_device,
        research_items=current.research_items,
        project_items=current.project_items,
        progress_cards=current.progress_cards,
    )
    # A policy-only change, including a version-only write, is not a refresh.
    return updated != previous and replace(updated, version=current.version) == current


def _projection_changed():
    # No titles, handles, counts, credentials or withdrawn bytes in this error.
    return AppError("projection_changed", "可读内容已变化，请重新核对。", 409)


def _live_phone(db, device, initial):
    live = db.scalar(device)
    if (
        live is None
        or live.expires_at <= now_ms()
        or live.created_at != initial.created_at
        or live.sealed != initial.sealed
    ):
        raise denied()
    return live


def _scope_changed(db, live, scope):
    if scope is None:
        return False
    current = phone_scope.resolve(db, live)
    if current == scope:
        return False
    if not _only_content_changed(scope, current, live.id):
        raise denied()
    return True


def _data_version(connection):
    # SQLite's counter is meaningful only on this same physical connection.
    return connection.exec_driver_sql("PRAGMA data_version").scalar_one()


def reader_request(
    factory, endpoint, request, clock, *, advertise=False, news_format=False, refresh=False
):
    require_endpoint(endpoint)
    device = device_query(request.id)
    with snapshot(factory) as db:
        phone = db.scalar(device.where(Phone.expires_at > now_ms()))
        if phone is None:
            grant = active_grant(db, OWNER, now_ms())
            if not grant or grant.id != request.id or not grant.proof:
                raise denied()
            keys = endpoint.vault.open(grant.id, grant.sealed)
            query = command(keys, request)
            if query.operation != "status":
                raise denied()
            return encrypted_response(request.id, keys, b'{"paired":false}', request.iv)
        keys = endpoint.vault.open(phone.id, phone.sealed)
        query = command(keys, request)
        read_at = clock()
        payload, scope = _authorized_payload(
            db, phone, query, read_at, advertise=advertise, news_format=news_format
        )
    if payload is not None:
        reply = encrypted_response(request.id, keys, payload, request.iv)
        # A public source can change without touching any grant. Rebuild the
        # same window, including old excerpts, at the original request time.
        check_source = query.operation in ("news", "read", "feed") and (
            scope.public_news or scope.legacy
        )
        can_refresh = (
            scope is not None
            and not scope.legacy
            and (
                query.operation == "news"
                or (refresh and query.operation in ("read", "feed", "projects"))
            )
        )
        obsolete = _projection_changed if can_refresh else denied
        for _ in range(2):
            with snapshot(factory) as db:
                connection = db.connection()
                before = _data_version(connection)
                live = _live_phone(db, device, phone)
                changed = _scope_changed(db, live, scope)
                # Status contains no stories. A content-only change is safe
                # only if this authenticated capabilities payload is identical.
                if (changed and query.operation == "status") or (not changed and check_source):
                    fresh, _ = _authorized_payload(
                        db, live, query, read_at, advertise=advertise, news_format=news_format
                    )
                    changed = fresh != payload
                # Finish snapshot()'s explicit read transaction before asking
                # whether a writer committed *during* the final source check.
                # Keep the connection pinned and never reuse this session.
                connection.exec_driver_sql("ROLLBACK")
                if _data_version(connection) != before:
                    continue
                if live.expires_at <= now_ms():
                    raise denied()
                if changed:
                    raise obsolete()
                return reply
        # Both attempts raced. Check for a hard denial first. A busy store
        # alone must neither invalidate pairing nor release an unverified page.
        with snapshot(factory) as db:
            live = _live_phone(db, device, phone)
            changed = _scope_changed(db, live, scope)
            if live.expires_at <= now_ms():
                raise denied()
            if changed and query.operation != "status":
                raise obsolete()
        raise AppError("busy", "可读内容正在更新，请稍后重试。", 503)
    # Only an authenticated device can end its own session. No other write operation is possible.
    revoke(factory, OWNER, request.id)
    return encrypted_response(request.id, keys, b'{"paired":false}', request.iv)
