"""Private, bounded subprocess runner for local language and audio helpers."""

import os
import signal
import subprocess


def run(command: list[str], timeout: int, directory: str, payload: bytes = b"") -> bytes:
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=directory,
        env={"PATH": "/usr/bin:/bin", "HOME": directory, "TMPDIR": directory},
        start_new_session=True,
    ) as child:
        try:
            response, _ = child.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
        if child.returncode or len(response) > 8192:
            raise ValueError("local worker unavailable")
        return response
