"""Use only disposable SQLite stores and generated report identities."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import URL, create_engine, func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import BACKEND
from app.models.library import Edition, Entry, Project, ProjectLink, now_ms, uid
from app.models.topic_review import TopicReview, TopicReviewMode
from app.repositories.database import database

OLD = "0014_reading_translations"
REVIEWS = "0015_topic_reviews"
NEW = "0026_skill_authoring"


def seed(db, owner="fictional"):
    project = Project(owner_id=owner, name="虚构的资料检索试验", state="active")
    entry = Entry(
        owner_id=owner,
        category="report",
        title="虚构的测试记录",
        body="搜过四次，四次都找到了。",
        digest="6" * 64,
        published_at=1,
    )
    db.add_all([project, entry])
    db.flush()
    edition = Edition(
        entry_id=entry.id,
        owner_id=owner,
        title=entry.title,
        category=entry.category,
        body=entry.body,
        digest=entry.digest,
        reason="import",
        observed_at=2,
    )
    link = ProjectLink(owner_id=owner, project_id=project.id, entry_id=entry.id)
    db.add_all([edition, link])
    db.flush()
    return dict(
        owner_id=owner,
        project_id=project.id,
        project_version=project.version,
        entry_id=entry.id,
        entry_version=entry.version,
        link_id=link.id,
        edition_id=edition.id,
        request_id=uid(),
        instance=uid(),
        status="pending",
        binding="1" * 64,
        fingerprint="2" * 64,
    )


@pytest.fixture
def store(tmp_path):
    with database(tmp_path) as factory:
        with factory.begin() as db:
            fields = seed(db)
        yield factory, fields


def test_upgrade_preserves_existing_data_and_restarts_without_duplicate_claim(tmp_path):
    engine = create_engine(URL.create("sqlite", database=str(tmp_path / "shizhi.sqlite3")))
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, OLD)
        assert not inspect(conn).has_table("topic_reviews")
        with Session(conn) as db:
            record = seed(db)
            db.commit()
    engine.dispose()

    before = now_ms()
    with database(tmp_path) as factory, factory.begin() as db:
        assert (
            db.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == NEW
        )
        assert db.scalar(select(TopicReview)) is None
        columns = {x["name"] for x in inspect(db.connection()).get_columns("topic_reviews")}
        assert columns == {"id", "created_at", *record}
        assert db.get(Entry, record["entry_id"]).body == "搜过四次，四次都找到了。"
        assert db.get(ProjectLink, record["link_id"]).entry_id == record["entry_id"]
        db.add(TopicReview(**record))
    with database(tmp_path) as factory, factory.begin() as db:
        row = db.scalars(select(TopicReview)).one()
        assert before <= row.created_at <= now_ms() and len(row.id) == 32
        assert {k: getattr(row, k) for k in record} == record
        assert not db.connection().exec_driver_sql("PRAGMA foreign_key_check").all()
    with database(tmp_path) as factory, pytest.raises(IntegrityError), factory.begin() as db:
        db.add(TopicReview(**record))


@pytest.mark.parametrize("change", [{"entry_version": 2}, {"request_id": "other"}])
def test_concurrent_same_request_or_same_association_revision_has_one_winner(store, change):
    factory, first = store
    barrier = Barrier(2)

    def insert(fields):
        barrier.wait(timeout=8)
        try:
            with factory.begin() as db:
                db.add(TopicReview(**fields))
        except IntegrityError:
            return False
        return True

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(insert, [first, first | change])) == [False, True]
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(TopicReview)) == 1


def test_unlink_reissue_and_relink_preserve_request_across_restart(tmp_path):
    with database(tmp_path) as factory:
        with factory.begin() as db:
            old = seed(db)
            db.add(TopicReview(**old))
        with factory.begin() as db:
            db.delete(db.get(ProjectLink, old["link_id"]))
            db.delete(db.get(Edition, old["edition_id"]))
            entry = db.get(Entry, old["entry_id"])
            entry.touch()
            db.flush()
            new_link = ProjectLink(
                owner_id=old["owner_id"], project_id=old["project_id"], entry_id=entry.id
            )
            new_edition = Edition(
                entry_id=entry.id,
                owner_id=entry.owner_id,
                title=entry.title,
                category=entry.category,
                body=entry.body,
                digest=entry.digest,
                reason="reissue",
                observed_at=4,
            )
            db.add_all([new_link, new_edition])
            db.flush()
            new = old | {
                "link_id": new_link.id,
                "edition_id": new_edition.id,
                "entry_version": entry.version,
            }
    with database(tmp_path) as factory:
        with factory() as db:
            saved = db.scalars(select(TopicReview)).one()
            assert saved.link_id == old["link_id"] != new["link_id"]
            assert saved.edition_id == old["edition_id"] != new["edition_id"]
        with pytest.raises(IntegrityError), factory.begin() as db:
            db.add(TopicReview(**new))
        with factory.begin() as db:
            db.add(TopicReview(**(new | {"request_id": uid()})))
        with factory() as db:
            assert {row.link_id for row in db.scalars(select(TopicReview))} == {
                old["link_id"],
                new["link_id"],
            }


@pytest.mark.parametrize("parent", ["entry_id", "project_id"])
def test_hard_delete_clears_only_related_reviews(store, parent):
    factory, fields = store
    with factory.begin() as db:
        other = seed(db, owner="other") | {"request_id": fields["request_id"]}
        db.add_all([TopicReview(**x) for x in [fields, other]])
    with factory.begin() as db:
        if parent == "project_id":
            db.delete(db.get(ProjectLink, fields["link_id"]))
            db.flush()
            db.delete(db.get(Project, fields[parent]))
        else:
            db.delete(db.get(Entry, fields[parent]))
    with factory() as db:
        assert db.scalars(select(TopicReview.owner_id)).all() == ["other"]
        assert not db.connection().exec_driver_sql("PRAGMA foreign_key_check").all()


@pytest.mark.parametrize(
    "change",
    [
        {"request_id": ""},
        {"request_id": "x" * 65},
        {"fingerprint": "x" * 63},
        {"binding": "x" * 65},
        {"entry_version": 0},
        {"project_version": -1},
        {"status": "unknown"},
        {"entry_id": "missing"},
        {"project_id": "missing"},
    ],
)
def test_malformed_storage_rows_are_rejected(store, change):
    factory, fields = store
    with pytest.raises(IntegrityError), factory.begin() as db:
        db.add(TopicReview(**(fields | change)))


@pytest.mark.parametrize("status", ["pending", "accepted", "rejected", "unavailable", "cancelled"])
def test_only_supported_states_roundtrip(store, status):
    factory, fields = store
    with factory.begin() as db:
        db.add(TopicReview(**(fields | {"status": status, "request_id": "z" * 64})))
    with factory() as db:
        assert db.scalars(select(TopicReview.status)).one() == status


def test_mode_upgrade_backfills_reviewed_projects_including_failed_and_revoked_claims(tmp_path):
    engine = create_engine(URL.create("sqlite", database=str(tmp_path / "shizhi.sqlite3")))
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, REVIEWS)
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == REVIEWS
        assert not inspect(conn).has_table("topic_review_modes")
        with Session(conn) as db:
            records = []
            for owner, status in enumerate(
                ("accepted", "unavailable", "pending", "cancelled", "rejected")
            ):
                fields = seed(db, owner=f"fictional-{owner}") | {"status": status}
                records.append(fields)
                db.add(TopicReview(**fields))
            # Two decisions from one project must produce only one mode row.
            db.add(TopicReview(**(records[0] | {"project_version": 2, "request_id": uid()})))
            untouched = seed(db, owner=records[0]["owner_id"])
            db.commit()
    engine.dispose()
    expected = {(f["owner_id"], f["project_id"]) for f in records}
    with database(tmp_path) as factory, factory.begin() as db:
        assert (
            db.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == NEW
        )
        assert {c["name"] for c in inspect(db.connection()).get_columns("topic_review_modes")} == {
            "owner_id",
            "project_id",
        }
        assert {(r.owner_id, r.project_id) for r in db.scalars(select(TopicReviewMode))} == expected
        assert db.get(TopicReviewMode, (untouched["owner_id"], untouched["project_id"])) is None
        assert db.scalar(select(func.count()).select_from(TopicReview)) == 6
        # Simulate the user's removal of the last reviewed report.
        db.delete(db.get(Entry, records[0]["entry_id"]))
    with database(tmp_path) as factory, factory.begin() as db:
        assert db.scalar(select(func.count()).select_from(TopicReview)) == 4
        assert {(r.owner_id, r.project_id) for r in db.scalars(select(TopicReviewMode))} == expected
        db.delete(db.get(Project, records[0]["project_id"]))
    with database(tmp_path) as factory, factory() as db:
        expected.remove((records[0]["owner_id"], records[0]["project_id"]))
        assert {(r.owner_id, r.project_id) for r in db.scalars(select(TopicReviewMode))} == expected
        assert not db.connection().exec_driver_sql("PRAGMA foreign_key_check").all()


def test_upgrade_restarts_after_interruption_without_partial_schema(tmp_path):
    from sqlalchemy import Engine, event

    engine = create_engine(URL.create("sqlite", database=str(tmp_path / "shizhi.sqlite3")))
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "0016_topic_review_mode")
        with Session(conn) as db:
            record = seed(db)
            db.commit()
        before = inspect(conn).get_table_names()
    engine.dispose()

    def interrupt(conn, cursor, statement, *_):
        if "CREATE TABLE reading_spaces" in statement:
            raise InterruptedError("test interruption during migration")

    event.listen(Engine, "before_cursor_execute", interrupt)
    try:
        with pytest.raises(InterruptedError), database(tmp_path):
            pytest.fail("migration should have been interrupted")
    finally:
        event.remove(Engine, "before_cursor_execute", interrupt)

    try:
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == (
                "0016_topic_review_mode"
            )
            assert inspect(conn).get_table_names() == before
    finally:
        engine.dispose()
    with database(tmp_path) as factory, factory.begin() as db:
        assert db.get(Entry, record["entry_id"]).body == "搜过四次，四次都找到了。"
        assert (
            db.connection().exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == NEW
        )
        assert not db.connection().exec_driver_sql("PRAGMA foreign_key_check").all()
