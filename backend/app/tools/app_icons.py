"""Render the Mac's Finder icons, never open apps or accept file paths from the web view."""

import base64
import binascii
import json
import subprocess
import sys
from pathlib import Path

# AppKit only. This is a fixed, non-interactive script, not an Apple event to another application.
# Re-render into a transparent 80x80 bitmap, dropping the original file's metadata and other sizes.
RENDER = r"""
ObjC.import("AppKit");
function png(image) {
  const size = 80;
  const rep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(null,size,size,8,4,true,false,$.NSDeviceRGBColorSpace,0,0);
  const context = $.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep);
  $.NSGraphicsContext.saveGraphicsState;
  try {
    $.NSGraphicsContext.setCurrentContext(context);
    context.imageInterpolation = $.NSImageInterpolationHigh;
    image.drawInRectFromRectOperationFraction($.NSMakeRect(0,0,size,size), $.NSZeroRect, $.NSCompositingOperationCopy, 1);
  } finally {
    $.NSGraphicsContext.restoreGraphicsState;
  }
  const data = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $({}));
  return ObjC.unwrap(data.base64EncodedStringWithOptions(0));
}
function run(paths) {
  const ws = $.NSWorkspace.sharedWorkspace;
  let fallback = "";
  try { fallback = png(ws.iconForFileType("app")); } catch (_) {}
  return JSON.stringify(paths.map(path => {
    try {
      const icon = png(ws.iconForFile(path));
      return icon !== fallback && icon.length <= 45000 ? icon : "";
    } catch (_) {
      return "";
    }
  }));
}
"""
MAX_ENCODED = 45_000
HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00P\x00\x00\x00P\x08\x06"
END = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"


def validated(value):
    """Allow only the small PNG representation returned by the native icon renderer."""
    if not isinstance(value, str) or not 100 <= len(value) <= MAX_ENCODED:
        return None
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        return None
    if data.startswith(HEADER) and data.endswith(END) and b"IDAT" in data:
        return value
    return None


def eligible(path: Path):
    return (
        path.is_absolute()
        and path.suffix == ".app"
        and ".." not in path.parts
        and not any(p.is_symlink() for p in (path, *path.parents))
        and path.is_dir()
    )


def read(bundles):
    if sys.platform != "darwin" or not bundles or len(bundles) > 128:
        return {}
    try:
        entries = [(k, p) for k, p in bundles.items() if eligible(p)]
        if not entries:
            return {}
        # No shell, URL, environment expansion, Apple Events or interpolation into script code.
        result = subprocess.run(
            [
                "/usr/bin/osascript",
                "-l",
                "JavaScript",
                "-e",
                RENDER,
                "--",
                *[str(p) for _, p in entries],
            ],
            check=True,
            cwd="/",
            timeout=4,
            env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        if len(result.stdout) > (MAX_ENCODED + 5) * len(entries) + 4:
            return {}
        images = json.loads(result.stdout)
        if not isinstance(images, list) or len(images) != len(entries):
            return {}
        return {
            key: icon
            for (key, _), encoded in zip(entries, images, strict=True)
            if (icon := validated(encoded))
        }
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        return {}
