"""Pure message preparation and injected test doubles for offline transport tests."""

import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.tools import accounts as dispatch_guards
from app.tools import providers


def unavailable(*args, **kwargs):
    raise RuntimeError(
        "External account and provider access is disabled for test fixtures"
    )


accounts = SimpleNamespace(
    probe=unavailable,
    guard_dispatch=dispatch_guards.guard_dispatch,
    check_dispatch=dispatch_guards.check_dispatch,
)
_live = (providers.chatgpt, providers.probe, providers.client, providers.executable)


def dispatch(*args, **kwargs):
    # A fake generator OR a completely isolated CLI driver is required. The
    # latter exercises real schema validation and parsing without network access.
    if providers.chatgpt is _live[0] and (
        providers.probe is _live[1]
        or providers.client is _live[2]
        or providers.executable is _live[3]
    ):
        unavailable()
    return providers.chatgpt(*args, **kwargs)


def application():
    root = Path(__file__).resolve().parents[1]
    files = {}
    for path in (root / "backend/app").rglob("*.py"):
        if path.resolve() != path:
            raise RuntimeError("Unexpected source symlink")
        files[str(path.relative_to(root))] = sha256(path.read_bytes()).hexdigest()
    rows = "".join(f"{name} {value}\n" for name, value in sorted(files.items()))
    return sha256(rows.encode()).hexdigest()
