"""Single-request model transports. No tool or chat-history API is exposed to the model."""

import asyncio
import ipaddress
import json
import re
import socket
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.core.config import PrivateSettings, normalize_url, public_ip, secret_in
from app.schemas.companion_model import CompanionInput
from app.schemas.contracts import JobView, Material, Model, Provider, Usage
from app.tools.accounts import check_dispatch, harness_request, probe
from app.tools.process import client, executable

PROMPT = (Path(__file__).parents[1] / "services/prompts/summary.v1.txt").read_text("utf-8")
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text", "refs"],
                "properties": {
                    "text": {"type": "string"},
                    "refs": {"type": "array", "items": {"type": "string"}},
                },
            },
        }
    },
}


class ProviderError(Exception):
    """Only a short known code may be surfaced to a user or audit table."""


@dataclass
class Reply:
    text: str
    usage: Usage


@dataclass(frozen=True)
class SubscriptionBatch:
    """No endpoint, credentials, options or chat history can be supplied by a caller."""

    model: str
    materials: list[Material]


class AuthorBatch(Model):
    """Constructed by the skill service only, never accepted from a request."""

    provider: Provider
    model: str
    materials: list[Material]
    instruction: str
    output_schema: dict


class CompanionBatch(Model):
    """A fixed interpretation task. Its materials contain only one question and quotes."""

    provider: Provider
    model: str
    materials: list[CompanionInput]
    instruction: str
    output_schema: dict


class ComposerBatch(CompanionBatch):
    """One visible, user-initiated composer request, never automatic jobs."""


Batch = JobView | SubscriptionBatch | AuthorBatch | CompanionBatch


def messages(job: Batch, instruction: str = PROMPT) -> list[dict]:
    return [
        {"role": "system", "content": instruction},
        {
            "role": "user",
            "content": json.dumps(
                [m.model_dump(mode="json") for m in job.materials],
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        },
    ]


def safe_id(value) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value) and not secret_in(value):
        return value
    return None


async def api_address(base: str) -> tuple[str, str, str]:
    """Validate every DNS answer, then connect only to that checked IP with the original TLS name."""
    parsed = urlsplit(normalize_url(base))
    host = parsed.hostname
    rows = await asyncio.get_running_loop().getaddrinfo(
        host, parsed.port or 443, type=socket.SOCK_STREAM
    )
    addresses = [row[4][0] for row in rows]
    if not addresses or any(not public_ip(ip) for ip in addresses):
        raise ProviderError("unsafe_address")
    ip = next((value for value in addresses if ":" not in value), f"[{addresses[0]}]")
    port = f":{parsed.port}" if parsed.port else ""
    return f"https://{ip}{port}{parsed.path}/chat/completions", parsed.netloc, host


BUILTIN_ENDPOINTS = frozenset(
    (
        "https://aihubmix.com/v1",
        "https://ark.cn-beijing.volces.com/api/v3",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    )
)


async def composer_address(base: str) -> tuple[str, str, str]:
    """Each named connector has one immutable TLS authority and path.

    Generic endpoints always require globally routable DNS. Some macOS network
    extensions resolve even the official service to a synthetic benchmark IP.
    Accept only that single, unmixed mapping for this fixed provider. Pin the
    address and retain verified TLS with the provider's exact SNI and Host.
    """
    if base not in BUILTIN_ENDPOINTS:
        return await api_address(base)
    parsed = urlsplit(base)
    host = parsed.hostname
    rows = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [row[4][0] for row in rows]
    virtual = len(set(addresses)) == 1 and ipaddress.ip_address(addresses[0]) in ipaddress.ip_network(
        "198.18.0.0/15"
    )
    if not addresses or (not virtual and not all(public_ip(ip) for ip in addresses)):
        raise ProviderError("unsafe_address")
    ip = next((value for value in addresses if ":" not in value), f"[{addresses[0]}]")
    return f"https://{ip}{parsed.path}/chat/completions", host, host


async def classify_ark_error(response):
    # An ordinary 404 can mean a wrong URL. Only an explicit provider code is
    # evidence that this account lacks access. Never forward the error body.
    raw = bytearray()
    async for chunk in response.aiter_bytes():
        if len(raw) + len(chunk) > 8192:
            return
        raw.extend(chunk)
    try:
        code = json.loads(raw)["error"]["code"]
    except (ValueError, TypeError, KeyError):
        return
    if code == "ModelNotOpen":
        raise ProviderError("model_denied")


async def compatible(
    job: Batch,
    cfg: PrivateSettings,
    stats: Usage,
    *,
    instruction: str = PROMPT,
) -> Reply:
    data = {
        "model": job.model,
        "messages": messages(job, instruction),
        "max_tokens": cfg.max_tokens,
        "stream": False,
    }
    return await _completion(
        data,
        cfg,
        stats,
        attempts=1 if isinstance(job, CompanionBatch) else 2,
        composer=isinstance(job, ComposerBatch),
    )


