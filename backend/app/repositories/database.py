import fcntl
from contextlib import contextmanager
from pathlib import Path

from alembic.config import Config as AlembicConfig
from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import sessionmaker

from alembic import command
from app.core.config import BACKEND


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

        @event.listens_for(engine, "connect")
        def pragmas(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=8000")

        try:
            config = AlembicConfig()
            config.set_main_option("script_location", str(BACKEND / "alembic").replace("%", "%%"))
            with engine.begin() as conn:
                conn.exec_driver_sql("PRAGMA journal_mode=WAL")
                config.attributes["connection"] = conn
                command.upgrade(config, "head")
            file.chmod(0o600)
            yield sessionmaker(engine, expire_on_commit=False)
        finally:
            engine.dispose()
