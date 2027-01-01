"""Bounded, single-dispatch vision and relevance calls on explicitly approved inputs."""

import asyncio
import base64
import json
import math
import secrets
import struct
import zlib
from dataclasses import replace
from urllib.parse import urlsplit

import httpx

from app.schemas.contracts import Usage
from app.tools import providers
from app.tools.accounts import check_dispatch
from app.tools.documents import private_text, protect_credentials

_BAILIAN = "https://dashscope.aliyuncs.com/compatible-mode/v1"
_ARK = "https://ark.cn-beijing.volces.com/api/v3"
_ALI_RANK = "/api/v1/services/rerank/text-rerank/text-rerank"


def _invalid():
    return providers.ProviderError("invalid_response")


def vision(cfg, png: bytes, prompt: str) -> str:
    if not 0 < len(png) <= 2 * 1024 * 1024 or not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise _invalid()
    image = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    body = {
        "model": cfg.public.model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        "max_tokens": min(1024, cfg.max_tokens),
        "stream": False,
    }
    with protect_credentials(cfg):
        if private_text(prompt):
            raise _invalid()
        reply = asyncio.run(
            providers._completion(
                body, replace(cfg, timeout=min(cfg.timeout, 70)), Usage(), attempts=1, composer=True
            )
        )
        if (
            not isinstance(reply.text, str)
            or not reply.text.strip()
            or len(reply.text) > 4096
            or private_text(reply.text)
        ):
            raise _invalid()
    return reply.text.strip()


def _request(task, cfg, endpoint, question, texts):
    model = cfg.public.model
    base = endpoint.removesuffix("/chat/completions")
    if task == "retrieval":
        return base + "/embeddings", {
            "model": model,
            "input": [question, *texts],
            "encoding_format": "float",
        }
    if task != "rerank":
        raise providers.ProviderError("unavailable")
    if cfg.public.base_url == _BAILIAN:
        url = urlsplit(endpoint)._replace(path=_ALI_RANK).geturl()
        return url, {
            "model": model,
            "input": {"query": question, "documents": texts},
            "parameters": {"top_n": len(texts), "return_documents": False},
        }
    return base + "/rerank", {
        "model": model,
        "query": question,
        "documents": texts,
        "top_n": len(texts),
    }


async def _post(cfg, task, question, texts):
    async with asyncio.timeout(min(18, cfg.timeout)):
        url, authority, host = await providers.composer_address(cfg.public.base_url)
        url, body = _request(task, cfg, url, question, texts)
        headers = {
            "Host": authority,
            "Authorization": f"Bearer {cfg.api_key}",
            "Accept-Encoding": "identity",
        }
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=16) as http:
            check_dispatch()
            async with http.stream(
                "POST", url, json=body, headers=headers, extensions={"sni_hostname": host}
            ) as response:
                if response.status_code != 200:
                    if response.status_code == 404 and cfg.public.base_url == _ARK:
                        await providers.classify_ark_error(response)
                    raise providers.ProviderError(
                        {401: "auth", 403: "auth", 402: "limit", 429: "limit"}.get(
                            response.status_code, "upstream"
                        )
                    )
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise _invalid()
                raw = bytearray()
                async for block in response.aiter_bytes():
                    if len(raw) + len(block) > 2 * 1024 * 1024:
                        raise _invalid()
                    raw.extend(block)
    check_dispatch()
    try:
        result = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        raise _invalid() from None
    if not isinstance(result, dict) or "error" in result:
        raise _invalid()
    return result


def _number(value):
    if type(value) not in (int, float) or not -1e16 <= value <= 1e16:
        raise _invalid()
    return float(value)


def _index(rows, count):
    if not isinstance(rows, list) or len(rows) != count:
        raise _invalid()
    indexed = {}
    for row in rows:
        i = row.get("index") if isinstance(row, dict) else None
        if type(i) is not int or not 0 <= i < count or i in indexed:
            raise _invalid()
        indexed[i] = row
    return [indexed[i] for i in range(count)]


def _scores(task, result, n):
    if task == "rerank":
        data = result.get("output", result)
        rows = _index(data.get("results") if isinstance(data, dict) else None, n)
        return [_number(row.get("relevance_score")) for row in rows]
    units = []
    for row in _index(result.get("data"), n + 1):
        vec = row.get("embedding")
        if (
            not isinstance(vec, list)
            or not 2 <= len(vec) <= 8192
            or (units and len(vec) != len(units[0]))
        ):
            raise _invalid()
        values = [_number(v) for v in vec]
        scale = math.hypot(*values)
        if not scale:
            raise _invalid()
        units.append([v / scale for v in values])
    return [math.fsum(x * y for x, y in zip(units[0], doc, strict=True)) for doc in units[1:]]


def rank(cfg, task, question, texts):
    """Only return a permutation. Never generate, add, drop or overwrite a quote."""
    if task not in {"retrieval", "rerank"} or not 2 <= len(texts) <= 6:
        raise _invalid()
    with protect_credentials(cfg):
        if any(
            not isinstance(s, str) or not s.strip() or len(s) > 4096 or private_text(s)
            for s in (question, *texts)
        ):
            raise _invalid()
        scores = _scores(task, asyncio.run(_post(cfg, task, question, texts)), len(texts))
    return sorted(range(len(texts)), key=lambda i: -scores[i])


# Only the generated image contains the random digits. A text-only echo
# cannot pass this capability probe. No fonts, screenshot or local file.
_DIGITS = ("75557", "26227", "71747", "71717", "55711", "74717", "74757", "71111", "75757", "75717")


def _sample(digits):
    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload))
        )

    lines = []
    for r in range(-1, 6):
        bits = "0"
        for d in digits:
            bits += (format(int(_DIGITS[int(d)][r]), "03b") if 0 <= r < 5 else "000") + "0"
        lines.append((b"\0" + b"".join((b"\0" if b == "1" else b"\xff") * 12 for b in bits)) * 12)
    header = struct.pack(">IIBBBBB", (1 + 4 * len(digits)) * 12, 84, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"".join(lines)))
        + chunk(b"IEND", b"")
    )


def probe(cfg, task):
    if task == "vision":
        digits = str(100 + secrets.randbelow(900))
        if (
            vision(cfg, _sample(digits), "请只输出图中的三个阿拉伯数字，按从左到右的顺序，不要解释。")
            != digits
        ):
            raise _invalid()
        return
    rank(cfg, task, "虚构样例中的雨具", ["下雨时带一把伞。", "三角形有三条边。"])
