"""Review fictional progress and a synthetic catalog without reading any checkout or running a CLI."""

import argparse
import sys
import time
from pathlib import Path

from desk_host import api_server
from mac_desktop import show_page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.models.library import now_ms
from app.schemas.portfolio import Area, Group, PortfolioSnapshot
from app.services.research import digest
from app.tools.workspace_example import EXAMPLE, sample_capture
from workspace_trial.web import Entry, application, gate

ROOT = Path(__file__).resolve().parents[1] / "data" / "fictional-workspace"


class Fiction:
    scope = EXAMPLE.model_copy(
        update={
            "mode": "current",
            "workspace": digest("demo"),
            "product": digest("demo-reader"),
        }
    )

    def __call__(self):
        return sample_capture("start").model_copy(update={"scope": self.scope})


def catalog(source):
    now = now_ms()
    names = [source.scope.name, "语音笔记", "山间书单"]
    groups = [Group(id=digest("demo-group", name), name=name) for name in names]
    areas = [
        Area(
            id=source.scope.workspace if i == 0 else digest("demo-area", g.name),
            group=g.id,
            name=g.name,
            current=i == 0,
            last=now if i < 2 else 0,
        )
        for i, g in enumerate(groups)
    ]
    return PortfolioSnapshot(observed=now, groups=groups, areas=areas)


def demo_app(root=ROOT):
    return application(Fiction(), root, catalog_reader=catalog)


def main():
    parser = argparse.ArgumentParser(description="拾知 · 虚构项目核对")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    app = demo_app()
    with api_server(app, args.port) as address:
        auth = gate(app)
        with api_server(auth, 0) as origin:
            entry = Entry(origin, address, demo=True)
            auth.state.desktop_entry = entry
            try:
                print("拾知 · 虚构项目演练（仅本机），按 Control+C 退出。", flush=True)
                if not show_page(entry.prepare(app.state.config.read().invite)):
                    raise SystemExit("未能打开浏览器。请在 Mac 上检查默认浏览器。")
                while True:
                    time.sleep(1)
                    entry.expire()
            finally:
                entry.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
