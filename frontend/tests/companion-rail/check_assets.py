"""Check the mounted rail in Next's standalone tree and the actual desktop snapshot.

Run with the product's Python on a fresh *integrated* source build. No server
is started. Neither the manifest nor the build is edited. A regular project
build without the rail intentionally fails this extra opt-in check.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

FRONT = Path(__file__).resolve().parents[2]
ART = FRONT / "components/companion-rail/art"
EXPECTED = 24


def dimensions():
    result = {}
    for path in ART.glob("*.svg"):
        root = ElementTree.parse(path).getroot()
        if root.tag != "{http://www.w3.org/2000/svg}svg" or path.is_symlink():
            raise ValueError("图标格式或位置有误")
        result[path.stem] = [int(root.attrib["width"]), int(root.attrib["height"])]
    if len(result) != EXPECTED:
        raise ValueError("请核对伴读图标数量")
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def required_assets():
    """Keep the original 24 on-screen symbol checks separate from menu masks."""
    art = FRONT / "components"
    originals = {digest(ART / f"{name}.svg"): name for name in dimensions()}
    if len(originals) != EXPECTED:
        raise ValueError("图标文件重复")
    sizes = {"file": 18, "quote": 18, "skill": 18, "plus": 22, "send": 21, "down": 14}
    dock = ART / "dock"
    if {f.stem for f in dock.glob("*.svg")} != set(sizes):
        raise ValueError("输入栏图标清单不一致")
    for name, side in sizes.items():
        path = dock / f"{name}.svg"
        svg = ElementTree.parse(path).getroot()
        if (
            path.is_symlink()
            or svg.tag != "{http://www.w3.org/2000/svg}svg"
            or [svg.get(k) for k in ("width", "height")] != [str(side)] * 2
        ):
            raise ValueError("输入栏图标尺寸或位置有误")
        originals[digest(path)] = f"dock/{name}"
    if len(originals) != EXPECTED + len(sizes):
        raise ValueError("输入栏图标重复")
    shared = [
        art / "project-start/art/next.svg",
        art / "settings/art/x.svg",
        art / "settings/art/spark.svg",
        *(art / "reading-access-art").glob("*.svg"),
    ]
    for path in shared:
        if path.is_symlink():
            raise ValueError("共享图标不能是链接")
        originals.setdefault(digest(path), str(path.relative_to(art)))
    # Two identical shared assets are deduplicated by the bundler.
    if len(shared) != 16 or len(originals) != 44:
        raise ValueError("请核对共享图标及合并后的资源清单")
    return originals


def check_bundle(bundle):
    expected = required_assets()
    built = list((bundle / "assets").glob("*.svg"))
    if len(built) != len(expected) or {digest(file) for file in built} != set(expected):
        raise ValueError("伴读构建有图标缺失、重复或与设计源文件不一致")
    return len(expected)


def audit(frontend=FRONT):
    sys.path.insert(0, str(FRONT.parent / "scripts"))
    import local_runtime

    source = required_assets()
    build = frontend / ".next"
    base = build / "standalone"
    static = base / ".next/static"
    index = json.loads((build / "shizhi-runtime.json").read_text())["files"]
    css = "\n".join(c.read_text() for c in static.rglob("*.css"))
    standalone, linked, listed, frozen = set(), set(), set(), set()
    with TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "desktop"
        local_runtime._snapshot(frontend, snapshot)
        for file in static.rglob("*.svg"):
            checksum = digest(file)
            if checksum not in source:
                continue
            name = source[checksum]
            standalone.add(name)
            if file.name not in css:
                continue
            linked.add(name)
            relative = file.relative_to(base)
            if index.get(relative.as_posix()) != checksum:
                continue
            listed.add(name)
            projected = snapshot / relative
            if projected.is_file() and digest(projected) == checksum:
                frozen.add(name)
    return {
        "host_build": "passed",
        "manifest_validation": local_runtime.complete(frontend),
        "original_files": EXPECTED,
        "dock_files": 6,
        "all_distinct_assets": len(source),
        "exact_svg": len(standalone),
        "css_named_assets": len(linked),
        "runtime_index_svg": len(listed),
        "projected_svg": len(frozen),
        "icon_rules": css.count("data-symbol"),
        "missing_from_desktop": sorted(set(source.values()) - frozen),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", type=Path, default=FRONT)
    options = parser.parse_args()
    try:
        result = audit(options.frontend.resolve(strict=True))
    except (OSError, KeyError, ValueError, TypeError, ElementTree.ParseError):
        sys.exit("无法核对构建。请先用带伴读栏的源码构建，核对图标、清单和快照。")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["missing_from_desktop"] or not result["manifest_validation"]:
        sys.exit("桌面副本缺少伴读资源或清单校验失败，请勿以此副本发布。")


if __name__ == "__main__":
    main()
