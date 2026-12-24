"""Producer for this checkout only. The recognition service never accepts a directory from HTTP."""

import re
from pathlib import Path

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
        if self.product.parent.name != "projects" or not (self.root / "kit.sh").is_file():
            raise RuntimeError("请从当前产品的开发目录启动项目核对。")
        self.scope = Scope(
            mode="current",
            name=safe_line(self.product.name),
            workspace=digest("kit-checkout", str(self.root)),
            product=digest("kit-product", self.product.relative_to(self.root).as_posix()),
        )

    def __call__(self):
        docs = self.product / "docs"
        selected = tuple(docs / name for name in FILES)
        before = signatures(selected)
        summary, flow, history = (text_bytes(read_bytes(p, FILES[p.name])) for p in selected)
        # Ignore the decision ledger and historical body even for a document with many snapshots.
        section = re.split(
            r"(?m)^##[ \t]+(?!当前阶段|当前进度|当前状态|项目进展)", summary, maxsplit=1
        )[0]
        if len(section) > 32768:
            raise ReadIssue("too_large")
        facts = parse_facts(self.scope.name, section, flow, history, modified=before[0][2] // 1000000)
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
