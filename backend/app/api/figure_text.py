"""Local, explicit OCR only on a current reading figure. Recheck after work."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.library import FreshReader, _check_reader, protect
from app.api.routes import JobID, Owner
from app.core.errors import conflict
from app.schemas import figure_text as spec
from app.schemas.contracts import ErrorBody
from app.services import figure_text, reading
from app.services.phones import snapshot
from app.tools.documents import protect_credentials

router = APIRouter(
    prefix="/api/v1/reading/pins",
    dependencies=[Depends(protect)],
    responses={
        n: {"model": ErrorBody} for n in (400, 401, 403, 404, 409, 413, 415, 422, 429, 500, 503)
    },
)


def _read(request: Request, owner: Owner, key: JobID, figure_id: JobID, data: spec.Request):
    args = owner, key, data.pin_version, figure_id, data.version, 0
    with snapshot(request.app.state.db) as db:
        source = reading.original(db, *args)
    return args, source, figure_text.inspect(source)


@router.post("/{key}/figures/{figure_id}/text")
def read_text(
    request: Request, item: Annotated[tuple, Depends(_read)], reader: FreshReader
) -> spec.Text:
    args, source, result = item
    _check_reader(args[0], reader)
    state = request.app.state
    with protect_credentials(state.config.read()), snapshot(state.db) as db:
        if source != reading.original(db, *args):
            raise conflict()
        return figure_text.answer(source, result)
