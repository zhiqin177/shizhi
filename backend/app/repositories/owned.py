from contextlib import contextmanager

from sqlalchemy import select

from app.core.errors import AppError


@contextmanager
def snapshot(factory):
    # pysqlite in legacy mode needs explicit BEGIN for consistent multi-query reads.
    with factory() as db:
        db.connection().exec_driver_sql("BEGIN")
        yield db


@contextmanager
def writing(factory):
    # Reserve SQLite's single writer before reading any versions to prevent lost updates.
    with factory.begin() as db:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        yield db


def owned(db, model, owner, key, version=None):
    row = db.scalar(select(model).where(model.owner_id == owner, model.id == key))
    if row is None:
        raise AppError("not_found", "找不到这条记录。", 404)
    if version is not None and row.version != version:
        raise AppError("stale_version", "资料已更新。请刷新后重新核对。", 409)
    return row


def all_for(db, model, owner, *filters):
    return db.scalars(select(model).where(model.owner_id == owner, *filters))
