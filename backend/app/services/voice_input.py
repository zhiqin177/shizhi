"""Explicit speech routing. No discovery requests, microphone grants or fallback to another cloud."""

import asyncio
import base64
import secrets
from dataclasses import replace

from app.core.config import ALLOWED_MODEL
from app.core.errors import AppError, conflict
from app.schemas import voice_input as spec
from app.schemas.contracts import Usage
from app.schemas.qwen_voice import QwenSetting
from app.services import voice, voice_hub, voice_selection
from app.services.composer_once import check_session, receipt, reserve
from app.tools import providers, qwen_voice, voice_sample
from app.tools.accounts import guard_dispatch
from app.tools.documents import private_text, protect_credentials

_FILENAME = voice_selection.PRIMARY
QWEN = QwenSetting.model_fields["model"].default


def _stamp(cfg, engine):
    return cfg._qwen_binding if engine == "qwen" else cfg._api_binding


def _ready(cfg, provider, model):
    c = cfg.public
    if not c.metered_allowed:
        return False
    if provider == "qwen":
        return bool(cfg.qwen_enabled and cfg.qwen_key and model == QWEN)
    return bool(
        provider == "api"
        and c.enabled
        and c.has_key
        and c.base_url
        and cfg.api_key
        and ALLOWED_MODEL.fullmatch(model)
        and not private_text(model)
    )


def _selected(cfg, route):
    bound = route.config
    ready = voice_hub.ready(route.service, route.model, "voice_input", bound)
    dedicated = voice_hub.realtime(route.service, route.model, bound)
    key = ("qwen" if dedicated else "api") if ready else "local"
    return spec.VoiceInput(
        revision=route.revision,
        config_revision=cfg.public.revision,
        preferred=key,
        effective=key,
        model=route.model if ready else "",
        api_model=route.model if key == "api" else "",
        api_target=bound.public.base_url if key == "api" else "",
        api_ready=key == "api",
        qwen_ready=key == "qwen",
        metered_allowed=cfg.public.metered_allowed,
        verified=ready,
    )


def status(state, owner):
    with state.config.lock:
        cfg = state.config.read()
        route = voice_hub.selection(state, owner, "voice_input", cfg)
        return _selected(cfg, route) if route else _legacy(state, owner, cfg)


def _legacy(state, owner, cfg):
    pref = voice_selection.read(state, owner)
    c = cfg.public
    with protect_credentials(cfg):
        checked = pref.verified_revision in (c.revision, _stamp(c, pref.preferred)) and _ready(
            cfg, pref.preferred, pref.model
        )
        model = (
            pref.model
            if checked and pref.preferred == "api" and not private_text(pref.model)
            else c.model
        )
        return spec.VoiceInput(
            revision=pref.revision,
            config_revision=c.revision,
            preferred=pref.preferred,
            effective=pref.preferred if checked else "local",
            model=pref.model if checked else "",
            api_model=model,
            api_target=c.base_url if c.enabled else "",
            api_ready=bool(c.enabled and c.has_key and c.base_url),
            qwen_ready=bool(cfg.qwen_enabled and cfg.qwen_key),
            metered_allowed=c.metered_allowed,
            verified=checked,
        )


def _recognize(engine, model, cfg, wav, check):
    pcm = voice.checked_pcm(wav)
    if len(pcm) < 3200:
        raise AppError("voice_format", "录音太短，请重新录制。", 422)
    check()
    try:
        if engine == "qwen":
            reply = qwen_voice.run(
                "transcribe", cfg.qwen_key, base64.b64encode(pcm).decode("ascii"), check
            )
            if not isinstance(reply, dict) or set(reply) != {"text"}:
                raise qwen_voice.unavailable()
            text = reply["text"]
        else:
            with guard_dispatch(check):
                reply = asyncio.run(
                    providers.transcribe_audio(
                        model, wav, replace(cfg, timeout=min(cfg.timeout, 45)), Usage()
                    )
                )
            text = reply.text
    except AppError:
        raise
    except Exception:
        raise AppError("voice_model_unavailable", "语音接口没有返回可用的转写。", 503) from None
    check()
    # A valid non-silent WAV can still receive a successful response with no
    # transcript. This is an unavailable result, not permission to resend it.
    if isinstance(text, str) and not text.strip():
        raise AppError("voice_model_unavailable", "语音模型没有返回文字。", 503)
    with protect_credentials(cfg):
        return voice.checked_text(text)


