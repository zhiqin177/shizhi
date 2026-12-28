"""Explicit confirmation for the exact question and locally verified excerpts."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.reading import reader_write
from app.api.routes import JobID, Owner, browser_cookie
from app.core.errors import AppError, conflict
from app.schemas import ask_review as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Consent
from app.schemas.library_ask import Ask
from app.services import ask_review as review

router = APIRouter(
    prefix="/api/v1/library/ask/review",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.post("/preview")
def preview(request: Request, owner: Owner, data: Ask) -> spec.AskReviewPreview:
    plan = review.preview(request.app.state, owner, data)
    with reader_write(request) as db:
        review.validate(db, owner, plan)
    return plan


@router.post("", status_code=202)
def submit(request: Request, owner: Owner, data: spec.AskReviewSubmit) -> spec.AskReviewResult:
    state = request.app.state
    token = request.cookies.get(browser_cookie(request))
    plan = review.preview(state, owner, Ask(q=data.q, project_id=data.project_id))
    if data.anchor != plan.anchor or data.binding != plan.binding:
        raise conflict()
    reserved = False
    try:
        with reader_write(request) as db:
            review.validate(db, owner, plan)
            row = review.find(db, owner, data.request_id)
            if row:
                return review.view(row, state.ask_instance, plan)
            selector = state.ask_selector
            if not review.eligible(state, plan.binding) or not review.permits_review(db, owner, state):
                raise AppError("ask_disabled", "没有获准发送本次问题和原文。", 403)
            reserved = state.ask_capacity.acquire(blocking=False)
            if not reserved:
                raise AppError("ask_busy", "已有问题在核对，请稍后再试。", 429)
            row = review.reserve(
                db, owner, data.request_id, state.ask_instance, plan.anchor, plan.binding
            )
            task = review.Task(owner, row.request_id, row.id, plan)
            result = review.view(row, state.ask_instance)
        try:
            state.ask_workers.submit(review.run, state, task, token, selector)
        except RuntimeError:
            review.fail(state, task)
            raise AppError("ask_stopped", "服务暂时不可用。", 503) from None
        reserved = False
        return result
    finally:
        if reserved:
            state.ask_capacity.release()


@router.post("/{request_id}/result")
def result(request: Request, owner: Owner, request_id: JobID, data: Ask) -> spec.AskReviewResult:
    state = request.app.state
    # Polling a pending job must not rescan the library. Once complete, rebuild
    # the same preview to reject changed references without storing user text.
    with state.db() as db:
        row = review.find(db, owner, request_id)
        if not row:
            raise AppError("not_found", "找不到这次查证。", 404)
        if row.status == "pending" and row.instance == state.ask_instance:
            return review.view(row, state.ask_instance)
    plan = review.preview(state, owner, data)
    with reader_write(request) as db:
        row = review.find(db, owner, request_id)
        if not row:
            raise conflict()
        review.validate(db, owner, plan)
        return review.view(row, state.ask_instance, plan)


@router.delete("/{request_id}")
def cancel(request: Request, owner: Owner, request_id: JobID, data: Consent) -> spec.AskReviewResult:
    state = request.app.state
    with reader_write(request) as db:
        row = review.find(db, owner, request_id)
        if not row:
            raise AppError("not_found", "找不到这次核对。", 404)
        review.save(row, "cancelled")
        return review.view(row, state.ask_instance)
