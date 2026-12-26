"""Repeat the FR2/FR3 offline checks without loading an installed user instance."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
CASES = (
    "tests/test_research.py",
    "tests/test_research_intent.py",
    "tests/test_research_length.py",
    "tests/test_research_cursor.py",
    "tests/test_research_replay.py",
    "tests/test_research_ties.py",
    "tests/test_research_pages.py",
    "tests/test_source_access.py",
    "tests/test_library.py",
    "tests/test_app_transcripts.py",
    "tests/test_app_discovery.py",
    "tests/test_native_deliveries.py",
    "tests/test_collection.py",
    "tests/test_grok_daily.py",
    "tests/test_progressive_ingest.py",
    "tests/test_home_projection.py",
    "tests/test_organizer.py",
    "tests/test_research_history_pages.py",
    "tests/test_daily_progress.py",
)

# Block accidental launches of native clients or connections. TestClient
# uses in-process ASGI. Its event loop can still create a local socket pair.
PYTEST = """
import sys
def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"}:
        raise RuntimeError("External operation disabled during isolated verification")
sys.addaudithook(offline)
import pytest
sys.exit(pytest.main(sys.argv[1:]))
"""


def main():
    parent = "/private/tmp" if sys.platform == "darwin" else None
    with tempfile.TemporaryDirectory(dir=parent, prefix="shizhi-qa-") as name:
        base = Path(name).resolve()
        home, instance = base / "home", base / "instance"
        home.mkdir()
        instance.mkdir()
        env = {
            "HOME": str(home),
            "SHIZHI_INSTANCE_DIR": str(instance),
            "TMPDIR": str(base),
            "PATH": os.defpath,
            "LANG": "en_US.UTF-8",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        cmd = [
            sys.executable,
            "-B",
            "-c",
            PYTEST,
            "-q",
            "-s",
            "--tb=short",
            "--basetemp",
            str(base / "cases"),
            *CASES,
        ]
        return subprocess.run(cmd, cwd=BACKEND, env=env, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
