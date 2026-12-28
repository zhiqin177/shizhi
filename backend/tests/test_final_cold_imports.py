"""Exercise each entry point before any test fixtures have warmed the app import graph."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ENTRY_POINTS = (
    "app.reader",
    "app.services.phones",
    "app.services.phone_copies",
    "app.services.phone_original",
    "app.services.phone_feed",
    "app.services.phone_scope",
    "app.services.organizer",
    "app.services.news_changes",
    "app.services.reading_feed",
    "app.services.reading_index",
    "app.services.topic_frontier",
    "app.api.briefs",
    "app.api.reading_feed",
    "app.api.reading_index",
    "app.api.phone_scope",
    "app.main",
)
PROBE = """
import importlib
import sys
from pathlib import Path

def offline(event, args):
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "sqlite3.connect",
                 "subprocess.Popen", "os.system"}:
        raise AssertionError("side effect during import: " + event)

sys.addaudithook(offline)
assert "app" not in sys.modules
sys.path.insert(0, str(Path.cwd()))
module = importlib.import_module(sys.argv[1])
assert Path(module.__file__).resolve().is_relative_to(Path.cwd() / "app")
"""


@pytest.mark.parametrize("entry", ENTRY_POINTS)
def test_entry_point_imports_first_in_a_fresh_process(entry, tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", PROBE, entry],
        cwd=BACKEND,
        env={
            "HOME": str(tmp_path),
            "TMPDIR": str(tmp_path),
            "PATH": os.environ.get("PATH", ""),
            "LANG": "en_US.UTF-8",
            "TZ": "Asia/Shanghai",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_snapshot_compatibility_and_one_read_transaction(tmp_path):
    from sqlalchemy import URL, create_engine, text
    from sqlalchemy.orm import sessionmaker

    from app.repositories.owned import snapshot, writing
    from app.services.phones import snapshot as phone_snapshot

    assert phone_snapshot is snapshot
    engine = create_engine(URL.create("sqlite", database=str(tmp_path / "fixture.db")))
    factory = sessionmaker(engine)
    query = text("SELECT version FROM fixture")
    try:
        with engine.begin() as db:
            assert db.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one() == "wal"
            db.exec_driver_sql("CREATE TABLE fixture (version INTEGER)")
            db.exec_driver_sql("INSERT INTO fixture VALUES (1)")
        with phone_snapshot(factory) as first:
            assert first.scalar(query) == 1
            with writing(factory) as writer:
                writer.execute(text("UPDATE fixture SET version=2"))
            assert first.scalar(query) == 1
        with snapshot(factory) as second:
            assert second.scalar(query) == 2
    finally:
        engine.dispose()
