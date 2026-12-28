"""Server-installed local recipients. Reading a delivery is not proof of receipt."""

import json
from dataclasses import dataclass
from hashlib import sha256

from pydantic import ValidationError
from sqlalchemy import literal_column, select

from app.core.errors import AppError, conflict
from app.models.library import Project, now_ms
from app.models.skill_receiving import LocalDelivery, LocalFragment
from app.models.skill_tasks import SkillTask
from app.models.task_receipts import TaskReceipt
from app.repositories.owned import owned, writing
from app.schemas import skill_receiving as spec
from app.schemas.skill_tasks import ReceiptUpdate, TaskFragment, TaskQueueRequest
from app.services import skill_tasks as tasks
from app.tools.documents import protect_credentials


@dataclass(frozen=True)
class Receiver:
    """An installation object, never reconstructed from a client request."""

    box: tasks.Mailbox
    generation: str
    after_row: int = 0


def digest(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _installed(state, box):
    matches = [
        r for r in getattr(state, "skill_receivers", ()) if isinstance(r, Receiver) and r.box == box
    ]
    if (
        box.target
        and not spec.default_target(box.target)
        and len(matches) == 1
        and isinstance(matches[0].generation, str)
        and matches[0].generation.strip()
    ):
        return matches[0]
    return None


def _receiver(db, state, task):
    box = tasks.Mailbox(task.owner_id, task.role, task.target, task.project_id)
    receiver = _installed(state, box)
    if receiver and receiver.after_row:
        # A new installation must not give an older, never-queued draft a new destination.
        number = db.scalar(
            select(literal_column("skill_tasks.rowid"))
            .select_from(SkillTask)
            .where(SkillTask.owner_id == task.owner_id, SkillTask.id == task.id)
        )
        if number is None or number <= receiver.after_row:
            return None
    return receiver


def recipients(db, state, owner):
    result = []
    for r in getattr(state, "skill_receivers", ()):
        if not isinstance(r, Receiver) or r.box.owner != owner or _installed(state, r.box) is not r:
            continue
        box = r.box
        if box.project_id and not db.scalar(
            select(Project.id).filter_by(owner_id=owner, id=box.project_id, state="active")
        ):
            continue
        try:
            tasks.check_text(box.target)
            result.append(spec.Recipient(role=box.role, target=box.target, project_id=box.project_id))
        except (ValidationError, AppError):
            continue
    return result


def draft(db, state, owner, data):
    box = tasks.Mailbox(owner, data.role, data.target, data.project_id)
    receiver = _installed(state, box)
    if not receiver:
        raise AppError("receiver_disabled", "本机没有已授权的指定收件端。", 403)
    task = tasks.prepare(db, owner, data)
    result = preview(db, state, owner, task.id)
    if not result.binding or _installed(state, box) is not receiver:
        raise conflict()
    return result


def _binding(task, receiver):
    return digest(
        "skill.delivery.v1",
        task.owner_id,
        task.id,
        task.skill,
        task.generation,
        task.role,
        task.target,
        task.project_id,
        task.project_version,
        task.instruction,
        receiver.generation,
    )


def delivery(db, owner, key):
    return db.scalar(select(LocalDelivery).filter_by(owner_id=owner, task_id=key))


def require_manual(db, owner, key):
    if delivery(db, owner, key):
        raise AppError("receiver_only", "这项任务已绑定指定收件端，请核对该通道的回报。", 409)


def _bound(db, state, owner, key, receiver=None):
    task = tasks.current(db, owner, key)
    installed = _receiver(db, state, task)
    row = delivery(db, owner, key)
    if (
        not installed
        or (receiver is not None and receiver is not installed)
        or task.state != "queued"
        or not row
        or row.binding != _binding(task, installed)
    ):
        raise tasks.wrong_target()
    tasks.check_text(task.instruction)
    return task, row


def preview(db, state, owner, key):
    task = tasks.current(db, owner, key)
    tasks.check_text(task.instruction)
    receiver = _receiver(db, state, task)
    binding = _binding(task, receiver) if receiver else None
    status = "draft"
    notice = (
        "核对指定收件端和指令后，可交本机队列。"
        if receiver
        else "没有已授权的本机收件端。保留可复制指令，未代发。"
    )
    if task.state == "queued":
        _, row = _bound(db, state, owner, key)
        if row.acknowledged_at is not None:
            status, notice = "received", "指定本机收件端已签收，未外发。"
        else:
            status, notice = "queued", "已入本机队列，尚未签收。"
    return spec.Delivery(
        task_id=key,
        version=task.version,
        role=task.role,
        target=task.target,
        project_id=task.project_id,
        binding=binding,
        state=status,
        instruction=task.instruction,
        notice=notice,
    )


def confirm(db, state, owner, key, data):
    task = tasks.current(db, owner, key, data.version)
    receiver = _receiver(db, state, task)
    if not receiver:
        raise AppError("receiver_disabled", "未安装匹配的本机收件端，未代发。", 403)
    if task.state != "draft" or data.binding != _binding(task, receiver) or delivery(db, owner, key):
        raise conflict()
    # Never certify previously pasted fragments as received from this recipient.
    if db.scalar(select(TaskReceipt.id).filter_by(owner_id=owner, task_id=key).limit(1)):
        raise conflict()
    action = TaskQueueRequest(
        confirm=True,
        version=data.version,
        role=task.role,
        target=task.target,
        project_id=task.project_id,
    )
    tasks.queue(db, owner, key, action, (receiver.box,))
    db.add(LocalDelivery(owner_id=owner, task_id=key, binding=data.binding))
    db.flush()
    return preview(db, state, owner, key)


def waiting(state, receiver):
    """Only unacknowledged task IDs belonging to this exact installation, in queue order."""
    box = receiver.box
    query = (
        tasks._live(box.owner)
        .join(LocalDelivery, LocalDelivery.task_id == SkillTask.id)
        .where(
            LocalDelivery.owner_id == box.owner,
            LocalDelivery.acknowledged_at.is_(None),
            SkillTask.role == box.role,
            SkillTask.target == box.target,
            SkillTask.project_id == box.project_id,
            SkillTask.state == "queued",
            literal_column("skill_tasks.rowid") > receiver.after_row,
        )
        .add_columns(LocalDelivery.binding)
        .order_by(LocalDelivery.created_at, LocalDelivery.id)
    )
    with state.db() as db:
        keys = []
        for task, binding in db.execute(query.execution_options(yield_per=50)):
            if _installed(state, box) is receiver and _binding(task, receiver) == binding:
                keys.append(task.id)
                if len(keys) == 50:
                    break
        return keys


def read_local(state, receiver, key):
    """Read again after a crash until the recipient confirms its local copy."""
    with writing(state.db) as db, protect_credentials(state.config.read()):
        _, row = _bound(db, state, receiver.box.owner, key, receiver)
        if row.acknowledged_at is not None:
            return None
        return preview(db, state, receiver.box.owner, key)


def acknowledge(state, receiver, key, binding):
    with writing(state.db) as db, protect_credentials(state.config.read()):
        _, row = _bound(db, state, receiver.box.owner, key, receiver)
        if binding != row.binding:
            raise conflict()
        if row.acknowledged_at is not None:
            return False
        row.acknowledged_at = now_ms()
        return True


def offer(state, receiver, key, binding, *, part, total, quote, locator):
    """A receiver can propose text. Only the owner may release it to the existing ledger."""
    with writing(state.db) as db, protect_credentials(state.config.read()):
        task, row = _bound(db, state, receiver.box.owner, key, receiver)
        if row.acknowledged_at is None or binding != row.binding:
            raise conflict()
        try:
            data = spec.Body(part=part, total=total, quote=quote, locator=locator)
        except ValidationError:
            raise AppError("invalid_fragment", "请核对分片、原文或位置。", 422) from None
        if (data.total is not None and data.part > data.total) or not data.locator.isprintable():
            raise AppError("invalid_fragment", "请核对分片或原文位置。", 422)
        tasks.check_text(data.quote, data.locator)
        raw = data.model_dump_json()
        pin = digest(row.binding, raw)
        prior = db.scalar(
            select(LocalFragment.id).filter_by(owner_id=task.owner_id, delivery_id=row.id, binding=pin)
        )
        if prior:
            return prior
        fragment = LocalFragment(owner_id=task.owner_id, delivery_id=row.id, binding=pin, body=raw)
        db.add(fragment)
        db.flush()
        return fragment.id


def pending(db, state, owner, key, offset=0):
    _, row = _bound(db, state, owner, key)
    return list(
        db.scalars(
            select(LocalFragment.id)
            .filter_by(owner_id=owner, delivery_id=row.id)
            .where(LocalFragment.body.is_not(None))
            .order_by(LocalFragment.created_at, LocalFragment.id)
            .offset(offset)
            .limit(100)
        )
    )


def _item(db, state, owner, key, slot):
    task, row = _bound(db, state, owner, key)
    fragment = owned(db, LocalFragment, owner, slot)
    if row.acknowledged_at is None or fragment.delivery_id != row.id:
        raise tasks.wrong_target()
    if fragment.discarded_at is not None:
        raise AppError("discarded_fragment", "已忽略这条回报，未记入任务。", 409)
    if fragment.body is None:
        return task, fragment, None
    if digest(row.binding, fragment.body) != fragment.binding:
        raise conflict()
    data = spec.Body.model_validate_json(fragment.body)
    tasks.check_text(data.quote, data.locator)
    return task, fragment, data


def inspect(db, state, owner, key, slot):
    _, row, data = _item(db, state, owner, key, slot)
    if data is None:
        raise AppError("already_reviewed", "已核对，请查看任务回报。", 409)
    return spec.Fragment(id=slot, task_id=key, binding=row.binding, **data.model_dump())


def discard(db, state, owner, key, slot, data):
    """Forget the text but retain the fingerprint to block replays."""
    _, row, body = _item(db, state, owner, key, slot)
    if body is None or row.binding != data.binding:
        raise conflict()
    row.discarded_at = now_ms()
    row.body = None


def release(db, state, owner, key, slot, data):
    task, row, body = _item(db, state, owner, key, slot)
    if row.binding != data.binding:
        raise conflict()
    if body is None:
        return spec.Released(duplicate=True, progress=None)
    piece = TaskFragment(
        task_id=key,
        role=task.role,
        target=task.target,
        project_id=task.project_id,
        confirm=True,
        **body.model_dump(),
    )
    result = ReceiptUpdate.model_validate(tasks.accept(db, owner, key, piece))
    row.body = None
    return spec.Released(duplicate=result.duplicate, progress=result)
