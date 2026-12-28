"""Exercise the desktop page against an in-process FastAPI instance without using the network.

From backend run .venv/bin/python -IB ../scripts/check_profile_integration.py.
The Vitest page sends its normal request sequence over a test-only pipe. The
fixture accepts only these operations and three synthetic locations.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock

PRODUCT = Path(__file__).resolve().parents[1]
API = {
    "GET": re.compile(
        r"(?:workspace|projects|sources|sync-runs/[a-f0-9]{32}|discovery(?:/profiles)?)"
    ),
    "POST": re.compile(
        r"(?:sources/[a-f0-9]{32}/sync|collection/preview|discovery/profiles/(?:preview|confirm))"
    ),
    "PUT": re.compile(
        r"discovery/(?:locations|scan|profiles/[a-f0-9]{32}/(?:permission|schedule|collection))"
    ),
}


def offline(event, _args):
    if event in {
        "socket.connect",
        "socket.getaddrinfo",
        "subprocess.Popen",
        "os.system",
    }:
        raise RuntimeError("External operation disabled")


def serve(base):
    sys.addaudithook(offline)
    # Keep the test export outside the copied installation's protected boundary.
    backend = base / "product" / "backend"
    sys.path[:0] = [str(backend), str(backend / "tests")]
    from app.core.config import Paths
    from library_support import call, project, wait, write_export
    from test_app_discovery import sandbox, signed, turns

    scan = Mock(return_value=({"spruce": "云杉笔记"}, False))
    export = write_export(base / "问答.json", turns())
    inbox = base / "收件箱"
    inbox.mkdir()
    progress = base / "进度.md"
    progress.write_text("虚构的阶段记录", encoding="utf-8")
    locations = {
        "/sample/" + item.name: str(item) for item in [export, inbox, progress]
    }
    labels = {value: key for key, value in locations.items()}
    instance = base / "instance"
    app = sandbox(Paths(instance / "data", instance / ".env"), scan)
    with signed(app) as t:
        # Keep a fixed Wednesday clock so recurring jobs cannot race the assertions.
        t.state.scheduler.clock = lambda: 1797998400000
        active = project(t, "云杉试验")
        collected = False
        for line in sys.stdin:
            request = json.loads(line)
            route, method = request["path"], request["method"]
            if method not in API or not API[method].fullmatch(route):
                raise ValueError("Unexpected route")
            body = request.get("body")
            if body is not None and "location" in body:
                if body["location"] not in locations:
                    raise ValueError("Unknown fixture")
                body["location"] = locations[body["location"]]
            response = t.client.request(method, "/api/v1/" + route, json=body)
            result = response.json()
            if not response.is_success:
                raise RuntimeError(f"{method} returned {response.status_code}")
            if route == "discovery/locations":
                scan.assert_not_called()
                assert not result["scan_enabled"]
            if route == "discovery/scan":
                scan.assert_called_once_with(("personal",))
            if route.endswith("/sync"):
                assert not collected and wait(t, result)["state"] == "done"
                collected = True
            if route == "sources":
                for source in result:
                    assert source["managed_by_profile"] and source["app_key"] is None
                    assert source["location"] in labels
                    # Do not expose host paths to the page or its assertion output.
                    source["location"] = labels[source["location"]]
                    if not collected or source["kind"] != "ai_file":
                        assert source["recent"] is None
            print(json.dumps(result), flush=True)
        assert collected
        profiles = call(t, "discovery/profiles")
        assert len(profiles) == 2
        by_purpose = {p["purpose"]: p for p in profiles}
        reports = by_purpose["reports"]
        assert not reports["readable"] and not reports["collecting"]
        assert reports["schedule"] == {"mode": "interval", "hours": 2}
        progress_row = by_purpose["progress"]
        assert progress_row["readable"] and not progress_row["collecting"]
        assert progress_row["project_id"] == active["id"]
        assert progress_row["schedule"] == {"mode": "manual"}
        assert all(not s["enabled"] for s in call(t, "sources"))
        assert call(t, "library")["total"] == 1
        scan.assert_called_once_with(("personal",))


def main():
    if sys.argv[1:] == ["--pipe"]:
        serve(Path(os.environ["SHIZHI_PROFILE_FIXTURE"]))
        return 0
    node = shutil.which("node")
    if not node:
        raise SystemExit("Node required")
    with tempfile.TemporaryDirectory(prefix="profile-check-") as name:
        base = Path(name).resolve()
        backend = base / "product" / "backend"
        for folder in ["alembic", "app", "tests"]:
            shutil.copytree(
                PRODUCT / "backend" / folder,
                backend / folder,
                ignore=shutil.ignore_patterns(".env*", "__pycache__", "*.pyc"),
            )
        shutil.copyfile(
            PRODUCT / "backend" / "pyproject.toml", backend / "pyproject.toml"
        )
        env = {
            "SHIZHI_PROFILE_FIXTURE": str(base),
            "HOME": str(base),
            "TMPDIR": str(base),
            "PATH": os.defpath,
            "LANG": "en_US.UTF-8",
            "CI": "1",
            "NEXT_TELEMETRY_DISABLED": "1",
        }
        return subprocess.run(
            [
                node,
                "node_modules/vitest/vitest.mjs",
                "run",
                "tests/profile-live.test.tsx",
                "--configLoader=native",
                "--no-fsModuleCache",
                "--no-cache",
                "--pool=threads",
                "--maxWorkers=1",
            ],
            cwd=PRODUCT / "frontend",
            env=env,
            check=False,
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
