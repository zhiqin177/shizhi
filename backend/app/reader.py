"""The relay can reach this app only. It has no settings, source, job or management routes."""

import gzip
import re
import time
from collections import deque
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response

from app.core.config import BACKEND
from app.core.web import HEADERS, error, handle_errors
from app.schemas.briefs import Envelope, PairInput, ReaderRequest
from app.schemas.contracts import ErrorBody
from app.services import phones

ASSETS = {"reading.js", "reading.css", "phone.js", "mark.svg"}
READER = BACKEND.parent / "frontend" / ".next" / "reader"
READER_ASSETS = {"reader.js", "reader.css"}
RESPONSES = {
    code: {"model": ErrorBody} for code in (400, 401, 403, 404, 405, 409, 413, 415, 422, 429, 500, 503)
}


def accepts_gzip(value: str) -> bool:
    for part in value.lower().split(","):
        item = re.fullmatch(r"gzip(?:\s*;\s*q\s*=\s*(0(?:\.\d{0,3})?|1(?:\.0{0,3})?))?", part.strip())
        if item:
            return item[1] is None or float(item[1]) > 0
    return False


def published_files(root):
    """Pin one public UI build for this process. Never compress or retain API payloads."""
    result = {}
    for name, mime in (
        ("index.html", "text/html"),
        ("reader.js", "text/javascript"),
        ("reader.css", "text/css"),
    ):
        file = root / name if name == "index.html" else root / "assets" / name
        if (
            file.is_symlink()
            or file.parent.is_symlink()
            or not file.is_file()
            or not 0 < file.stat().st_size <= 4 * 1024 * 1024
        ):
            raise RuntimeError("尚未构建完整的独立阅读页。")
        raw = file.read_bytes()
        encoded = gzip.compress(raw, compresslevel=6, mtime=0)
        result[name] = mime, raw, encoded if len(encoded) < len(raw) else None
    return result


def reader_app(db, endpoint, clock, *, formal=False):
    # Deliberately avoid serving the build directory or any desktop static resources.
    root = READER if formal else BACKEND / "static"
    assets = root / "assets" if formal else root
    names = READER_ASSETS if formal else ASSETS
    index_file = root / ("index.html" if formal else "phone.html")
    published = published_files(root) if formal else {}

    def public_file(name, request):
        mime, original, compressed = published[name]
        headers = {"Vary": "Accept-Encoding"}
        body = original
        if compressed and accepts_gzip(request.headers.get("accept-encoding", "")):
            body = compressed
            headers["Content-Encoding"] = "gzip"
        return Response(body, media_type=mime, headers=headers)

    origin = endpoint.origin
    address = urlsplit(origin)
    remote = endpoint.mode in ("relay", "trusted")
    if (
        address.scheme != ("https" if remote else "http")
        or (not remote and address.hostname not in {"localhost", "127.0.0.1"})
        or address.username
        or address.password
        or origin != f"{address.scheme}://{address.netloc}"
        or not address.hostname
    ):
        raise ValueError("无效的阅读地址。")
    instance = FastAPI(
        title="拾知 · 只读", docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False
    )
    handle_errors(instance)
    recent = {"pair": deque(), "read": deque()}

    @instance.middleware("http")
    async def guard(request: Request, call_next):
        headers = request.headers
        host_ok = headers.getlist("host") == [address.netloc]
        if remote and headers.getlist("x-forwarded-host") == [address.netloc]:
            host_ok = host_ok or bool(
                re.fullmatch(r"(?:127\.0\.0\.1|localhost):[0-9]{1,5}", headers.get("host", ""))
            )
        if (
            not request.client
            or request.client.host not in ("127.0.0.1", "::1")
            or not host_ok
            or request.url.query
        ):
            return error(403, "wrong_reader", "请用电脑上的二维码打开阅读页。")
        if remote and headers.getlist("x-forwarded-proto") != ["https"]:
            return error(403, "https_required", "请从安全的阅读地址进入。")
        if request.method == "POST":
            if (
                headers.getlist("origin") != [origin]
                or headers.get("sec-fetch-site", "same-origin") != "same-origin"
                or headers.getlist("x-shizhi-action") != ["1"]
            ):
                return error(403, "wrong_origin", "请直接通过拾知阅读页操作。")
            if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                return error(415, "json_only", "请求格式无效。")
            size = headers.get("content-length", "")
            if (
                "transfer-encoding" in headers
                or not re.fullmatch("[0-9]{1,4}", size)
                or int(size) > 1536
                or len(headers.getlist("content-length")) != 1
            ):
                return error(413, "invalid_size", "请求太长或长度不明。")
            pairing = request.url.path == "/api/v1/pair"
            calls = recent["pair" if pairing else "read"]
            current = time.monotonic()
            while calls and calls[0] < current - 60:
                calls.popleft()
            if len(calls) >= (15 if pairing else 240):
                return error(429, "slow_down", "操作较频繁，请一分钟后再试。")
            calls.append(current)
        elif request.method != "GET":
            return error(405, "read_only", "手机只提供阅读和设备配对。")
        try:
            response = await call_next(request)
        except Exception:
            return error(500, "reader_failed", "本次读取失败，请稍后重试。")
        response.headers.update(HEADERS)
        # Only the production, first-party reader document may ask the browser.
        # Pairing, APIs, static files and old readers keep the denial policy.
        voice_page = (
            formal
            and request.method == "GET"
            and request.url.path == "/"
            and response.status_code == 200
        )
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(self), geolocation=(), on-device-speech-recognition=(self)"
            if voice_page
            else "camera=(), microphone=(), geolocation=()"
        )
        return response

    @instance.get("/")
    def index(request: Request):
        if formal:
            return public_file("index.html", request)
        return FileResponse(index_file, media_type="text/html")

    @instance.get("/assets/{name}")
    def asset(name: str, request: Request):
        if name not in names:
            return error(404, "not_found", "找不到这个资源。")
        if formal:
            return public_file(name, request)
        return FileResponse(assets / name)

    @instance.post("/api/v1/pair", responses=RESPONSES)
    def claim(data: PairInput) -> Envelope:
        return phones.begin(db, endpoint, data)

    @instance.post("/api/v1/reading", responses=RESPONSES)
    def get_reading(data: ReaderRequest, request: Request) -> Envelope:
        # Optional only. Legacy servers ignore this header, and existing clients
        # still receive exactly {"paired": true} in their authenticated reply.
        advertise = request.headers.getlist("x-shizhi-reader-features") == ["1"]
        news_format = advertise and request.headers.getlist("x-shizhi-reader-news") == ["1"]
        # Only negotiates how an obsolete response is rejected. This hint
        # never chooses a projection or authorizes a device or operation.
        refresh = request.headers.getlist("x-shizhi-reader-refresh") == ["1"]
        return phones.reader_request(
            db, endpoint, data, clock, advertise=advertise, news_format=news_format, refresh=refresh
        )

    return instance
