"""Two real issues, one approved project change, and a separate offline phone preview."""

import sys
import tempfile
from functools import partial
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import Paths
from app.models.library import Project, ProjectEvent, Proposal
from app.repositories.owned import writing
from demo_briefs import EVENING_OFFSET, MINUTE, demo_app, service
from demo_insights import evening_updates
from demo_today import NOON
from demo_today import prepare as seed
from desk_host import run
from example_data import FIRST, PENDING, invoke
from reader_host import preview
from sqlalchemy import select

EVENING = NOON + EVENING_OFFSET
AT = EVENING + 8 * MINUTE


def approve(client):
    scheduler = client.app.state.scheduler
    at = NOON + 223 * MINUTE
    scheduler.clock = lambda: at
    with client.app.state.db() as db:
        change = db.scalars(select(Proposal).where(Proposal.state == "pending")).one()
        proposal_id, project_id = change.id, change.project_id
    current = invoke(client, "GET", f"projects/{project_id}")
    if current["due"] != FIRST["due"] or current["changes"][0]["fields"] != {
        "due": PENDING
    }:
        raise RuntimeError("体验进度变化与预期不符。")
    invoke(
        client,
        "POST",
        f"changes/{proposal_id}/review",
        action="accept",
        confirm=True,
        version=current["changes"][0]["version"],
        project_version=current["version"],
    )
    with writing(client.app.state.db) as db:
        event = db.scalars(
            select(ProjectEvent).where(ProjectEvent.proposal_id == proposal_id)
        ).one()
        event.created_at = at
        db.get(Proposal, proposal_id).updated_at = at
        db.get(Project, project_id).updated_at = at
    return current["name"]


def prepare(root, *, clips=True, paths=None):
    config = seed(paths or Paths(root / "data", root / ".env"), root, clips=clips)
    with service(config.paths, NOON) as client:
        invoke(client, "POST", "session", invite_code=config.read().invite)
        name = approve(client)
        scheduler = client.app.state.scheduler
        scheduler.clock = lambda: EVENING
        scheduler.publish()
        evening_updates(client, root, NOON)
        for when, expected in [(NOON, FIRST["due"]), (EVENING, PENDING)]:
            data = invoke(client, "GET", f"briefs?cutoff={when}")
            if [p["due"] for p in data["actions"] if p["name"] == name] != [expected]:
                raise RuntimeError("两期出刊时的进度未保持独立。")
            if any(n["late"] for n in data["items"]) != (when == EVENING):
                raise RuntimeError("迟到资料归期不符。")
        invoke(client, "DELETE", "session")
    return config


LOCAL_PREVIEW = partial(preview, formal=True)


def application(config, reader=LOCAL_PREVIEW):
    return demo_app(config, NOON, reader, at=AT, legacy_ui=False)


def main():
    with tempfile.TemporaryDirectory(prefix="shizhi-journal-") as folder:
        config = prepare(Path(folder).resolve())
        print(
            "双端虚构体验 · 12 月 23 日 18:08。打开「手机访问」后，生成二维码并点「打开手机预览」。"
        )
        print("只在这台电脑上打开两个独立窗口。不会开启中继或读取个人资料。")
        return run(config, application(config), demo=True)


if __name__ == "__main__":
    sys.exit(main())
