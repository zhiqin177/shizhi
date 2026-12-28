"""An isolated desktop fixture, with a fixed Shanghai afternoon and a real published issue."""

import sys
import tempfile
from datetime import datetime
from itertools import combinations
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import OWNER, Config, Paths
from app.models.library import (
    Edition,
    Entry,
    Origin,
    Project,
    ProjectEvent,
    Proposal,
    Source,
    SyncRun,
)
from app.models.tables import Job
from app.repositories.owned import writing
from app.schemas.contracts import NewJob, Provider
from app.services.research import SHANGHAI
from demo_briefs import LAST_REPORT, MINUTE, demo_app, materialize, service
from demo_insights import morning
from desk_host import run
from example_data import QUESTION, invoke
from sqlalchemy import select

NOON = int(datetime(2026, 12, 23, 12, tzinfo=SHANGHAI).timestamp()) * 1000
AT = NOON + 222 * MINUTE


def before_noon(client, root, noon):
    morning(client, root, noon)
    invoke(
        client,
        "POST",
        "projects",
        confirm=True,
        name="知页",
        stage="内测复盘",
        next_step="整理 5 位体验者的访谈记录",
        follow=True,
        due="2026-12-23",
    )
    with writing(client.app.state.db) as db:
        # Keep evidence in the fictional day even when the demo runs months later.
        for i, project in enumerate(db.scalars(select(Project))):
            stamp = noon - (115 - i) * MINUTE
            project.created_at = project.updated_at = stamp
            project.provenance = {
                field: [{**source, "observed_at": stamp} for source in evidence]
                for field, evidence in project.provenance.items()
            }
        for proposal in db.scalars(select(Proposal)):
            proposal.effective_at = proposal.created_at = proposal.updated_at = (
                noon - 5 * MINUTE
            )
            proposal.evidence = [
                {**source, "observed_at": proposal.effective_at}
                for source in proposal.evidence
            ]
        for historical in db.scalars(select(ProjectEvent)):
            historical.evidence = [
                {
                    **source,
                    "observed_at": min(historical.created_at, noon - 112 * MINUTE),
                }
                for source in historical.evidence
            ]
            if historical.created_at >= noon:
                historical.created_at = noon - 112 * MINUTE
        daily = db.scalars(select(Origin).where(Origin.kind == "grok_daily")).one()
        # The local import uses the server wall clock for storage. Give the fiction
        # its own arrival times, including afternoon work that must miss the noon issue.
        for report in db.scalars(select(Entry)):
            delta = {"competitor": 200, "investigation": 86}.get(report.category)
            if report.id == daily.entry_id:
                delta = -180
            elif report.title == QUESTION.split("，")[0]:
                delta = 128
            elif report.title == LAST_REPORT:
                report.title = "语音笔记试用回访"
                delta = 25
            if delta is None:
                continue
            stamp = noon + delta * MINUTE
            report.created_at = report.updated_at = stamp
            if report.id != daily.entry_id:
                report.published_at = stamp
            for model in (Origin, Edition):
                for row in db.scalars(select(model).where(model.entry_id == report.id)):
                    row.created_at = row.observed_at = stamp
                    if isinstance(row, Edition):
                        row.title = report.title
                    elif report.title == "语音笔记试用回访":
                        row.locator = report.title + ".md"


def local_clips(client):
    """Persist a normal local-only excerpt. This path never probes or confirms a provider."""
    from daily_clips import snapshot

    client.app.state.scheduler.clock = lambda: AT
    materials = snapshot(client, NOON)
    request = NewJob(
        provider=Provider.LOCAL, categories=["public"], label="午报中的 5 条日报摘录"
    )
    # Demo only: save the seven possible nonempty combinations of fictional
    # materials as local excerpts, with no provider or external confirmation.
    previews = []
    categories = {"public": "资讯", "research": "研究", "project": "项目"}
    for count in range(1, 4):
        for chosen in combinations(categories, count):
            label = " ".join(categories[k] for k in chosen) + " · 本机预览"
            preview = NewJob(
                provider=Provider.LOCAL, categories=list(chosen), label=label
            )
            previews.append(client.app.state.agent.create(OWNER, preview))
    job = client.app.state.agent._preview(OWNER, request, materials, [])
    with writing(client.app.state.db) as db:
        for i, item in enumerate(previews, 1):
            preview = db.get(Job, item.id)
            preview.created_at = NOON - i * MINUTE
            preview.payload = {**preview.payload, "created_at": preview.created_at}
        record = db.get(Job, job.id)
        record.created_at = NOON + MINUTE
        record.payload = {**record.payload, "created_at": record.created_at}


def prepare(paths, root, *, clips=True):
    if paths.data.exists() or paths.env.exists():
        raise RuntimeError("只允许在空的体验目录运行。")
    config = Config(paths)
    with service(paths, NOON) as client:
        invoke(client, "POST", "session", invite_code=config.read().invite)
        materialize(
            client, root, NOON, before_publish=before_noon, through_evening=False
        )
        with writing(client.app.state.db) as db:
            for source in db.scalars(select(Source).where(Source.kind == "reports")):
                source.last_attempt = source.last_success = AT
                for task in db.scalars(
                    select(SyncRun).where(SyncRun.source_id == source.id)
                ):
                    task.created_at = task.started_at = AT - 5_000
                    task.finished_at = AT
        if clips:
            local_clips(client)
        invoke(client, "DELETE", "session")
    return config


def application(config):
    return demo_app(config, NOON, None, at=AT, legacy_ui=False)


def main():
    with tempfile.TemporaryDirectory(prefix="shizhi-today-") as directory:
        root = Path(directory).resolve()
        config = prepare(Paths(root / "data", root / ".env"), root)
        print(
            "这是单独的虚构体验，日期固定为 12 月 23 日。不会接入个人资料或调用模型。"
        )
        return run(config, application(config), demo=True)


if __name__ == "__main__":
    sys.exit(main())
