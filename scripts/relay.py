"""Opt-in trial transport. Only a pre-bound loopback read listener may be forwarded."""

import os
import re
import selectors
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

PROVIDERS = ("localhost.run", "free.pinggy.io")
TRIAL_SECONDS = 3600


class Unavailable(RuntimeError):
    pass


def transport_command(host, port):
    if host not in PROVIDERS or not 1024 <= port <= 65535 or port == 8421:
        raise ValueError("Invalid trial endpoint")
    first = host == PROVIDERS[0]
    # Ignore local SSH config, user identity files, environment and agent. Only anonymous service.
    options = [
        "BatchMode=yes",
        "PasswordAuthentication=no",
        "KbdInteractiveAuthentication=no",
        "PubkeyAuthentication=no",
        "IdentityAgent=none",
        "IdentitiesOnly=yes",
        "IdentityFile=none",
        "ForwardAgent=no",
        "ForwardX11=no",
        "RequestTTY=no",
        "ConnectTimeout=12",
        "ServerAliveInterval=20",
        "ServerAliveCountMax=2",
        "ConnectionAttempts=1",
        "ExitOnForwardFailure=yes",
        "StrictHostKeyChecking=yes",
        "UpdateHostKeys=no",
        "CheckHostIP=no",
        "UserKnownHostsFile=/dev/null",
        "GlobalKnownHostsFile=/dev/null",
        "HostKeyAlgorithms="
        + ("ssh-ed25519," if first else "")
        + "rsa-sha2-512,rsa-sha2-256",
        "KnownHostsCommand=/usr/bin/python3 -I ./relay_trust.py %I %H %t %K",
    ]
    return [
        "/usr/bin/ssh",
        "-F",
        "/dev/null",
        "-T",
        "-n",
        *(arg for value in options for arg in ("-o", value)),
        "-p",
        "22" if first else "443",
        "-R",
        f"{80 if first else 0}:127.0.0.1:{port}",
        "nokey@localhost.run" if first else "shizhi@free.pinggy.io",
        *(["--", "--output", "json"] if first else []),
    ]


def public_origin(host, output):
    if host not in PROVIDERS:
        raise ValueError("Invalid test transport")
    # Only accept a single label on a provider-owned tunnel suffix, never an arbitrary URL
    # from a banner. Use HTTPS. Do not log or persist the provider's output.
    suffixes = (
        ("lhr.life", "lhr.rocks", "lhr.domains", "localhost.run")
        if host == PROVIDERS[0]
        else (
            "a.pinggy.link",
            "free.pinggy.link",
            "free.pinggy.net",
            "run.pinggy-free.link",
            "a.pinggy-free.link",
            "pinggy.link",
            "pinggy-free.link",
        )
    )
    for suffix in suffixes:
        match = re.search(
            r"(?<![a-z0-9.-])([a-z0-9][a-z0-9-]{4,62}\."
            + re.escape(suffix)
            + r")(?![a-z0-9.:-])",
            output,
        )
        if match and match[1].split(".")[0] not in {
            "admin",
            "support",
            "dashboard",
            "status",
            "docs",
        }:
            return "https://" + match[1]
    return None


def find_origin(process, host, deadline):
    buffer = b""
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while time.monotonic() < deadline and len(buffer) < 32768:
            if not selector.select(0.2):
                if process.poll() is not None:
                    break
                continue
            part = os.read(process.stdout.fileno(), 4096)
            if not part:
                break
            buffer += part
            origin = public_origin(host, buffer.decode("utf-8", "ignore"))
            if origin:
                return origin
    # No private details or raw connection output in error reports.
    raw = buffer.lower()
    if b"host key verification failed" in raw:
        raise Unavailable("服务端身份未能核实")
    if b"permission denied" in raw:
        raise Unavailable("不接受匿名会话")
    if b"could not resolve" in raw or b"nodename nor servname" in raw:
        raise Unavailable("域名无法解析")
    if b"refused" in raw or b"timed out" in raw or b"closed" in raw or b"reset" in raw:
        raise Unavailable("连接被拒绝、中断或超时")
    raise Unavailable("未获得有效临时地址")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


@contextmanager
def transport(host, sock, until):
    address, port = sock.getsockname()
    if (
        address != "127.0.0.1"
        or until <= time.time()
        or until > time.time() + TRIAL_SECONDS
    ):
        raise ValueError("Only a bounded loopback trial may be opened")
    command = transport_command(host, port)
    with subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"},
        cwd=Path(__file__).resolve().parent,
        close_fds=True,
    ) as process:
        timer = threading.Timer(max(0, until - time.time() - 5), stop, args=(process,))
        timer.daemon = True
        timer.start()
        try:
            origin = find_origin(
                process, host, time.monotonic() + min(20, max(0, until - time.time()))
            )
            yield origin, process
        finally:
            timer.cancel()
            stop(process)


def check_external(origin, process):
    """Fetch only the fictional reader's static entry, never a code, phone key or dashboard."""
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=6) as client:
        for _ in range(3):
            if process.poll() is not None:
                raise Unavailable("中继会话提前结束")
            try:
                response = client.get(origin + "/")
                if response.status_code == 200 and "拾知 · 手机阅读" in response.text:
                    return
                if response.status_code == 200 and "pinggy" in response.text.lower():
                    # Free services can present a user-facing interstitial. This isn't a pass.
                    raise Unavailable("中继返回提示页，无法确认阅读页")
                if response.status_code == 403:
                    raise Unavailable("中继未提供可核对的安全来源")
            except httpx.HTTPError:
                pass
            time.sleep(0.6)
    raise Unavailable("未通过外部 HTTPS 阅读页连通检查")
