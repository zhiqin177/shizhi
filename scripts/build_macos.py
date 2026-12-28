"""Build the menu-bar entry from the checked-in source and the product's own SVG."""

import os
import platform
import plistlib
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "拾知.app"
ID = "local.shizhi.launcher"
EXE = "Contents/MacOS/Shizhi"
FILES = {
    EXE,
    "Contents/Info.plist",
    "Contents/Resources/Shizhi.icns",
    "Contents/_CodeSignature/CodeResources",
}


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True, timeout=90, stdout=subprocess.DEVNULL)


def validate(target):
    if (
        target.is_symlink()
        or not target.is_dir()
        or any(p.is_symlink() for p in target.rglob("*"))
    ):
        raise RuntimeError("应用目录异常，保留原文件。")
    if {
        p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()
    } != FILES:
        raise RuntimeError("应用中有其他文件，请先核对。")
    info = plistlib.loads((target / "Contents/Info.plist").read_bytes())
    if info["CFBundleIdentifier"] != ID or not os.access(target / EXE, os.X_OK):
        raise RuntimeError("应用标识或权限不正确，请核对。")
    run("/usr/bin/codesign", "--verify", "--strict", target)


def build():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise SystemExit("请在 Apple 芯片的 Mac 上构建。")
    dest = ROOT / NAME
    if dest.exists() or dest.is_symlink():
        validate(dest)
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        tmp = Path(folder)
        app = tmp / NAME
        (app / EXE).parent.mkdir(parents=True)
        resources = app / "Contents/Resources"
        resources.mkdir()
        info = {
            "CFBundleDevelopmentRegion": "zh_CN",
            "CFBundleIdentifier": ID,
            "CFBundleName": "拾知",
            "CFBundleDisplayName": "拾知",
            "CFBundlePackageType": "APPL",
            "CFBundleVersion": "307",
            "CFBundleShortVersionString": "3.7",
            "CFBundleExecutable": "Shizhi",
            "CFBundleIconFile": "Shizhi",
            "LSMinimumSystemVersion": "13.0",
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
        }
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        run(
            "/usr/bin/clang",
            "-Os",
            "-Werror",
            "-fobjc-arc",
            "-fblocks",
            "-framework",
            "AppKit",
            "-mmacosx-version-min=13.0",
            "-arch",
            "arm64",
            "scripts/MacLauncher.m",
            "-o",
            app / EXE,
        )
        icons = tmp / "Shizhi.iconset"
        icons.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                pixels = str(size * scale)
                target = icons / (
                    f"icon_{size}x{size}" + ("@2x" if scale == 2 else "") + ".png"
                )
                run(
                    "/usr/bin/sips",
                    "-s",
                    "format",
                    "png",
                    "-z",
                    pixels,
                    pixels,
                    ROOT / "frontend/public/icon.svg",
                    "--out",
                    target,
                )
        run("/usr/bin/iconutil", "-c", "icns", icons, "-o", resources / "Shizhi.icns")
        run("/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", app)
        validate(app)
        old = tmp / "prior.app"
        if dest.exists():
            dest.rename(old)
        try:
            app.rename(dest)
        except OSError:
            if old.exists():
                old.rename(dest)
            raise
    print("拾知.app 已构建，应用文件、权限和本机签名已核对。")


if __name__ == "__main__":
    build()
