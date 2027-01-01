"""Compile the previous schema and exercise the new revision with made-up records only."""

from alembic.config import Config as AlembicConfig
from sqlalchemy import URL, MetaData, Table, create_engine, text
from sqlalchemy.orm import Session

from alembic import command
from app.core.config import BACKEND, OWNER, Config
from app.models.library import Project
from app.models.project_index import ProjectBinding
from app.repositories.database import database
from app.services import project_daily

OLD = "0028_intake_window"
HEAD = "0029_project_daily"
NOW = 1_788_480_000_000
TABLES = ("project_roots", "project_sightings", "projects", "project_bindings", "project_events")


def records(connection):
    return {
        name: [
            dict(row)
            for row in connection.execute(text(f"SELECT * FROM {name} ORDER BY id")).mappings()
        ]
        for name in TABLES
    }


def test_previous_directory_grants_keep_all_existing_bits_and_no_daily_plan(paths):
    Config(paths)
    file = paths.data / "shizhi.sqlite3"
    engine = create_engine(URL.create("sqlite", database=str(file)))
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    try:
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, OLD)
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == OLD
            schema = MetaData()
            roots = Table("project_roots", schema, autoload_with=conn)
            sightings = Table("project_sightings", schema, autoload_with=conn)
            for i, automatic in enumerate((False, True)):
                key = str(i + 1) * 32
                conn.execute(
                    roots.insert().values(
                        id=key,
                        owner_id=OWNER,
                        created_at=NOW,
                        version=7,
                        updated_at=NOW,
                        identity=f"fictional-grant-{i}",
                        name=f"虚构目录{i}",
                        location=f"/fictional/never-open/{i}",
                        automatic=automatic,
                        checked_at=NOW,
                        next_check=NOW + 1_800_000,
                        issue=None,
                    )
                )
                conn.execute(
                    sightings.insert().values(
                        id=str(i + 3) * 32,
                        owner_id=OWNER,
                        root_id=key,
                        created_at=NOW,
                        identity=f"fictional-repository-{i}",
                        name=f"虚构项目{i}",
                        location=f"虚构项目{i}",
                        strength="strong",
                        signals=["虚构依据"],
                        source_count=8,
                        latest_at=NOW - 2000,
                        ignored=False,
                        present=True,
                    )
                )
            with Session(conn) as db:
                project = Project(owner_id=OWNER, name="虚构项目0", state="active", stage="旧记录")
                db.add(project)
                db.flush()
                project_id = project.id
                db.add(
                    ProjectBinding(
                        owner_id=OWNER, project_id=project_id, identity="fictional-repository-0"
                    )
                )
                db.commit()
            original = records(conn)
    finally:
        engine.dispose()

    for _ in range(2):
        with database(paths.data) as factory, factory() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
            current = records(db)
            for name in TABLES:
                added = {
                    "project_roots": {"daily_at": None, "attempted_at": None},
                    "project_sightings": {"source_changed": None},
                }.get(name, {})
                assert current[name] == [row | added for row in original[name]]
            view = project_daily.listing(db, OWNER)
            manual, interval = view.roots
            assert manual.version == interval.version == 7
            assert manual.at is interval.at is None
            assert manual.mode == "manual" and manual.next_check is None
            assert interval.mode == "interval" and interval.next_check == NOW + 1_800_000
            assert (
                manual.checked_at
                == interval.checked_at
                == manual.attempted_at
                == interval.attempted_at
                == NOW
            )
            assert manual.pending_count == 0 and interval.pending_count == 1
            assert manual.activities[0].project_id == project_id
            assert manual.activities[0].activity == "unknown"
            assert not interval.activities
            assert "fictional" not in view.model_dump_json()
            assert db.scalar(text("PRAGMA integrity_check")) == "ok"
            assert not db.execute(text("PRAGMA foreign_key_check")).all()
