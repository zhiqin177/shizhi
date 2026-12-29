"""Isolated, pre-server fixture setup only. The product never imports this module."""

import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import BACKEND
from app.tools import project_folder


@contextmanager
def fictional_folder(data):
    if Path(data).resolve() == (BACKEND.parent / "data").resolve():
        raise RuntimeError("虚构项目只能在隔离实例创建。")
    with tempfile.TemporaryDirectory(prefix="shizhi-fictional-project-") as temp:
        root = Path(temp).resolve()
        (root / "main.py").write_text(
            "def example():\n    return 1\n", encoding="utf-8"
        )
        (root / "view.py").write_text("def render(): return 1", encoding="utf-8")
        yield str(root)


@contextmanager
def fictional_picker(client):
    # Substitute the OS dialog only, during one in-process fixture request.
    # All directory, metadata, version and authorization checks remain real.
    with (
        fictional_folder(client.app.state.config.paths.data) as directory,
        patch.object(project_folder, "select_folder", return_value=directory),
    ):
        yield


def fictional_observation(db):
    data = Path(db.get_bind().url.database).parent
    with fictional_folder(data) as directory:
        return project_folder.inspect_selected(directory, data)
