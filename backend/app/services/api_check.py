"""Short, explicit checks of an unsaved endpoint. No history, microphone or automatic retries."""

import asyncio
import secrets
from dataclasses import replace
from time import monotonic

from app.core.config import api_credentials, require_qwen_key
from app.core.errors import AppError, conflict
from app.schemas.api_check import Checked, QwenTrial
from app.schemas.contracts import Usage
from app.services import voice_input
from app.services.composer_once import check_session, receipt, reserve
from app.tools import api_check, providers, voice_sample
from app.tools.accounts import guard_dispatch


def trial_config(current, data):
    setup = data.setup
    if setup.revision != current.public.revision:
        raise conflict()
    if data.kind == "models":
        if data.accept_metered:
            raise conflict()
    elif not data.accept_metered or not current.public.metered_allowed:
        raise AppError("probe_confirmation", "请先允许按量调用，再确认本次测试。", 403)
    if isinstance(data, QwenTrial):
        key = setup.key.get_secret_value()
        if setup.clear or not (key or (current.qwen_enabled and current.qwen_key)):
            raise AppError("voice_key_required", "请填写千问语音专用密钥。", 422)
        require_qwen_key(current, key)
        return replace(current, qwen_key=key or current.qwen_key)
    if not setup.api_key and not current.public.enabled:
        raise AppError("key_required", "请先启用已保存的接口，或重新输入密钥。", 422)
    url, key = api_credentials(current, setup)
    public = current.public.model_copy(update={"model": setup.model, "base_url": url})
    return replace(current, public=public, api_key=key, timeout=min(45, current.timeout))


def _error(reason):
    code, message = {
        "auth": ("probe_auth", "服务商拒绝了密钥或模型权限，请核对配置。"),
        "limit": ("probe_limit", "服务商额度不足或请求过多。"),
        "unsafe_address": ("probe_address", "接口地址不可用，请核对 HTTPS 地址。"),
        "no_directory": ("probe_directory", "未取得模型列表，可手动填写模型标识。"),
        "invalid_response": ("probe_response", "没有收到完整且正确的测试回答。"),
    }.get(reason, ("probe_unavailable", "服务未正确响应，请核对接口地址和模型。"))
    return AppError(code, message, 422)


def run(state, owner, cookie, data):
    current = state.config.read()
    cfg = trial_config(current, data)

    def check():
        latest = state.config.read()
        if latest.public.revision != current.public.revision:
            raise conflict()
        check_session(state, owner, cookie, latest)

    check()
    start = monotonic()
    models = []
    with reserve(state.voice_input_lock), receipt(state, owner, data.request_id, "api_probe"):
        try:
            with guard_dispatch(check):
                if data.kind == "qwen":
                    text = voice_input._recognize(
                        "qwen", voice_input.QWEN, cfg, voice_sample.sample(), check
                    )
                    if not all(word in text for word in voice_sample.WORDS):
                        raise AppError("voice_test_failed", "测试短句未能正确转写。", 422)
                elif data.kind == "models":
                    models = asyncio.run(api_check.models(cfg, current.api_key))
                else:
                    asyncio.run(api_check.verify_text(cfg, "SZ" + secrets.token_hex(5), Usage()))
        except AppError:
            check()
            raise
        except providers.ProviderError as exc:
            check()
            raise _error(exc.args[0] if exc.args else None) from None
        except Exception:
            check()
            raise _error(None) from None
        check()
    return Checked(
        kind=data.kind,
        revision=current.public.revision,
        models=models,
        elapsed_ms=int((monotonic() - start) * 1000),
    )
