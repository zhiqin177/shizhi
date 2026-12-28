"""Exercise the production project pages against disposable, offline API results."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"


def capture():
    """Run in the child only, after the environment and instance have been isolated."""

    def offline_only(event, args):
        if event in {
            "socket.connect",
            "socket.getaddrinfo",
            "subprocess.Popen",
            "os.system",
        }:
            raise RuntimeError("External operations disabled for project verification")

    case = Path(os.environ["SHIZHI_PROJECT_CASE"])
    folder = case.parent / "samples"
    folder.mkdir(mode=0o700)
    os.environ["SHIZHI_INSTANCE_DIR"] = str(folder)
    sys.addaudithook(offline_only)
    sys.path[:0] = [str(BACKEND), str(BACKEND / "tests")]
    from app.core.config import Paths
    from library_support import call
    from test_progress import progress_inputs, propose
    from test_reading_index import PROJ, describe, timeline
    from test_reading_project_decisions import submit
    from test_research_replay import offline

    paths = Paths(folder / "data", folder / ".env")
    with offline(paths) as user:
        project, source, _ = progress_inputs(user, folder)
        describe(user, project, "试读新版访谈提纲。")
        propose(user, source, 12, "阶段：试读", "下一步：复盘", "期限：2026-08-29")
        start = timeline(user, project, limit=20)
        body = {"list": call(user, PROJ), "start": start}
        accepted = submit(user, start, "accept", "progress")
        assert accepted["project"]["due"] == "2026-08-20"
        assert accepted["changes"][0]["fields"] == {"due": "2026-08-29"}
        submit(user, start, "accept", "due", code=409)
        finished = submit(user, accepted, "status", status="finished")
        dated = submit(user, finished, "accept", "due")
        assert dated["project"]["state"] == "completed"
        assert dated["project"]["due"] == "2026-08-29"
        assert not dated["changes"]
        body.update(
            accepted=accepted, finished=finished, dated=dated, after=call(user, PROJ)
        )

    with offline(paths) as user:
        body["reopened"] = timeline(user, project)
        assert body["reopened"] == dated

    # Pass only the project response bodies, never a database or cookie.
    with case.open("x", encoding="utf-8") as output:
        json.dump(body, output, ensure_ascii=False, allow_nan=False)


def main():
    node = shutil.which("node")
    if not node:
        raise SystemExit("Node is required")
    parent = "/private/tmp" if sys.platform == "darwin" else None
    with tempfile.TemporaryDirectory(dir=parent, prefix="project-check-") as tmp:
        base = Path(tmp).resolve()
        home, scratch = base / "home", base / "scratch"
        home.mkdir()
        scratch.mkdir()
        case = base / "results.json"
        env = {
            "HOME": str(home),
            "TMPDIR": str(base),
            "PATH": os.defpath,
            "SHIZHI_INSTANCE_DIR": str(base / "instance"),
            "SHIZHI_PROJECT_CASE": str(case),
            "NEXT_TELEMETRY_DISABLED": "1",
            "CI": "1",
            "LANG": "en_US.UTF-8",
        }
        subprocess.run(
            [sys.executable, "-IB", str(Path(__file__).resolve()), "--capture"],
            cwd=BACKEND,
            env=env,
            check=True,
        )
        if not case.is_file():
            raise RuntimeError("Missing API results")
        env["TMPDIR"] = env["HOME"] = str(scratch)
        # Stop Vite's workspace lookup in this clean directory. Keep its
        # permission boundary away from the instance, home and application.
        workspace = base / "ui"
        workspace.mkdir()
        (workspace / "package.json").write_text('{"private":true}\n')
        (workspace / "pnpm-workspace.yaml").write_text("packages:\n  - 'frontend'\n")
        ui = workspace / "frontend"
        for folder in ("app", "components", "lib"):
            shutil.copytree(
                FRONTEND / folder,
                ui / folder,
                ignore=shutil.ignore_patterns(".env*", ".*"),
            )
        for name in ("package.json", "tsconfig.json", "vitest.config.mts"):
            shutil.copyfile(FRONTEND / name, ui / name)
        (ui / "tests").mkdir()
        for name in ("ops-samples.ts", "samples.ts", "project-reading.test.tsx"):
            shutil.copyfile(FRONTEND / "tests" / name, ui / "tests" / name)
        (ui / "node_modules").mkdir()
        for module in (FRONTEND / "node_modules").iterdir():
            if not module.name.startswith("."):
                (ui / "node_modules" / module.name).symlink_to(
                    module, target_is_directory=True
                )
        cmd = [
            node,
            "--permission",
            "--allow-worker",
            "--allow-addons",
            f"--allow-fs-read={node}",
            f"--allow-fs-read={Path(node).resolve()}",
            f"--allow-fs-read={FRONTEND / 'node_modules'}",
            f"--allow-fs-read={case}",
            f"--allow-fs-read={workspace}",
            f"--allow-fs-read={scratch}",
            f"--allow-fs-write={scratch}",
            "node_modules/vitest/vitest.mjs",
            "run",
            "--configLoader=native",
            "--no-fsModuleCache",
            "--no-cache",
            "--pool=threads",
            "--maxWorkers=1",
            "tests/project-reading.test.tsx",
        ]
        return subprocess.run(cmd, cwd=ui, env=env, check=False).returncode


if __name__ == "__main__":
    if sys.argv[1:] == ["--capture"]:
        capture()
    else:
        sys.exit(main())
