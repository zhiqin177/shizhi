"""Only the signed-in desktop can change an individual phone's reading policy."""

from fastapi import APIRouter, Request

from app.api.reading import reader_write
from app.api.routes import JobID, Owner
from app.schemas import phone_progress as progress
from app.schemas import phone_scope as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision
from app.services import phone_copies
from app.services import phone_scope as service

router = APIRouter(
    prefix="/api/v1/phones/{key}/scope",
    responses={
        s: {"model": ErrorBody} for s in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.get("")
def permissions(key: JobID, request: Request, owner: Owner) -> spec.PhonePermissions:
    with reader_write(request) as db:
        return service.view(db, service.active(db, owner, key))


@router.put("")
def update(
    key: JobID, request: Request, owner: Owner, data: spec.PhoneScopeChange
) -> spec.PhonePermissions:
    with reader_write(request) as db:
        return service.change(db, service.active(db, owner, key, data), data)


@router.put("/setting")
def change_setting(
    key: JobID, request: Request, owner: Owner, data: spec.SingleSetting
) -> spec.PhonePermissions:
    with reader_write(request) as db:
        return service.single_setting(db, service.active(db, owner, key, data), data)


@router.post("/summaries/preview")
def preview(key: JobID, request: Request, owner: Owner, data: spec.SummaryDraft) -> spec.SummaryPreview:
    with reader_write(request) as db:
        return service.preview(db, service.active(db, owner, key, data), data)


@router.post("/candidates")
def candidates(
    key: JobID, request: Request, owner: Owner, data: spec.CandidateQuery
) -> spec.Candidates:
    with reader_write(request) as db:
        return service.candidates(db, service.active(db, owner, key, data), data)


@router.post("/summaries")
def approve(
    key: JobID, request: Request, owner: Owner, data: spec.ApproveSummary
) -> spec.PhonePermissions:
    with reader_write(request) as db:
        return service.share(db, service.active(db, owner, key, data), data)


@router.post("/summaries/confirm")
def confirm_preview(
    key: JobID, request: Request, owner: Owner, data: spec.ReviewedSummary
) -> spec.PhonePermissions:
    # The original endpoint remains available to older local clients only.
    with reader_write(request) as db:
        return service.share(db, service.active(db, owner, key, data), data)


@router.delete("/summaries/{slot}")
def remove(
    key: JobID, slot: JobID, request: Request, owner: Owner, data: Decision
) -> spec.PhonePermissions:
    with reader_write(request) as db:
        return service.remove(db, service.active(db, owner, key, data), slot)


@router.get("/progress", response_model_exclude_none=True)
def approved_progress(key: JobID, request: Request, owner: Owner) -> progress.PhoneProgressApprovals:
    with reader_write(request) as db:
        return service.progress_view(db, service.active(db, owner, key))


@router.post("/progress/preview", response_model_exclude_none=True)
def preview_progress(
    key: JobID, request: Request, owner: Owner, data: progress.PhoneProgressDraft
) -> progress.PhoneProgressPreview:
    with reader_write(request) as db:
        return service.progress_review(db, service.active(db, owner, key, data), data)[0]


@router.post("/progress/versions")
def progress_versions(
    key: JobID, request: Request, owner: Owner, data: spec.ProjectSelection
) -> spec.ProgressSelection:
    with reader_write(request) as db:
        return service.progress_selection(db, service.active(db, owner, key, data), data)


@router.post("/progress", response_model_exclude_none=True)
def approve_progress(
    key: JobID, request: Request, owner: Owner, data: progress.PhoneProgressConfirm
) -> progress.PhoneProgressApprovals:
    with reader_write(request) as db:
        return service.approve_progress(db, service.active(db, owner, key, data), data)


@router.get("/copies")
def approved_copies(key: JobID, request: Request, owner: Owner) -> spec.CopyApprovals:
    with reader_write(request) as db:
        return phone_copies.approvals(db, service.active(db, owner, key))


@router.post("/copies/preview")
def preview_copy(
    key: JobID, request: Request, owner: Owner, data: phone_copies.PhoneCopyPreviewRequest
) -> spec.CopyPreview:
    with reader_write(request) as db:
        return phone_copies.desktop_preview(db, owner, key, data)


@router.post("/copies")
def approve_copy(
    key: JobID, request: Request, owner: Owner, data: phone_copies.ConfirmRequest
) -> spec.CopyResult:
    with reader_write(request) as db:
        version = phone_copies.approve(db, owner, key, data)
        return spec.CopyResult(version=version, article_id=data.article_id, approved=True)


@router.delete("/copies/{article_id}")
def withdraw_copy(
    key: JobID, article_id: JobID, request: Request, owner: Owner, data: Decision
) -> spec.CopyResult:
    with reader_write(request) as db:
        version = phone_copies.withdraw(db, owner, key, article_id, data)
        return spec.CopyResult(version=version, article_id=article_id, approved=False)
