"""Local browser hand-off. Only the Mac launcher can issue a one-use proof.

This is a top-level form navigation, not part of the JSON API or the phone reader.
A regular web request cannot create an entry. The permanent invitation never leaves Python.
"""

import asyncio
import hmac
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.responses import RedirectResponse

from app.core.errors import AppError
from app.core.web import HEADERS, error
from app.repositories import sessions

ENTRY_PATH = "/desktop/enter"
LIFETIME = 60
BODY_BYTES = 49  # "proof=" plus a 32-byte, unpadded base64url value
FORM_TYPE = "application/x-www-form-urlencoded"


def local_address(address):
    if not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", address):
        raise ValueError("本机入口地址无效")
    if not 1 <= int(address.rsplit(":", 1)[1]) <= 65535:
        raise ValueError("本机端口无效")
    return address


class DesktopEntry:
    """One in-process grant, valid only for the active API socket and desktop destination."""

    demo_cookie = "shizhi_demo"

    def __init__(self, api, desktop, *, demo, clock=time.monotonic):
        self.api = local_address(api)
        self.desktop = local_address(desktop)
        if self.api == self.desktop:
            raise ValueError("本机入口必须分开")
        self.demo = demo
        self.clock = clock
        self._lock = threading.Lock()
        self._current = None
        self._temporary = tempfile.TemporaryDirectory(prefix="shizhi-entry-")
        self._dir = Path(self._temporary.name).resolve()
        self._closed = False

    def _discard(self):
        if self._current is not None:
            _, _, _, page = self._current
            self._current = None
            page.unlink(missing_ok=True)

    def opening(self):
        with self._lock:
            return self._current is not None and self.clock() < self._current[0] - LIFETIME + 1.5

    def cancel(self):
        with self._lock:
            self._discard()

    def expire(self):
        with self._lock:
            if self._current is not None and self.clock() >= self._current[0]:
                self._discard()
                return True
            return False

    def close(self):
        with self._lock:
            self._closed = True
            self._discard()
            self._temporary.cleanup()

    def prepare(self, invite):
        """Never pass the proof to a URL, process arguments or a command interpreter."""
        with self._lock:
            if self._closed:
                raise RuntimeError("本机入口已关闭")
            self._discard()
            proof = secrets.token_urlsafe(32)
            nonce = secrets.token_urlsafe(18)
            html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action {self.api} {self.desktop}; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>打开拾知</title>
<style nonce="{nonce}">body{{margin:0;min-height:90vh;display:grid;place-content:center;text-align:center;color:#14564e;background:#fafaf6;font:16px system-ui}}b{{font:600 25px serif}}</style></head>
<body><main><b>拾知</b><p>正在进入本机工作台…</p>
<form action="{self.api}{ENTRY_PATH}" method="post" autocomplete="off">
<input type="hidden" name="proof" value="{proof}">
<noscript><button type="submit">打开拾知</button></noscript></form></main>
<script nonce="{nonce}">if(window.top===window)document.forms[0].submit()</script></body></html>"""
            with tempfile.NamedTemporaryFile(
                dir=self._dir, prefix="打开拾知-", suffix=".html", delete=False
            ) as file:
                os.fchmod(file.fileno(), 0o600)
                file.write(html.encode())
                page = Path(file.name)
            self._current = (self.clock() + LIFETIME, proof.encode("ascii"), invite, page)
            return page

    def _take(self, proof):
        with self._lock:
            if self._current is None or self._closed:
                return None
            deadline, expected, supplied, _ = self._current
            if self.clock() >= deadline:
                self._discard()
                return None
            if not hmac.compare_digest(proof, expected):
                return None
            self._discard()
            return supplied

    def _issue(self, state, proof):
        supplied = self._take(proof)
        if supplied is None:
            return None
        return sessions.login(state.db, supplied, state.config.read().invite)

    async def enter(self, request: Request):
        headers = request.headers
        state = request.app.state
        required = {
            "host": urlsplit(self.api).netloc,
            "origin": "null",
            "sec-fetch-mode": "navigate",
            "sec-fetch-dest": "document",
            "sec-fetch-site": "cross-site",
            "content-type": FORM_TYPE,
            "content-length": str(BODY_BYTES),
        }
        if (
            not request.client
            or request.client.host != "127.0.0.1"
            or request.method != "POST"
            or request.scope.get("raw_path") != ENTRY_PATH.encode()
            or request.scope.get("query_string")
            or state.demonstration != self.demo
            or any(headers.getlist(k) != [v] for k, v in required.items())
            or any(
                k in headers
                for k in ("referer", "transfer-encoding", "content-encoding", "x-forwarded-host")
            )
        ):
            return error(403, "invalid_entry", "请在这台 Mac 上重新双击拾知。")
        body = bytearray()
        try:
            async with asyncio.timeout(3):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > BODY_BYTES:
                        return error(413, "invalid_entry", "本次打开请求无效。")
                    body.extend(chunk)
        except (TimeoutError, ClientDisconnect):
            return error(408, "entry_timeout", "请重新双击拾知。")
        if not re.fullmatch(rb"proof=[a-zA-Z0-9_-]{43}", body):
            return error(400, "invalid_entry", "本次打开请求无效。")
        try:
            token = await run_in_threadpool(self._issue, state, bytes(body[6:]))
        except AppError:
            token = None
        if not token:
            # A real browser reopening a stale local page should see a usable login screen.
            return RedirectResponse(self.desktop + "/login?launch", status_code=303, headers=HEADERS)
        response = RedirectResponse(self.desktop + "/today", status_code=303, headers=HEADERS)
        response.set_cookie(
            self.demo_cookie if self.demo else sessions.COOKIE,
            token,
            max_age=sessions.LIFETIME,
            httponly=True,
            samesite="strict",
            path="/api/v1",
        )
        return response