async def transcribe_audio(model: str, wav: str, cfg: PrivateSettings, stats: Usage) -> Reply:
    """The caller has already verified the one-shot grant and canonical 16 kHz audio."""
    return await _completion(
        {
            "model": model,
            # This route can finish with reasoning only and an empty transcript.
            # Request direct output only on the specifically verified voice route.
            **(
                {"thinking": {"type": "disabled"}}
                if cfg.public.base_url == "https://aihubmix.com/v1"
                and model == "xiaomi-mimo-v2.6-flash-free"
                else {}
            ),
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_audio", "input_audio": {"data": wav, "format": "wav"}},
                        {"type": "text", "text": "只转写这段音频所说的原话，保留中文标点。不要解释。"},
                    ],
                }
            ],
            "max_tokens": min(1024, cfg.max_tokens),
            "stream": False,
        },
        cfg,
        stats,
        attempts=1,
        composer=True,
    )


async def _completion(data, cfg, stats, *, attempts: int, composer: bool) -> Reply:
    async with asyncio.timeout(cfg.timeout):
        address = (
            composer_address if composer or cfg.public.base_url in BUILTIN_ENDPOINTS else api_address
        )
        endpoint, authority, hostname = await address(cfg.public.base_url)
        headers = {
            "Host": authority,
            "Authorization": f"Bearer {cfg.api_key}",
            "Accept-Encoding": "identity",
        }
        async with httpx.AsyncClient(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(cfg.timeout, connect=min(8, cfg.timeout)),
        ) as http:
            for attempt in range(attempts):
                try:
                    check_dispatch()
                    stats.retries = attempt
                    stats.attempted = True
                    async with http.stream(
                        "POST",
                        endpoint,
                        headers=headers,
                        json=data,
                        extensions={"sni_hostname": hostname},
                    ) as response:
                        if response.status_code != 200:
                            if (
                                response.status_code == 404
                                and cfg.public.base_url == "https://ark.cn-beijing.volces.com/api/v3"
                            ):
                                await classify_ark_error(response)
                            raise ProviderError(
                                {401: "auth", 403: "auth", 402: "limit", 429: "limit"}.get(
                                    response.status_code, "upstream"
                                )
                            )
                        if response.headers.get("content-encoding", "identity").lower() != "identity":
                            raise ProviderError("invalid_response")
                        stats.request_id = safe_id(response.headers.get("x-request-id"))
                        body = bytearray()
                        async for part in response.aiter_bytes():
                            if len(body) + len(part) > 262144:
                                raise ProviderError("invalid_response")
                            body.extend(part)
                    break
                except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
                    # Connection setup failed before a request could be delivered. Never
                    # repeat a read timeout, an HTTP status response or a partial result.
                    if attempt + 1 == attempts:
                        raise ProviderError("unreachable") from exc
                    await asyncio.sleep(0.25)
    result = json.loads(body)
    choice = result["choices"][0]
    if choice["message"].get("tool_calls") or choice["message"].get("function_call"):
        raise ProviderError("forbidden_action")
    if composer and (len(result["choices"]) != 1 or choice.get("finish_reason") != "stop"):
        raise ProviderError("invalid_response")
    if choice.get("finish_reason") not in ("stop", None):
        raise ProviderError("invalid_response")
    usage = result.get("usage") or {}
    stats.request_id = stats.request_id or safe_id(result.get("id"))
    stats.input_tokens = usage.get("prompt_tokens")
    stats.output_tokens = usage.get("completion_tokens")
    return Reply(choice["message"]["content"], Usage.model_validate(stats.model_dump()))


