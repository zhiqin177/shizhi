"""Explicit owner decisions for a *single* verified phone article, never whole reports.

The signed-in desktop can request an individual review. Pairing grants no
additional text. The phone reader never receives an approval or review token.
"""

from dataclasses import dataclass

from pydantic import Field
from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.insights import Article
from app.models.library import now_ms
from app.models.phone_scope import PhonePublicCopy
from app.schemas import phone_scope as spec
from app.schemas.contracts import Model
from app.schemas.library import Decision, Identifier, Version
from app.services import daily_original, news, phone_projection, phone_scope
from app.services.research import digest


class PhoneCopyPreviewRequest(Model):
    version: Version
    article_id: Identifier
    article_version: Version


# Existing Python callers used this name before the desktop route was mounted.
PreviewRequest = PhoneCopyPreviewRequest


class ConfirmRequest(PhoneCopyPreviewRequest, Decision):
    preview_id: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class Preview:
    title: str
    text: str
    article_id: str
    preview_id: str


def binding(owner, key, article, original):
    report = original.report
    return digest(
        "phone.single-public-copy.v1",
        owner,
        key,
        article.id,
        article.version,
        article.title,
        article.excerpt,
        article.fingerprint,
        article.published_at,
        report.id,
        report.version,
        report.position,
        original.text,
        original.url,
    )


def verified(db, owner, ids):
    """Batch-check only the selected page or this phone's saved receipts."""
    if not ids:
        return {}
    at = now_ms()
    rows = list(
        db.scalars(
            select(Article).where(
                Article.owner_id == owner,
                Article.id.in_(ids),
                Article.reviewed.is_(False),
                news.active_article(owner, before=at + 1),
            )
        )
    )
    originals = daily_original.visible(db, owner, rows, at) if rows else {}
    return {
        article.id: (article, original)
        for article in rows
        if (original := originals.get(article.id))
        and original.state == "available"
        and original.report
        and original.text.strip()
        and len(original.text) <= 8192
        and phone_projection.safe_fields(article.title, article.topic, article.excerpt, original.text)
    }


def approvals(db, scope):
    if scope.legacy or not scope.public_news:
        raise conflict()
    saved = phone_scope.original_grants(db, scope)
    checked = verified(db, scope.owner_id, list(saved))
    items = []
    for article_id, proof in sorted(saved.items()):
        pair = checked.get(article_id)
        if pair and binding(scope.owner_id, scope.phone_id, *pair) == proof:
            article, _ = pair
            items.append(
                spec.CopyApproval(
                    article_id=article_id, title=article.title, article_version=article.version
                )
            )
        else:
            items.append(spec.CopyApproval(article_id=article_id))
    return spec.CopyApprovals(version=scope.version, items=items)


def _review(db, owner, key, data):
    scope = phone_scope.active(db, owner, key, data)
    if scope.legacy or not scope.public_news:
        raise conflict()
    pair = verified(db, owner, [data.article_id]).get(data.article_id)
    if not pair or pair[0].version != data.article_version:
        raise conflict()
    article, original = pair
    proof = binding(owner, key, article, original)
    preview = Preview(article.title, original.text, article.id, digest(proof, scope.version))
    return scope, proof, preview


def preview(db, owner, key, data: PhoneCopyPreviewRequest):
    return _review(db, owner, key, data)[2]


def desktop_preview(db, owner, key, data: PhoneCopyPreviewRequest):
    scope, proof, checked = _review(db, owner, key, data)
    old = phone_scope.original_grants(db, scope).get(data.article_id)
    return spec.CopyPreview(
        version=scope.version,
        article_id=checked.article_id,
        article_version=data.article_version,
        title=checked.title,
        text=checked.text,
        preview_id=checked.preview_id,
        approved=old == proof,
        replaces=bool(old and old != proof),
    )


def approve(db, owner, key, data: ConfirmRequest):
    if not isinstance(data, ConfirmRequest) or data.confirm is not True:
        raise conflict()
    scope, proof, checked = _review(db, owner, key, data)
    if data.preview_id != checked.preview_id:
        raise conflict()
    saved = phone_scope.original_grants(db, scope)
    if data.article_id not in saved and len(saved) >= 20:
        raise AppError("copy_limit", "每台设备最多保留二十条单独核准的资讯原文。", 409)
    current = db.get(PhonePublicCopy, (key, data.article_id))
    if current:
        if current.owner_id != owner:
            raise conflict()
        # A fresh preview of the same grant cannot consume another approval
        # or invalidate unrelated previews and in-flight reads.
        if current.approval == proof:
            raise AppError("stale_preview", "这条资讯的当前原文已核准，无需重复确认。", 409)
        current.approval = proof
    else:
        db.add(
            PhonePublicCopy(owner_id=owner, phone_id=key, article_id=data.article_id, approval=proof)
        )
    scope.touch()
    db.flush()
    return scope.version


def withdraw(db, owner, key, article_id, data: Decision):
    if not isinstance(data, Decision) or data.confirm is not True:
        raise conflict()
    scope = phone_scope.active(db, owner, key, data)
    if scope.legacy or not scope.public_news:
        raise conflict()
    grant = db.get(PhonePublicCopy, (key, article_id))
    if not grant or grant.owner_id != owner:
        raise conflict()
    db.delete(grant)
    scope.touch()
    db.flush()
    return scope.version
