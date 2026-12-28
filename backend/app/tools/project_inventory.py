"""Read bounded metadata from the authorized JSON document, never from a chat or disk path."""

import re

from app.services.research import normalized
from app.tools.documents import private_text

# Only a direct declaration of non-empty source in this specific folder counts.
# A PRD, package manifest, directory name or code excerpt in chat cannot substitute.
SOURCE = frozenset(
    "py js jsx ts tsx mjs cjs vue svelte go rs swift java kt kts c h cpp cc hpp cs m mm "
    "rb php dart lua sh bash zsh scala ex exs clj r jl sql zig".split()
)
EXCLUDED = frozenset(
    "node_modules vendor dist build target out venv __pycache__ coverage generated".split()
)
CONTAINER = re.compile(r"workshop|idea.?to.?launch|工坊|开发容器", re.I)


def _own_source(item, folder):
    if not isinstance(item, dict) or item.keys() != {"kind", "path", "bytes"}:
        return False
    if item["kind"] != "source":
        return False
    size, path = item.get("bytes"), item.get("path")
    if type(size) is not int or size <= 0 or not isinstance(path, str) or len(path) > 512:
        return False
    parts = path.split("/")
    if len(parts) < 2 or parts[0] != folder:
        return False
    if any(
        not re.fullmatch(r"[\w-][\w .-]*", part) or normalized(part) in EXCLUDED for part in parts[1:]
    ):
        return False
    filename = parts[-1].casefold()
    return (
        filename.rpartition(".")[2] in SOURCE
        and "." in filename
        and not filename.endswith((".d.ts", ".min.js"))
    )


def project_folders(inventory):
    """Return display names only. File names, code and arbitrary metadata never reach storage."""
    if not isinstance(inventory, list) or len(inventory) > 100:
        return ()
    found = {}
    for item in inventory:
        if not isinstance(item, dict) or item.keys() != {"folder", "files"}:
            continue
        folder, files = item.get("folder"), item.get("files")
        if (
            not isinstance(folder, str)
            or not re.fullmatch(r"[\w-][\w .()（）+-]{0,99}", folder)
            or folder != folder.strip()
            or normalized(folder) in EXCLUDED
            or CONTAINER.search(normalized(folder))
            or private_text(folder)
            or not isinstance(files, list)
            or len(files) > 2000
        ):
            continue
        if any(_own_source(file, folder) for file in files):
            found.setdefault(normalized(folder), folder)
    return tuple(found.values())
