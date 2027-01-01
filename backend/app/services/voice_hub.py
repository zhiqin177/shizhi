"""Speech probes and live turns share one protocol selector and the same output checks."""

import asyncio
import base64
import re
from collections.abc import Callable
from dataclasses import replace

from app.core.config import PrivateSettings
from app.core.errors import AppError
from app.schemas.contracts import Usage
from app.schemas.qwen_voice import QwenSetting
from app.services import hub_store, voice
from app.tools import providers, qwen_voice, voice_audio, voice_sample
from app.tools.accounts import guard_dispatch
from app.tools.documents import private_text, protect_credentials

REALTIME = QwenSetting.model_fields["model"].default
ASR = re.compile(r"qwen3-asr-flash(?:-\d{4}-\d{2}-\d{2})?")
TTS = re.compile(r"qwen3-tts-flash(?:-\d{4}-\d{2}-\d{2})?")
TRANSCRIBE = re.compile(r"(?:openai/)?(?:whisper-1|gpt-4o-(?:mini-)?transcribe(?:-\d{4}-\d{2}-\d{2})?)")
SPEAK = re.compile(r"(?:openai/)?(?:tts-1(?:-hd)?|gpt-4o-mini-tts(?:-\d{4}-\d{2}-\d{2})?)")
AUDIO = re.compile(
    r"(?:openai/)?(?:gpt-4o-(?:mini-)?audio-preview|gpt-audio(?:-mini)?)(?:-\d{4}-\d{2}-\d{2})?"
)


def selection(state, owner, task: str, cfg: PrivateSettings):
    from app.services import model_hub

    return model_hub.resolve(state, owner, task, cfg)


AIHUBMIX = "https://aihubmix.com/v1"
MIMO = "xiaomi-mimo-v2.6-flash-free"


def supports(
    service: str,
    model: str,
    task: str,
    *,
    base_url: str | None = None,
    manual: bool = False,
) -> bool:
    """Infer known candidates, or allow an explicit compatibility probe for an unknown ID.

    The name of an endpoint or model never redirects credentials to another vendor.
    Proprietary transports require the registered canonical origin and path at dispatch.
    """
    if task not in {"voice_input", "voice_output"}:
        return False
    if service == "local":
        return model == "local"
    if not hub_store.is_service(service):
        return False
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:/@_+-]{0,127}", model) or model == "local":
        return False
    if base_url == voice_audio.BEIJING:
        if model == REALTIME:
            return True
        if ASR.fullmatch(model):
            return task == "voice_input"
        if TTS.fullmatch(model):
            return task == "voice_output"
    if (
        TRANSCRIBE.fullmatch(model)
        or AUDIO.fullmatch(model)
        or (base_url == AIHUBMIX and model == MIMO)
    ):
        return task == "voice_input"
    if SPEAK.fullmatch(model):
        return task == "voice_output"
    return manual


def realtime(service: str, model: str, cfg: PrivateSettings) -> bool:
    if model != REALTIME:
        return False
    return cfg.public.base_url == voice_audio.BEIJING or (
        service == "bailian" and not cfg.api_key and cfg.qwen_enabled
    )


def ready(service: str, model: str, task: str, cfg: PrivateSettings) -> bool:
    c = cfg.public
    if service == "local" or not c.metered_allowed:
        return False
    if not supports(service, model, task, base_url=c.base_url, manual=True):
        return False
    with protect_credentials(cfg):
        if private_text(model):
            return False
        if service == "bailian" and not cfg.api_key and model == REALTIME:
            return bool(cfg.qwen_enabled and cfg.qwen_key)
        if realtime(service, model, cfg) and not (
            cfg.qwen_enabled and cfg.qwen_key and cfg.qwen_key == cfg.api_key
        ):
            return False
        return bool(
            c.enabled
            and c.has_key
            and cfg.api_key
            and c.model == model
            and c.base_url
            and not private_text(c.base_url)
        )


def require(service: str, model: str, task: str, cfg: PrivateSettings):
    if not ready(service, model, task, cfg):
        raise AppError("voice_route_disabled", "请核对语音模型、服务和按量调用权限。", 409)


def _transcribe(service, model, cfg, wav, pcm, check):
    if realtime(service, model, cfg):
        reply = qwen_voice.run("transcribe", cfg.qwen_key, base64.b64encode(pcm).decode(), check)
        if not isinstance(reply, dict) or set(reply) != {"text"}:
            raise qwen_voice.unavailable()
        return reply["text"]
    if cfg.public.base_url == voice_audio.BEIJING and ASR.fullmatch(model):
        # ASR accepts audio only. It must not interpret user text as a new prompt.
        data = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_audio", "input_audio": {"data": "data:audio/wav;base64," + wav}}
                    ],
                }
            ],
            "stream": False,
            "asr_options": {"enable_itn": False},
        }
        return asyncio.run(providers._completion(data, cfg, Usage(), attempts=1, composer=True)).text
    if AUDIO.fullmatch(model) or (model == MIMO and cfg.public.base_url == AIHUBMIX):
        return asyncio.run(providers.transcribe_audio(model, wav, cfg, Usage())).text
    return voice_audio.transcribe(model, cfg, wav)


def recognize(service, model, cfg, wav, check):
    require(service, model, "voice_input", cfg)
    pcm = voice.checked_pcm(wav)
    if len(pcm) < 3200:
        raise AppError("voice_format", "录音太短，请重新录制。", 422)
    check()
    try:
        with guard_dispatch(check):
            text = _transcribe(
                service, model, replace(cfg, timeout=min(cfg.timeout, 45)), wav, pcm, check
            )
    except (AppError, providers.ProviderError):
        raise
    except Exception:
        raise providers.ProviderError("unreachable") from None
    check()
    if not isinstance(text, str) or not text.strip():
        raise providers.ProviderError("invalid_response")
    with protect_credentials(cfg):
        return voice.checked_text(text)


def speak(service, model, cfg, text, check) -> str:
    require(service, model, "voice_output", cfg)
    with protect_credentials(cfg):
        if len(text) > 360 or private_text(text):
            raise AppError("voice_format", "请移除敏感内容，或改用本机朗读。", 422)
        voice.checked_text(text)
    check()
    if realtime(service, model, cfg):
        from app.services.qwen_voice import realtime_audio

        result = qwen_voice.run("speak", cfg.qwen_key, text, check)
        encoded = realtime_audio(text, result)
    else:
        with guard_dispatch(check):
            special = cfg.public.base_url == voice_audio.BEIJING and TTS.fullmatch(model)
            raw = voice_audio.speak("bailian" if special else "openai", model, cfg, text)
        encoded = base64.b64encode(voice_audio.pcm(raw)).decode()
    check()
    return encoded


def probe(service: str, model: str, task: str, cfg: PrivateSettings, check: Callable) -> None:
    """Caller reserves exactly one paid dispatch and checks the owning session and service."""
    require(service, model, task, cfg)
    check()
    if task == "voice_input":
        text = recognize(service, model, cfg, voice_sample.sample(), check)
        if not all(word in text for word in voice_sample.WORDS):
            raise AppError("voice_test_failed", "模型没能正确转写测试短句。原设置未变。", 422)
    else:
        speak(service, model, cfg, voice_sample.PHRASE, check)
    check()
