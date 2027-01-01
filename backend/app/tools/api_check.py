"""Read only the model identifiers. Reuse the exact same pinned HTTPS connector as generation."""

import asyncio
import json

import httpx

from app.core.config import ALLOWED_MODEL, secret_in
from app.tools import providers
from app.tools.accounts import check_dispatch
from app.tools.documents import private_text, protect_credentials

_MAX_BODY = 4 * 1024 * 1024


def identifiers(body, cfg, previous_key):
    data = json.loads(body)
    raw = data.get("data") if isinstance(data, dict) and "error" not in data else None
    if not isinstance(raw, list) or len(raw) > 4096:
        raise providers.ProviderError("no_directory")
    valid = {}
    with protect_credentials(cfg):
        for item in raw:
            name = item.get("id") if isinstance(item, dict) else None
            if (
                isinstance(name, str)
                and ALLOWED_MODEL.fullmatch(name)
                and not private_text(name)
                and not secret_in(name, previous_key)
            ):
                valid[name] = None
    if not valid:
        raise providers.ProviderError("no_directory")
    return list(valid)


async def directory(cfg):
    async with asyncio.timeout(min(18, cfg.timeout)):
        url, authority, host = await providers.composer_address(cfg.public.base_url)
        headers = {
            "Host": authority,
            "Authorization": f"Bearer {cfg.api_key}",
            "Accept-Encoding": "identity",
        }
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=15) as http:
            check_dispatch()
            async with http.stream(
                "GET",
                url.removesuffix("/chat/completions") + "/models",
                headers=headers,
                extensions={"sni_hostname": host},
            ) as response:
                if response.status_code != 200:
                    raise providers.ProviderError(
                        {
                            401: "auth",
                            403: "auth",
                            402: "limit",
                            429: "limit",
                            404: "no_directory",
                            405: "no_directory",
                        }.get(response.status_code, "upstream")
                    )
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise providers.ProviderError("invalid_response")
                body = bytearray()
                async for block in response.aiter_bytes():
                    if len(body) + len(block) > _MAX_BODY:
                        raise providers.ProviderError("no_directory")
                    body.extend(block)
                return body


async def models(cfg, previous_key):
    return identifiers(await directory(cfg), cfg, previous_key)


async def verify_text(cfg, token, usage):
    reply = await providers._completion(
        {
            "model": cfg.public.model,
            "stream": False,
            "messages": [{"role": "user", "content": "请原样回复以下校验码，只回复校验码：" + token}],
            "max_tokens": min(512, cfg.max_tokens),
        },
        cfg,
        usage,
        attempts=1,
        composer=True,
    )
    if not isinstance(reply.text, str) or reply.text.strip() != token:
        raise providers.ProviderError("invalid_response")