def chatgpt(
    job: Batch,
    cfg: PrivateSettings,
    stats: Usage,
    *,
    instruction: str = PROMPT,
    output_schema: dict = SCHEMA,
) -> Reply:
    exe = executable("codex")
    if not exe:
        raise ProviderError("unavailable")
    account = probe("chatgpt")
    if account.state != "available":
        raise ProviderError("limit" if account.state == "exhausted" else "unverified")
    if job.model != (cfg.public.chatgpt_model or account.model):
        raise ProviderError("changed")
    with tempfile.TemporaryDirectory(prefix="shizhi-model-") as root:
        schema = Path(root) / "summary.json"
        schema.write_text(json.dumps(output_schema), encoding="utf-8")
        args = [
            exe,
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--strict-config",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--no-subagents",
            "--output-schema",
            str(schema),
            "--json",
            "--color",
            "never",
            "--model",
            job.model,
            "-c",
            'web_search="disabled"',
            "-c",
            "project_doc_max_bytes=0",
            "-c",
            'model_reasoning_effort="low"',
            "-c",
            'forced_login_method="chatgpt"',
            "-c",
            "skills.include_instructions=false",
            "-c",
            "skills.bundled.enabled=false",
            "--enable",
            "skip_host_skill_discovery",
        ]
        # Inherit the CLI's official ChatGPT route and credential manager. No endpoint,
        # token, custom headers or API key. Built-in provider IDs cannot be redefined.
        for option in (
            'model_provider="shizhi_chatgpt"',
            'model_providers.shizhi_chatgpt.name="OpenAI"',
            "model_providers.shizhi_chatgpt.requires_openai_auth=true",
            "model_providers.shizhi_chatgpt.request_max_retries=0",
            "model_providers.shizhi_chatgpt.stream_max_retries=0",
            "model_providers.shizhi_chatgpt.supports_websockets=false",
        ):
            args.extend(["-c", option])
        for feature in (
            "apps",
            "plugins",
            "shell_tool",
            "unified_exec",
            "hooks",
            "memories",
            "multi_agent_v2",
            "shell_snapshot",
            "external_agent_memory_import",
            "view_image",
            "image_generation",
            "goals",
        ):
            args.extend(["--disable", feature])
        args.append("-")
        prompt, content = messages(job, instruction)
        with client(args, cfg.timeout, cwd=root) as pipe:
            check_dispatch()
            pipe.send(prompt["content"] + "\n材料数组\n" + content["content"])
            pipe.process.stdin.close()
            return read_codex(pipe, stats)


def read_codex(pipe, stats: Usage) -> Reply:
    final = ""
    complete = False
    while (line := pipe.line()) is not None:
        obj = json.loads(line)
        kind = obj.get("type")
        if kind in {"turn.failed", "error"}:
            raise ProviderError("upstream")
        if kind == "turn.started":
            stats.attempted = True
        if kind in {"item.started", "item.completed"}:
            item = obj["item"]
            if item.get("type") == "error":
                if item.get("severity") == "warning":
                    # Warning text can include home paths. Keep only the count.
                    stats.warnings += 1
                    continue
                raise ProviderError("upstream")
            if item.get("type") not in {"agent_message", "reasoning"}:
                raise ProviderError("forbidden_action")
            if item.get("type") == "agent_message" and kind == "item.completed":
                final = item.get("text", "")
        if kind == "turn.completed":
            usage = obj.get("usage") or {}
            stats.input_tokens = usage.get("input_tokens")
            stats.output_tokens = usage.get("output_tokens")
            stats.request_id = safe_id(obj.get("request_id"))
            complete = True
    if pipe.process.wait(timeout=4) != 0 or not (complete and final):
        raise ProviderError("upstream")
    return Reply(final, Usage.model_validate(stats.model_dump()))


def deepseek(
    job: Batch,
    cfg: PrivateSettings,
    stats: Usage,
    *,
    instruction: str = PROMPT,
) -> Reply:
    exe = executable("dsh")
    account = probe("deepseek")
    if not exe or account.state != "metered" or not account.version:
        raise ProviderError("unverified")
    prompt = "\n".join(m["content"] for m in messages(job, instruction))
    stats.attempted = True
    try:
        result = harness_request(
            exe,
            account.version,
            cfg.timeout,
            {
                "model": job.model,
                "prompt": prompt,
                "max_tokens": cfg.max_tokens,
                "timeout": cfg.timeout,
            },
        )
    except ProviderError:
        # Only the pre-write guard can raise this exception inside the harness.
        stats.attempted = False
        raise
    if result.get("status") != "complete":
        raise ProviderError("upstream")
    stats.input_tokens = result.get("input")
    stats.output_tokens = result.get("output")
    stats.first_ms = result.get("first_ms")
    stats.request_id = safe_id(result.get("request_id"))
    return Reply(result["text"], Usage.model_validate(stats.model_dump()))


def generate(job: JobView | AuthorBatch | CompanionBatch, cfg: PrivateSettings, stats: Usage) -> Reply:
    if isinstance(job, (AuthorBatch, CompanionBatch)):
        if job.provider == Provider.CHATGPT:
            return chatgpt(
                job, cfg, stats, instruction=job.instruction, output_schema=job.output_schema
            )
        if job.provider == Provider.DEEPSEEK:
            return deepseek(job, cfg, stats, instruction=job.instruction)
        if job.provider == Provider.API and cfg.public.enabled:
            return asyncio.run(compatible(job, cfg, stats, instruction=job.instruction))
        raise ProviderError("unavailable")
    if job.provider == Provider.CHATGPT:
        return chatgpt(job, cfg, stats)
    if job.provider == Provider.DEEPSEEK:
        return deepseek(job, cfg, stats)
    if job.provider == Provider.API and cfg.public.enabled:
        return asyncio.run(compatible(job, cfg, stats))
    raise ProviderError("unavailable")
