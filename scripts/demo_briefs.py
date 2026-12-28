"""Replay a fictional day using normal imports and the real scheduling/publishing path."""

import sys
import tempfile
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import OWNER, Config, Paths
from app.main import create_app
from app.models.library import (
    Edition,
    Entry,
    Origin,
    Project,
    ProjectEvent,
    Proposal,
    Source,
    SyncRun,
    now_ms,
)
from app.repositories.owned import writing
from app.services import library
from app.services.research import SHANGHAI
from example_data import MISSING, OTHER, invoke, seed
from fastapi.testclient import TestClient
from launch import serve
from sqlalchemy import event, select

MINUTE = 60_000
EVENING_OFFSET = 360 * MINUTE
LAST_REPORT = "晚间试用回访"
LATE_REPORT = "录音环境补充说明"


def recent_noon():
    now = datetime.now(SHANGHAI)
    day = now if now.hour >= 18 else now - timedelta(days=1)
    return (
        int(day.replace(hour=12, minute=0, second=0, microsecond=0).timestamp()) * 1000
    )


def materialize(client, root, noon, *, before_publish=None, through_evening=True):
    """Called only on a fresh, disposable database with the five known example cards."""
    ids = seed(client, root / "虚构输入")
    scheduler = client.app.state.scheduler
    with writing(client.app.state.db) as db:
        # Set only the simulated ingestion times. Never adjust timestamps on a personal instance.
        stamps = {}
        for row in db.scalars(select(Entry)):
            stamp = (
                noon
                + {"competitor": -84, "investigation": -27, "question": -1}[
                    row.category
                ]
                * MINUTE
            )
            if row.title == OTHER:
                stamp = noon
            elif row.title == MISSING:
                stamp = noon + 95 * MINUTE
            row.published_at = row.created_at = row.updated_at = stamp
            stamps[row.id] = stamp
        if len(stamps) != 5:
            raise RuntimeError("虚构材料数量不符。")
        for model in (Origin, Edition):
            for row in db.scalars(select(model)):
                row.created_at = row.observed_at = stamps[row.entry_id]
        for index, historical in enumerate(
            db.scalars(select(ProjectEvent).order_by(ProjectEvent.created_at))
        ):
            historical.created_at = noon - (130 - index) * MINUTE
        for proposal in db.scalars(select(Proposal)):
            proposal.created_at = proposal.updated_at = noon - 5 * MINUTE
        for source in db.scalars(select(Source)):
            source.created_at = noon - 180 * MINUTE
            source.last_success = source.last_attempt = noon - 20_000
        for run in db.scalars(select(SyncRun)):
            run.created_at = run.started_at = noon - 25_000
            run.finished_at = noon - 20_000
        # The 11:42 report was not present at noon. Its only eligible issue is the evening.
        for title, text, stamp, arrived in [
            (
                LATE_REPORT,
                "会议室的空调噪声会干扰录音。下一轮将在安静环境和会议室分别试录。",
                noon - 18 * MINUTE,
                noon + 12 * MINUTE,
            ),
            (
                LAST_REPORT,
                "3 位试用者建议把转写和原录音放在同一页。下一轮再确认他们最常用的回看方式。",
                noon + EVENING_OFFSET,
                noon + EVENING_OFFSET,
            ),
        ]:
            _, card = library.put_report(
                db, OWNER, title + ".md", text, len(text.encode()), stamp=stamp
            )
            card.created_at = card.updated_at = arrived
            for model in (Origin, Edition):
                db.scalar(
                    select(model).where(model.entry_id == card.id)
                ).created_at = arrived
    if before_publish:
        before_publish(client, root, noon)
    # Advance the application's clock, never the operating system clock.
    scheduler.clock = lambda: noon
    scheduler.publish()
    if through_evening:
        scheduler.clock = lambda: noon + EVENING_OFFSET + 7 * MINUTE
        scheduler.publish()
    return ids


def service(paths, noon):
    return TestClient(
        create_app(paths, clock=lambda: noon - 180 * MINUTE),
        base_url="http://127.0.0.1:8421",
        client=("127.0.0.1", 41023),
        headers={"X-Shizhi-Action": "1"},
    )


def prepare(root, noon):
    paths = Paths(root / "data", root / ".env")
    if paths.data.exists() or paths.env.exists():
        raise RuntimeError("仅限全新体验目录。")
    config = Config(paths)
    with service(paths, noon) as client:
        invoke(client, "POST", "session", invite_code=config.read().invite)
        materialize(client, root, noon)
        invoke(client, "DELETE", "session")
    return config


def demo_app(config, noon, reader, *, at=None, legacy_ui=True):
    # Replay the period immediately following this evening, including if a demo is
    # opened between 12:00 and 18:00. Only fictional business events use replay time.
    def replay_now():
        if at is not None:
            return at
        return min(
            noon + 24 * 60 * MINUTE - 1,
            max(now_ms(), noon + EVENING_OFFSET + 8 * MINUTE),
        )

    @contextmanager
    def attach(state):
        def stamp_events(session, *_):
            for row in session.new:
                if isinstance(row, (Edition, ProjectEvent)) and row.created_at is None:
                    row.created_at = replay_now()
            # A replayed review and the event it creates must land on the same side
            # of the issue cutoff. This listener is scoped to the disposable demo DB.
            for row in session.dirty:
                if isinstance(row, (Proposal, Project)) and session.is_modified(row):
                    row.updated_at = replay_now()

        event.listen(state.db, "before_flush", stamp_events)
        try:
            with reader(state) if reader else nullcontext() as endpoint:
                yield endpoint
        finally:
            event.remove(state.db, "before_flush", stamp_events)

    return create_app(
        config.paths,
        demonstration=True,
        reader=attach,
        clock=replay_now,
        legacy_ui=legacy_ui,
    )


def main():
    from reader_host import preview

    with tempfile.TemporaryDirectory(prefix="shizhi-briefs-") as folder:
        noon = recent_noon()
        config = prepare(Path(folder).resolve(), noon)
        print(
            "本机体验 · 临时虚构资料。登录后打开「每日简报」。体验链接只在这台电脑上有效。"
        )
        return serve(config, demo_app(config, noon, preview), port=0)


if __name__ == "__main__":
    sys.exit(main())
