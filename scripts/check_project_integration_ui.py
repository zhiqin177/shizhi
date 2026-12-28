"""Check the built project pages in Chrome on temporary loopback instances only.

Requires the desktop production build and test dependencies. Never builds, opens
an existing library, uses a saved browser profile, or writes screenshots.
"""

import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIDTHS = [1440, 1280, 768, 390]


def local_only(event, args):
    if event == "socket.connect":
        address = args[1]
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
            raise RuntimeError("External connection disabled")


def check_browser(base):
    # Import the ASGI application only after selecting an empty test instance.
    from app.core.config import Config, Paths
    from app.main import create_app
    from check_interaction_ui import workbench
    from check_journal_ui import JournalProbe
    from check_operations_ui import (
        DeskProbe,
        SyntheticAccounts,
        fault_tour,
        isolated_tour,
        projects_tour,
    )
    from check_package_project import check_package_project
    from demo_today import AT, application, prepare
    from desk_host import FRONTEND, api_server, desktop_server
    from local_runtime import complete
    from playwright.sync_api import sync_playwright

    if not complete(FRONTEND):
        raise SystemExit(
            "Prepare the desktop production build before the browser checks."
        )
    desktop = base / "desktop"
    shutil.copytree(
        FRONTEND / ".next/standalone",
        desktop,
        ignore=shutil.ignore_patterns(".env", ".env.*"),
    )

    def forbid_provider(*args, **kwargs):
        raise RuntimeError("Model calls disabled")

    flags = [
        "--disable-background-networking",
        "--disable-sync",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
    ]
    with (
        sync_playwright() as driver,
        driver.chromium.launch(channel="chrome", headless=True, args=flags) as browser,
    ):
        for name in ("details", "sources", "workbench", "conflicts", "package-project"):
            print(f"Checking {name}", flush=True)
            directory = base / name
            directory.mkdir()
            paths = Paths(directory / "data", directory / ".env")
            demo = name != "sources"
            if demo:
                config = prepare(paths, directory)
                app = application(config)
            else:
                config = Config(paths)
                app = create_app(
                    paths,
                    legacy_ui=False,
                    accounts=SyntheticAccounts(),
                    generate=forbid_provider,
                    clock=lambda: AT,
                )
            with (
                api_server(app) as api,
                desktop_server(desktop, api, demo=demo) as (url, _),
            ):
                if name == "conflicts":
                    fault_tour(browser, url, config, WIDTHS, False)
                    continue
                probe_type = JournalProbe if name == "package-project" else DeskProbe
                probe = probe_type(browser, url, audit=True)
                try:
                    if name == "workbench":
                        workbench(probe, config, app, WIDTHS)
                    else:
                        page = probe.login(config)
                        if name == "sources":
                            isolated_tour(probe, WIDTHS, directory, app)
                        elif name == "package-project":
                            # Only the package's project checks, including its
                            # SQLite event count. No distribution is created.
                            page.wait_for_load_state("networkidle")
                            check_package_project(
                                probe, paths.data / "shizhi.sqlite3", WIDTHS
                            )
                        else:
                            projects_tour(probe, WIDTHS)
                    probe.verify()
                    print(
                        f"{name}: {probe.visits} layout and accessibility checks passed",
                        flush=True,
                    )
                finally:
                    probe.context.close()


def main():
    parent = "/private/tmp" if sys.platform == "darwin" else None
    with tempfile.TemporaryDirectory(dir=parent, prefix="project-browser-") as tmp:
        base = Path(tmp).resolve()
        os.environ.update(
            HOME=str(base),
            TMPDIR=str(base),
            SHIZHI_INSTANCE_DIR=str(base / "empty"),
            NEXT_TELEMETRY_DISABLED="1",
        )
        sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]
        sys.addaudithook(local_only)
        check_browser(base)


def report_failure(kind, _error, tb):
    # An uncaught driver error may contain a URL, document text or profile path.
    frames = [
        f"{Path(frame.filename).name}:{frame.lineno}"
        for frame in traceback.extract_tb(tb)
        if Path(frame.filename).parent == ROOT / "scripts"
    ]
    print(kind.__name__, " > ".join(frames), file=sys.stderr)


if __name__ == "__main__":
    sys.excepthook = report_failure
    main()
