"""Only local signed-in readers may confirm or open a reading position."""

from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.library import FreshReader, protect
from app.api.routes import JobID, Owner, browser_cookie
from app.core.errors import AppError, conflict
from app.models.reading import ReadingPin
from app.repositories import sessions
from app.repositories.owned import owned, writing
from app.schemas import reading as spec
from app.schemas.contracts import ErrorBody
from app.schemas.library import Decision, Deleted
from app.schemas.project_topics import ReferenceQuery
from app.services import project_topics, reading
from app.services import reading_translation as translation
from app.services.phones import snapshot
from app.tools.documents import protect_credentials
from app.tools.reading_png import decode_png

router = APIRouter(
    prefix="/api/v1/reading/pins",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)
Version = Annotated[int, Query(ge=1)]
Context = Annotated[int, Query(ge=0, le=96)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


@contextmanager
def reader_write(request: Request):
    # A logout or credential change may have completed while waiting for the write lock.
    with writing(request.app.state.db) as db:
        config = request.app.state.config.read()
        sessions.active_owner(db, request.cookies.get(browser_cookie(request)), config.invite)
        with protect_credentials(config):
            yield db


@router.post("", status_code=201)
def save_pin(request: Request, owner: Owner, data: spec.PinCreate) -> spec.ReadingCard:
    state = request.app.state
    if isinstance(data.reference, ReferenceQuery):
        project_topics.reference(state.db, owner, data.reference, state.scheduler.clock())
    with reader_write(request) as db:
        if isinstance(data.reference, ReferenceQuery):
            project_topics.recheck_for_pin(db, owner, data.reference, state.scheduler.clock())
        return reading.create(db, owner, data)


@router.get("")
def list_pins(
    request: Request, owner: Owner, offset: Offset = 0, limit: Annotated[int, Query(ge=1, le=100)] = 25
) -> list[spec.ReadingCard]:
    with snapshot(request.app.state.db) as db:
        return reading.listing(db, owner, offset, limit)


def _pin(
    request: Request,
    owner: Owner,
    key: JobID,
    version: Version,
    context: Context = 0,
    figure_offset: Offset = 0,
):
    with snapshot(request.app.state.db) as db:
        result = reading.view(db, reading.current(db, owner, key, version), context, figure_offset)
    return owner, result, context, figure_offset


def _same(owner, reader):
    if owner != reader:
        raise AppError("login_required", "请重新登录。", 401)


@router.get("/{key}")
def open_pin(
    request: Request, item: Annotated[tuple, Depends(_pin)], reader: FreshReader
) -> spec.PinView:
    owner, prior, context, offset = item
    _same(owner, reader)
    with protect_credentials(request.app.state.config.read()), snapshot(request.app.state.db) as db:
        active = reading.current(db, owner, prior.id, prior.version)
        if prior != reading.view(db, active, context, offset):
            raise conflict()
    return prior


@router.delete("/{key}")
def remove_pin(request: Request, owner: Owner, key: JobID, data: Decision) -> Deleted:
    with reader_write(request) as db:
        db.delete(owned(db, ReadingPin, owner, key, data.version))
    return Deleted()


@router.post("/{key}/figures", status_code=201)
def attach_figure(
    request: Request, owner: Owner, key: JobID, data: spec.AttachFigure
) -> spec.ReadingCard:
    decoded = decode_png(data.filename, data.content)
    with reader_write(request) as db:
        return reading.attach(db, owner, key, data, decoded)


def _figure(
    request: Request,
    owner: Owner,
    key: JobID,
    figure_id: JobID,
    pin_version: Version,
    version: Version,
    context: Context = 0,
):
    args = owner, key, pin_version, figure_id, version, context
    with snapshot(request.app.state.db) as db:
        return args, reading.original(db, *args)


@router.get("/{key}/figures/{figure_id}")
def read_figure(
    request: Request, item: Annotated[tuple, Depends(_figure)], reader: FreshReader
) -> spec.FigureView:
    args, prior = item
    _same(args[0], reader)
    with protect_credentials(request.app.state.config.read()), snapshot(request.app.state.db) as db:
        if prior != reading.original(db, *args):
            raise conflict()
    return prior


@router.delete("/{key}/figures/{figure_id}")
def remove_figure(
    request: Request, owner: Owner, key: JobID, figure_id: JobID, data: spec.RemoveFigure
) -> Deleted:
    with reader_write(request) as db:
        owned(db, ReadingPin, owner, key, data.pin_version)
        db.delete(reading.occurrence(db, owner, key, figure_id, data.version))
    return Deleted()


@router.post("/{key}/translation/preview")
def translation_preview(
    request: Request, owner: Owner, key: JobID, data: Decision
) -> spec.TranslationPreview:
    with reader_write(request) as db:
        src, _ = translation.source(db, owner, key, data.version)
        return spec.TranslationPreview(
            **src.model_dump(), eligible=translation.eligible(request.app.state, src.binding)
        )


@router.post("/{key}/translation", status_code=202)
def translate(request: Request, owner: Owner, key: JobID, data: spec.Translate) -> spec.TranslationView:
    state = request.app.state
    token = request.cookies.get(browser_cookie(request))
    reserved = False
    try:
        with reader_write(request) as db:
            src, anchor = translation.source(db, owner, key, data.version)
            if src.binding != data.binding:
                raise conflict()
            row = translation.lookup(db, owner, src, anchor, data.request_id)
            if row is not None:
                return translation.view(row, src, anchor, state.translation_instance)
            selector = state.translation_selector
            if not translation.eligible(state, src.binding):
                raise AppError("translation_disabled", "选文未获发送许可，仍可阅读原文。", 403)
            reserved = state.translation_capacity.acquire(blocking=False)
            if not reserved:
                raise AppError("translation_busy", "已有翻译在进行，请稍后再试。", 429)
            row = translation.reserve(
                db, owner, src, anchor, data.request_id, state.translation_instance
            )
            task = translation.Task(owner, key, data.version, data.request_id, row.id, anchor)
            result = translation.view(row, src, anchor, state.translation_instance)
        try:
            state.translation_workers.submit(translation.run, state, task, token, selector)
        except RuntimeError:
            translation.fail(state, task)
            raise AppError("translation_stopped", "翻译暂时不可用，原文仍可阅读。", 503) from None
        reserved = False
        return result
    finally:
        if reserved:
            state.translation_capacity.release()


def _check_translation(request, owner, key, request_id, version, cancel=False):
    with reader_write(request) as db:
        src, anchor = translation.source(db, owner, key, version)
        row = translation.lookup(db, owner, src, anchor, request_id)
        return translation.view(row, src, anchor, request.app.state.translation_instance, cancel=cancel)


@router.get("/{key}/translation/{request_id}")
def get_translation(
    request: Request, owner: Owner, key: JobID, request_id: JobID, version: Version
) -> spec.TranslationView:
    return _check_translation(request, owner, key, request_id, version)


@router.delete("/{key}/translation/{request_id}")
def stop_translation(
    request: Request, owner: Owner, key: JobID, request_id: JobID, data: Decision
) -> spec.TranslationView:
    return _check_translation(request, owner, key, request_id, data.version, True)