def change(state, owner, cookie, data):
    config = state.config
    key = data.preferred
    model = data.model
    if key == "local":
        if model or data.accept_metered:
            raise conflict()
    elif not data.accept_metered:
        raise AppError("confirmation_required", "验证语音模型需允许这一次调用。", 403)

    caps = voice_selection.capabilities(state, data.choices)

    def check():
        with config.lock:
            cfg = config.read()
            if (
                voice_hub.selection(state, owner, "voice_input", cfg) is not None
                or voice_selection.read(state, owner).revision != data.revision
                or cfg.public.revision != data.config_revision
            ):
                raise conflict()
            with protect_credentials(cfg):
                if key != "local" and not _ready(cfg, key, model):
                    raise AppError("voice_route_disabled", "请核对语音模型、接口和按量调用权限。", 409)
        check_session(state, owner, cookie, cfg)
        voice_selection.validate(state, owner, cfg, data, caps)
        return cfg

    cfg = check()
    with reserve(state.voice_input_lock):
        if key != "local":
            with receipt(state, owner, data.request_id, "voice_input_probe"):
                result = _recognize(key, model, cfg, voice_sample.sample(), check)
                if not all(word in result for word in voice_sample.WORDS):
                    raise AppError("voice_test_failed", "模型没能正确转写测试短句。原设置未变。", 422)
        check()
        pref = spec.VoiceInputPreference(
            revision=secrets.token_hex(16),
            preferred=key,
            model=model,
            verified_revision=_stamp(cfg.public, key) if key != "local" else None,
        )
        voice_selection.save(state, owner, cookie, data, caps, pref)
        return status(state, owner)


def dictate(state, owner, cookie, data):
    if not data.accept_metered:
        raise AppError("confirmation_required", "没有允许本次模型转写。", 403)
    config = state.config

    def check():
        with config.lock:
            voice.require(config, owner, data.revision)
            cfg = config.read()
            route = voice_hub.selection(state, owner, "voice_input", cfg)
            current = _selected(cfg, route) if route else _legacy(state, owner, cfg)
            if (current.revision, current.config_revision, current.effective, current.model) != (
                data.selection,
                data.config_revision,
                data.engine,
                data.model,
            ):
                raise conflict()
        check_session(state, owner, cookie, cfg)
        return cfg, route

    cfg, route = check()
    pcm = voice.checked_pcm(data.wav)
    fallback = False
    with reserve(state.voice_input_lock), receipt(state, owner, data.request_id, "voice_input_dictate"):
        try:
            if route is None:
                text = _recognize(data.engine, data.model, cfg, data.wav, check)
            else:
                try:
                    text = voice_hub.recognize(
                        route.service, route.model, route.config, data.wav, check
                    )
                except providers.ProviderError:
                    raise AppError(
                        "voice_model_unavailable", "语音接口没有返回可用的转写。", 503
                    ) from None
        except AppError as exc:
            # Never convert a withdrawal, invalid recording, unsafe output or stale
            # destination into permission to continue. Retry only on this Mac.
            if exc.code not in {"qwen_unavailable", "voice_model_unavailable", "voice_unavailable"}:
                raise
            check()
            fallback = True
            try:
                with protect_credentials(cfg):
                    text = voice.checked_text(state.mac_speech.run(pcm))
            except AppError:
                check()
                raise AppError(
                    "voice_fallback_failed", "模型及本机转写均不可用，请改用文字。", 503
                ) from None
        check()
        return spec.Dictated(
            revision=data.revision,
            selection=data.selection,
            config_revision=data.config_revision,
            engine="local" if fallback else data.engine,
            model="" if fallback else data.model,
            text=text,
            fallback=fallback,
        )
