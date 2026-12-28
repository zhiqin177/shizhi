"""Mac-only desktop launching. No network endpoint can request an open or a new sign-in."""

import fcntl
import os
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from local_runtime import LaunchError

# Use the user's HTTP browser, even if .html is normally opened in a text editor.
DEFAULT_BROWSER = """
ObjC.import('AppKit');
const link = $.NSURL.URLWithString('http://127.0.0.1/');
ObjC.unwrap($.NSWorkspace.sharedWorkspace.URLForApplicationToOpenURL(link).path)
"""


def show_page(file):
    if sys.platform != "darwin":
        return False
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", DEFAULT_BROWSER],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=4,
            stdin=subprocess.DEVNULL,
            text=True,
        )
        app = Path(result.stdout.strip())
        if not app.is_absolute() or app.suffix != ".app" or not app.is_dir():
            return False
        subprocess.run(
            ["/usr/bin/open", "-a", str(app), str(file)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=6,
            check=True,
        )
        return True
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


@contextmanager
def instance(paths):
    """Use a per-library file lock, never a PID or an HTTP request to a pre-existing listener.

    The byte simply asks the lock owner to open its own default browser. It carries no credential,
    network target, URL or command, and repeated requests collapse into a single signal.
    """
    root = paths.data
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        root.is_symlink()
        or root.stat().st_uid != os.getuid()
        or root.stat().st_mode & 0o022
    ):
        raise LaunchError("请从自己的本机拾知文件夹启动。")
    fd = os.open(
        root / ".desktop-active",
        os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
        0o600,
    )
    try:
        meta = os.fstat(fd)
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_uid != os.getuid()
            or meta.st_nlink != 1
            or meta.st_mode & 0o077
        ):
            raise LaunchError("本机启动目录不可用，请核对目录权限。")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.pwrite(fd, b"O", 0)
            yield None
            return
        os.ftruncate(fd, 0)

        def requested():
            if os.pread(fd, 1, 0) == b"O":
                os.ftruncate(fd, 0)
                return True
            return False

        yield requested
    finally:
        os.close(fd)
