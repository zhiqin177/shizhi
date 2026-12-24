from sqlalchemy import select, update

from app.core.config import OWNER
from app.core.errors import AppError, conflict
from app.models.tables import Job
from app.repositories.audit import log
from app.schemas.contracts import Fault, JobView, State


def add(factory, owner: str, view: JobView, config_revision: str):
    with factory.begin() as db:
        db.add(
            Job(
                id=view.id,
                owner_id=owner,
                created_at=view.created_at,
                state=view.state,
                payload=view.model_dump(mode="json"),
                config_revision=config_revision,
            )
        )
        log(db, owner, "preview", view.state, view.id)


def get(factory, owner: str, uid: str) -> Job:
    with factory() as db:
        row = db.scalar(select(Job).where(Job.owner_id == owner, Job.id == uid))
    if row is None:
        raise AppError("not_found", "找不到这条记录。", 404)
    return row


def latest(factory, owner: str, limit: int = 15) -> list[Job]:
    with factory() as db:
        return list(
            db.scalars(
                select(Job)
                .where(Job.owner_id == owner)
                .order_by(Job.created_at.desc(), Job.id.desc())
                .limit(limit)
            )
        )


def transition(factory, owner: str, uid: str, before: State, view: JobView, action: str):
    with factory.begin() as db:
        result = db.execute(
            update(Job)
            .where(Job.owner_id == owner, Job.id == uid, Job.state == before)
            .values(state=view.state, payload=view.model_dump(mode="json"))
        )
        if result.rowcount != 1:
            raise conflict()
        log(db, owner, action, view.error.code if view.error else view.state, uid)


def recover(factory):
    with factory.begin() as db:
        interrupted = list(
            db.scalars(
                select(Job).where(Job.owner_id == OWNER, Job.state.in_([State.QUEUED, State.RUNNING]))
            )
        )
        for record in interrupted:
            view = JobView.model_validate(record.payload)
            view.state = record.state = State.FALLBACK
            view.error = Fault(
                code="interrupted", message="上次处理被中断，已保留本机摘录，未自动重发。"
            )
            view.can_confirm = False
            record.payload = view.model_dump(mode="json")
            log(db, record.owner_id, "recover", "interrupted", record.id)
