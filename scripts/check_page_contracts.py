"""Run the real API and UI against temporary, offline examples only."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from check_research_replay import BACKEND, PYTEST

FRONTEND = BACKEND.parent / "frontend"
GROUPS = ("projects", "news", "briefs", "grants")


def copy_sources(base):
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".env*")
    for folder in ("app", "tests", "alembic"):
        shutil.copytree(BACKEND / folder, base / "backend" / folder, ignore=ignore)
    shutil.copy2(BACKEND / "pyproject.toml", base / "backend")
    ui = base / "frontend"
    for folder in ("app", "components", "lib", "phone", "tests"):
        shutil.copytree(FRONTEND / folder, ui / folder, ignore=ignore)
    for file in (
        "package.json",
        "tsconfig.json",
        "vitest.config.mts",
        "vite.reader.mts",
        "next.config.ts",
        "eslint.config.mjs",
        "proxy.ts",
    ):
        shutil.copy2(FRONTEND / file, ui)
    # Vite's cache and temporary config must never land in the source installation.
    modules = ui / "node_modules"
    modules.mkdir()
    for path in (FRONTEND / "node_modules").iterdir():
        if not path.name.startswith("."):
            (modules / path.name).symlink_to(path, target_is_directory=path.is_dir())


def run(base, groups, full):
    node = shutil.which("node")
    if not node:
        raise SystemExit("Node is required")
    for name in ("home", "instance", "cases"):
        (base / name).mkdir()
    env = {
        "HOME": str(base / "home"),
        "SHIZHI_INSTANCE_DIR": str(base / "instance"),
        "SHIZHI_CASE_DIR": str(base / "cases"),
        "TMPDIR": str(base),
        "PATH": os.defpath,
        "LANG": "en_US.UTF-8",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "NEXT_TELEMETRY_DISABLED": "1",
        "CI": "1",
    }
    product = base / "product"
    # Stop package/workspace discovery inside the temporary tree.
    (base / "package.json").write_text('{"private":true}\n')
    (base / "pnpm-workspace.yaml").write_text("packages:\n  - 'product/frontend'\n")
    copy_sources(product)
    py = [sys.executable, "-B", "-c", PYTEST, "-q", "--tb=short"]
    py.extend(f"tests/page_{g}.py" for g in groups)
    subprocess.run(py, cwd=product / "backend", env=env, check=True)
    for name in groups:
        assert (base / "cases" / f"{name}.json").is_file(), name

    # The test runner may cache data, but neither dependency symlinks nor
    # the source copies, exported responses and temporary database need writes.
    scratch = base / "node-tmp"
    scratch.mkdir()
    env["HOME"] = str(scratch)
    env["TMPDIR"] = str(scratch)

    def check(label, *args, vitest=False):
        # Only Vite needs its native compiler and Vitest's worker threads.
        js = [
            node,
            "--permission",
            f"--allow-fs-read={base}",
            f"--allow-fs-read={FRONTEND / 'node_modules'}",
            f"--allow-fs-read={node}",
            f"--allow-fs-read={Path(node).resolve()}",
            f"--allow-fs-write={scratch}",
            *(("--allow-worker", "--allow-addons") if vitest else ()),
            *args,
        ]
        subprocess.run(js, cwd=product / "frontend", env=env, check=True)
        print(f"{label} passed", flush=True)

    tests = [] if full else [f"tests/page-{name}.test.tsx" for name in groups]
    check(
        "Node permission checks",
        "-e",
        """
        const { resolve } = require('node:path');
        const has = process.permission.has;
        const outside = resolve(process.env.TMPDIR, '../..', 'fictional-sibling');
        const dep = resolve('node_modules', 'vitest', 'vitest.mjs');
        const realDep = require('node:fs').realpathSync(dep);
        if (has('net') || has('child') || has('fs.read', outside) ||
            has('fs.write', outside) || has('fs.write', dep) || has('fs.write', realDep) ||
            has('fs.write', process.env.SHIZHI_CASE_DIR) ||
            has('fs.write', process.cwd()) || !has('fs.write', process.env.TMPDIR) ||
            !has('fs.read', realDep) || !has('fs.read', process.cwd())) {
          throw new Error('Unexpected page check permissions');
        }
        """,
        vitest=True,
    )
    check(
        "Vitest",
        "node_modules/vitest/vitest.mjs",
        "run",
        "--configLoader=native",
        "--no-fsModuleCache",
        "--no-cache",
        "--pool=threads",
        "--maxWorkers=2",
        *tests,
        vitest=True,
    )
    if full:
        check("TypeScript", "node_modules/typescript/bin/tsc", "--noEmit")
        check("ESLint", "node_modules/eslint/bin/eslint.js", ".", "--max-warnings=0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=GROUPS)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    if args.full and args.group:
        parser.error("--full and --group cannot be combined")
    parent = "/private/tmp" if sys.platform == "darwin" else None
    with tempfile.TemporaryDirectory(dir=parent, prefix="shizhi-pages-") as tmp:
        try:
            run(Path(tmp).resolve(), [args.group] if args.group else GROUPS, args.full)
        except subprocess.CalledProcessError as error:
            return error.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
