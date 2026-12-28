"""Producer for this checkout only. The recognition service never accepts a directory from HTTP."""

import sys
from pathlib import Path

# Resolve the sibling backend even when this is the first script imported.
_BACKEND = str(Path(__file__).resolve().parents[1] / "backend")
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

from app.core.config import BACKEND
from app.schemas.workspace import Capture, Scope
from app.services.research import digest
from app.tools.documents import ReadIssue, read_bytes, text_bytes
from app.tools.workspace import local_activity, parse_facts, safe_line

# An explicit three-file handoff, never recursive. This is not the general-purpose document reader.
FILES = {"项目状态.md": 512 * 1024, "流程状态.txt": 4096, "流程历史.txt": 256 * 1024}


class CurrentProduct:
    def __init__(self):
        self.product = BACKEND.parent
        self.root = self.product.parent.parent
        if (
            self.product.parent.name != "projects"
            or not (self.root / "kit.sh").is_file()
        ):
            raise RuntimeError("请从当前产品的开发目录启动项目核对。")
        self.scope = Scope(
            mode="current",
            name=safe_line(self.product.name),
            workspace=digest("kit-checkout", str(self.root)),
            product=digest(
                "kit-product", self.product.relative_to(self.root).as_posix()
            ),
        )

    def __call__(self):
        docs = self.product / "docs"
        selected = tuple(docs / name for name in FILES)
        before = signatures(selected)
        summary, flow = (text_bytes(read_bytes(p, FILES[p.name])) for p in selected[:2])
        history_file = selected[2]
        try:
            history = text_bytes(read_bytes(history_file, FILES[history_file.name]))
        except ReadIssue as exc:
            # A present, checked, zero-byte history has no acceptance events.
            if exc.code != "empty":
                raise
            history = ""
        facts = parse_facts(
            self.scope.name,
            summary,
            flow,
            history,
            modified=before[0][2] // 1000000,
            handoff_limit=32768,
        )
        activity = local_activity(self.root, self.product)
        if before != signatures(selected):
            raise ReadIssue("changed")
        return Capture(scope=self.scope, facts=facts, activity=activity)


def signatures(paths: tuple[Path, ...]):
    try:
        return [
            (m.st_dev, m.st_ino, m.st_mtime_ns, m.st_size)
            for m in (path.stat(follow_symlinks=False) for path in paths)
        ]
    except OSError:
        raise ReadIssue("unreadable") from None
