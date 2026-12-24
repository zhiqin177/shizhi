import time

from sqlalchemy.orm import Session

from app.models.tables import Audit


def log(db: Session, owner: str, action: str, result: str, job_id: str | None = None):
    """Only pass application-owned event codes, never content or provider errors."""
    db.add(Audit(owner_id=owner, at=int(time.time()), action=action, result=result, job_id=job_id))
