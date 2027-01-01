"""Bounded speech endpoints. Never follow a result URL, use a proxy, or retry a charge."""

import asyncio
import base64
import json

import httpx

from app.core.errors import AppError
from app.tools import providers
from app.tools.accounts import check_dispatch

MAX_PCM = 24_000 * 2 * 100
BEIJING = "https://dashscope.aliyuncs.com/compatible-mode/v1"
SYNTHESIS = "/api/v1/services/aigc/multimodal-generation/generation"


def invalid():
    return providers.ProviderError("invalid_response")


def pcm(raw: bytes) -> bytes:
    # Only the negotiated 24 kHz signed little-endian PCM stream, never an
    # arbitrary container or an error payload sent with the wrong media type.
    if (
        not 4800 <= len(raw) <= MAX_PCM
        or len(raw) % 2
        or not any(raw)
        or raw == raw[:2] * (len(raw) // 2)
        or raw.startswith((b"RIFF", b"OggS", b"ID3", b"fLaC"))
        or raw.lstrip().startswith((b'{"', b"<html", b"<!DOCTYPE", b"data:"))
    ):
        raise invalid()
    return raw


def dashscope_audio(raw: bytes) -> bytes:
    try:
        return _events(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise invalid() from None


def _events(raw: bytes) -> bytes:
    # Model Studio supplies the PCM in SSE output.audio.data and, separately,
    # a signed URL in the final event. The latter must never leave this scope.
    audio = bytearray()
    done = False
    request_id = None
    count = 0
    for line in raw.splitlines():
        if line.startswith(b"event:") and line[6:].strip() in (b"error", b"failed"):
            raise invalid()
        if not line or line.startswith((b":", b"event:", b"id:", b"retry:")):
            continue
        if not line.startswith(b"data:") or done or count >= 4096:
            raise invalid()
        frame = json.loads(line[5:])
        count += 1
        if (
            not isinstance(frame, dict)
            or frame.get("code")
            or frame.get("error")
            or frame.get("status_code", 200) != 200
        ):
            raise invalid()
        if frame.get("request_id"):
            if not isinstance(frame["request_id"], str) or (
                request_id and frame["request_id"] != request_id
            ):
                raise invalid()
            request_id = frame["request_id"]
        output = frame.get("output")
        if not isinstance(output, dict) or not isinstance(output.get("audio"), dict):
            raise invalid()
        chunk = output["audio"].get("data")
        done = output.get("finish_reason") == "stop"
        if done:
            if chunk not in (None, ""):
                raise invalid()
            continue
        if output.get("finish_reason") not in (None, "null") or not isinstance(chunk, str) or not chunk:
            raise invalid()
        decoded = base64.b64decode(chunk, validate=True)
        if len(audio) + len(decoded) > MAX_PCM or base64.b64encode(decoded).decode("ascii") != chunk:
            raise invalid()
        audio.extend(decoded)
    if not done:
        raise invalid()
    return pcm(bytes(audio))


async def _send(cfg, *, action: str, **body):
    timeout = min(cfg.timeout, 45)
    stream = action == "bailian"
    speech = action in {"bailian", "speech"}
    cap = 8_000_000 if stream else MAX_PCM if speech else 262_144
    async with asyncio.timeout(timeout):
        url, authority, host = await providers.composer_address(cfg.public.base_url)
        if not url.endswith("/chat/completions"):
            raise invalid()
        base = url.removesuffix("/chat/completions")
        if stream:
            if (
                cfg.public.base_url != BEIJING
                or authority != "dashscope.aliyuncs.com"
                or host != authority
            ):
                raise providers.ProviderError("unsafe_address")
            endpoint = base.removesuffix("/compatible-mode/v1") + SYNTHESIS
        else:
            endpoint = base + "/audio/" + action
        headers = {
            "Host": authority,
            "Authorization": f"Bearer {cfg.api_key}",
            "Accept-Encoding": "identity",
        }
        if stream:
            headers["X-DashScope-SSE"] = "enable"
        async with httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=min(timeout, 8)),
        ) as client:
            check_dispatch()
            async with client.stream(
                "POST", endpoint, headers=headers, extensions={"sni_hostname": host}, **body
            ) as response:
                if response.is_redirect:
                    raise invalid()
                if response.status_code != 200:
                    if (
                        response.status_code == 404
                        and cfg.public.base_url == "https://ark.cn-beijing.volces.com/api/v3"
                        and response.headers.get("content-encoding", "identity").lower() == "identity"
                    ):
                        await providers.classify_ark_error(response)
                    raise providers.ProviderError(
                        {401: "auth", 403: "auth", 402: "limit", 429: "limit"}.get(
                            response.status_code, "upstream"
                        )
                    )
                content_type = response.headers.get("content-type", "").split(";")[0].lower().strip()
                media = (
                    {"text/event-stream"}
                    if stream
                    else {"audio/pcm", "audio/raw", "application/octet-stream"}
                    if speech
                    else {"application/json"}
                )
                if (
                    content_type not in media
                    or response.headers.get("content-encoding", "identity").lower() != "identity"
                ):
                    raise invalid()
                raw = bytearray()
                async for block in response.aiter_bytes():
                    if len(raw) + len(block) > cap:
                        raise invalid()
                    raw.extend(block)
    check_dispatch()
    if stream:
        return dashscope_audio(bytes(raw))
    if speech:
        return pcm(bytes(raw))
    payload = json.loads(raw)
    if not isinstance(payload, dict) or "error" in payload or not isinstance(payload.get("text"), str):
        raise invalid()
    return payload["text"]


def send(cfg, *, action: str, **body):
    try:
        return asyncio.run(_send(cfg, action=action, **body))
    except (AppError, providers.ProviderError):
        raise
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise invalid() from None
    except (OSError, TimeoutError, httpx.HTTPError):
        raise providers.ProviderError("unreachable") from None


def speak(service, model, cfg, text):
    if service == "bailian":
        return send(
            cfg,
            action="bailian",
            json={
                "model": model,
                "input": {"text": text, "voice": "Cherry", "language_type": "Chinese"},
            },
        )
    return send(
        cfg,
        action="speech",
        json={"model": model, "input": text, "voice": "alloy", "response_format": "pcm"},
    )


def transcribe(model, cfg, wav):
    return send(
        cfg,
        action="transcriptions",
        files={"file": ("voice.wav", base64.b64decode(wav, validate=True), "audio/wav")},
        data={"model": model, "response_format": "json"},
    )
