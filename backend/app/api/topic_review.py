"""Server-side consent and an isolated executor for a single topic review."""

from fastapi import APIRouter, Depends, Request

from app.api.library import protect
from app.api.reading import reader_write
from app.api.routes import JobID, Owner, browser_cookie
from app.core.errors import AppError, conflict
from app.schemas import topic_review as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Consent
from app.services import project_topics, topic_signal
from app.services import topic_review as review

router = APIRouter(
    prefix="/api/v1/projects/topics/review",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


@router.post("/preview")
def preview(request: Request, owner: Owner, data: spec.Target) -> spec.Preview:
    state = request.app.state
    with reader_write(request) as db:
        src = project_topics.review_target(db, owner, data, state.scheduler.clock())
        return spec.Preview(
            **data.model_dump(),
            binding=src.row.binding,
            anchor=review.anchor(src.row),
            report=src.body,
            instructions=topic_signal.SYSTEM,
            eligible=review.eligible(state, src.row.binding),
        )


@router.post("", status_code=202)
def submit(request: Request, owner: Owner, data: spec.Submit) -> spec.Result:
    state = request.app.state
    token = request.cookies.get(browser_cookie(request))
    reserved = False
    try:
        with reader_write(request) as db:
            src = project_topics.review_target(db, owner, data, state.scheduler.clock())
            if data.anchor != review.anchor(src.row) or data.binding != src.row.binding:
                raise conflict()
            row = review.find(db, owner, data.request_id)
            if row is not None:
                if review.anchor(row) != data.anchor:
                    raise conflict()
                return review.view(row, state.topic_instance)
            selector = state.topic_selector
            if not review.eligible(state, data.binding):
                raise AppError("topic_disabled", "未获发送许可，不发送报告。", 403)
            reserved = state.topic_capacity.acquire(blocking=False)
            if not reserved:
                raise AppError("topic_busy", "已有报告在核对，请稍后再试。", 429)
            claim = review.reserve(db, src, data.request_id, state.topic_instance)
            task = review.Task(owner, data.request_id, claim, data.anchor)
            result = review.view(src.row, state.topic_instance)
        try:
            state.topic_workers.submit(review.run, state, task, token, selector)
        except RuntimeError:
            review.fail(state, task)
            raise AppError("topic_stopped", "服务暂时不可用。", 503) from None
        reserved = False
        return result
    finally:
        if reserved:
            state.topic_capacity.release()


def read(request, owner, request_id, *, cancel=False):
    state = request.app.state
    with reader_write(request) as db:
        row = review.find(db, owner, request_id)
        if not row:
            raise AppError("not_found", "找不到这次核对。", 404)
        if cancel:
            review.set_status(row, "cancelled")
        else:
            src = project_topics.review_target(db, owner, row, state.scheduler.clock())
            if review.anchor(src.row) != review.anchor(row):
                raise conflict()
        return review.view(row, state.topic_instance)


@router.get("/{request_id}")
def get_review(request: Request, owner: Owner, request_id: JobID) -> spec.Result:
    return read(request, owner, request_id)


@router.delete("/{request_id}")
def cancel_review(request: Request, owner: Owner, request_id: JobID, data: Consent) -> spec.Result:
    return read(request, owner, request_id, cancel=True)
