import fcntl
import hashlib
import json
from collections import OrderedDict
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from threading import Lock

from alembic.config import Config as AlembicConfig
from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import sessionmaker

from alembic import command
from app.core.config import BACKEND
from app.services.daily_evidence import daily_checker, daily_index, daily_reader
from app.services.daily_original import search_reader
from app.services.report_identity import report_digest
from app.services.research_content import absent_reply
from app.services.research_permissions import permission_turn
from app.services.research_visibility import readable
from app.tools.news_versions import conflicts


def report_checker(encoding, capacity=4096):
    """Cache only long-text digests within a connection, never raw text or a match."""
    results = OrderedDict()

    def check(raw):
        if isinstance(raw, str):
            return report_digest(raw)
        if not isinstance(raw, bytes):
            return None
        key = hashlib.sha256(raw).digest() if len(raw) >= 8192 else None
        if key is not None and key in results:
            results.move_to_end(key)
            return results[key]
        try:
            result = report_digest(raw.decode(encoding))
        except UnicodeDecodeError:
            return None
        if key is not None:
            results[key] = result
            if len(results) > capacity:
                results.popitem(last=False)
        return result

    return check


def benchmark_checker(capacity=16_384):
    """Per-instance, bounded. Retain only content digests and conflict flags."""
    results = OrderedDict()
    lock = Lock()
    admissions = 0

    def check(topic, title, excerpt, facts):
        nonlocal admissions
        # The import fingerprint predates manual edits. Include all four live
        # fields with unambiguous boundaries, even when the revision is unchanged.
        text = f"{len(topic)}:{topic}{len(title)}:{title}{len(excerpt)}:{excerpt}{facts}"
        key = hashlib.sha256(text.encode()).digest()
        with lock:
            if key in results:
                results.move_to_end(key)
                return results[key]
        result = conflicts(topic, (title, excerpt, *json.loads(facts).values()), benchmark=True)
        with lock:
            if key in results:
                results.move_to_end(key)
                return results[key]
            results[key] = result
            if len(results) > capacity:
                results.popitem(last=False)
                # Bimodal insertion: a sequential scan just beyond capacity must
                # not evict the very next row on every miss. Reuse promotes a
                # cold entry. Admit one in 32 as hot so the working set can turn over.
                admissions = (admissions + 1) % 32
                if admissions:
                    results.move_to_end(key, last=False)
        return result

    return check


@contextmanager
def database(folder: Path):
    # Only one scheduler may own this database; an unrelated second instance must not
    # mark the first instance's live calls as interrupted.
    with (folder / "service.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("拾知已在此数据目录上运行。") from None
        file = folder / "shizhi.sqlite3"
        if file.is_symlink():
            raise RuntimeError("数据库不能指向其他目录。")
        engine = create_engine(
            URL.create("sqlite", database=str(file)),
            connect_args={"check_same_thread": False, "timeout": 8},
            hide_parameters=True,
        )
        benchmark_conflict = benchmark_checker()
        index = daily_index()
        daily_support = daily_checker(index=index)

        @event.listens_for(engine, "connect")
        def pragmas(conn, _):
            conn.create_function("research_readable", 2, readable, deterministic=True)
            conn.create_function("research_approval", 1, permission_turn, deterministic=True)
            conn.create_function("research_placeholder", 1, absent_reply, deterministic=True)
            conn.create_function("benchmark_conflict", 4, benchmark_conflict, deterministic=True)
            encoding = conn.execute("PRAGMA encoding").fetchone()[0]
            conn.create_function(
                "library_report_digest", 1, report_checker(encoding), deterministic=True
            )
            conn.create_function("daily_support", 9, partial(daily_support, encoding=encoding))
            reader = daily_reader(index, encoding)
            conn.create_function("daily_read", 10, reader)
            conn.create_function("daily_read", 11, reader)
            sequence = daily_reader(index, encoding, True)
            conn.create_function("daily_sequence", 10, sequence)
            conn.create_function("daily_sequence", 11, sequence)
            search = search_reader(index, encoding)
            conn.create_function("daily_search", 10, search)
            conn.create_function("daily_search", 14, search)
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=8000")

        try:
            config = AlembicConfig()
            config.set_main_option("script_location", str(BACKEND / "alembic").replace("%", "%%"))
            with engine.begin() as conn:
                conn.exec_driver_sql("PRAGMA journal_mode=WAL")
                # sqlite3 legacy mode may skip BEGIN for the first DDL statement.
                # Roll back schema and Alembic revision together on interruption.
                if not conn.connection.driver_connection.in_transaction:
                    conn.exec_driver_sql("BEGIN IMMEDIATE")
                config.attributes["connection"] = conn
                command.upgrade(config, "head")
            file.chmod(0o600)
            yield sessionmaker(engine, expire_on_commit=False)
        finally:
            engine.dispose()
