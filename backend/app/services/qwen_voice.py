"""Single-use, session-bound consent. No recording or result survives expiry or restart."""

import base64
import secrets
import threading
import time
from dataclasses import dataclass

from app.core.errors import AppError, conflict
from app.repositories import audit, sessions
from app.schemas import qwen_voice as q
from app.services import voice, voice_hub
from app.tools import providers, qwen_voice
from app.tools.documents import private_text, protect_credentials


def setting(settings):
    return q.QwenSetting(
        revision=settings.public.revision,
        enabled=settings.qwen_enabled,
        has_key=bool(settings.qwen_key),
        metered=settings.public.metered_allowed,
    )


def authorize(config, owner, revision, microphone):
    with config.lock:
        current = config.read()
        if current.public.revision != revision:
            raise conflict()
        if not current.qwen_enabled:
            raise AppError(
                "qwen_off",
                "请在「设置 → 模型与服务 → API 配置 → 管理原千问语音」配置并启用接口。",
                403,
            )
        if not current.public.metered_allowed:
            raise AppError("qwen_off", "请在「设置 → 权限管理」中允许按量调用。", 403)
        if microphone is not None:
            voice.require(config, owner, microphone)
        return current


def _descriptor(cfg, route):
    service, model = (route.service, route.model) if route else ("bailian", voice_hub.REALTIME)
    selected = route.config if route else cfg
    available = (
        voice_hub.ready(service, model, "voice_output", selected)
        if route
        else bool(cfg.qwen_enabled and cfg.qwen_key and cfg.public.metered_allowed)
    )
    target = selected.public.base_url if route and selected.api_key else ""
    return q.VoiceOutput(
        service=service if available else "local",
        model=model if available else "local",
        target=target if available else "",
        legacy=route is None,
        revision=route.revision if route else cfg.public.revision,
    )


def output_status(state, owner):
    with state.config.lock:
        cfg = state.config.read()
        return _descriptor(cfg, voice_hub.selection(state, owner, "voice_output", cfg))


def _authorize_turn(state, owner, kind, revision, microphone, output):
    with state.config.lock:
        cfg = state.config.read()
        task = "voice_output" if kind == "speak" else "voice_input"
        route = voice_hub.selection(state, owner, task, cfg)
        if output is not None:
            if kind != "speak" or output.service == "local" or output.revision != revision:
                raise conflict()
            if output != _descriptor(cfg, route):
                raise conflict()
            if route:
                return route.config
        # Do not let old pages or a forged missing selector bypass a newer
        # local-only setting or send to a different vendor on this machine.
        if route is not None:
            raise conflict()
        return authorize(state.config, owner, revision, microphone)


@dataclass(repr=False)
class Turn:
    session: str
    offer: q.QwenOffer
    microphone: str | None
    value: str
    until: float
    timer: threading.Timer
    output: q.VoiceOutput | None
    running: bool = False


class Turns:
    def __init__(self):
        self.lock = threading.RLock()
        self.pending: dict[str, Turn] = {}
        self.closed = False

    def drop(self, id: str, session: str | None = None):
        with self.lock:
            t = self.pending.get(id)
            if t and (session is None or session == t.session):
                self.pending.pop(id)
                t.timer.cancel()
                t.value = ""

    def close(self):
        with self.lock:
            self.closed = True
            for id in list(self.pending):
                self.drop(id)

    def preview(self, state, owner, session, data: q.QwenPreview):
        current = _authorize_turn(state, owner, data.kind, data.revision, data.microphone, data.output)
        milliseconds = 0
        if data.kind == "transcribe":
            if not data.microphone or data.text or not data.wav:
                raise AppError("voice_format", "请核对录音和输入权限。", 422)
            pcm = voice.checked_pcm(data.wav)
            milliseconds = len(pcm) // 32
            if milliseconds < 100:
                raise AppError("voice_format", "录音太短，请重新录制。", 422)
            value = base64.b64encode(pcm).decode("ascii")
        else:
            if data.wav or data.microphone or not data.text:
                raise AppError("voice_format", "请仅提供本次朗读的文字。", 422)
            # A scoped legacy voice credential must not obscure a different
            # configured API secret that appears in the passage itself.
            with protect_credentials(state.config.read()):
                voice.checked_text(data.text)
            with protect_credentials(current):
                if private_text(data.text):
                    raise AppError("voice_format", "请移除敏感内容，或改用本机朗读。", 422)
                voice.checked_text(data.text)
            value = data.text
        id = secrets.token_hex(16)
        offer = q.QwenOffer(
            id=id, kind=data.kind, revision=data.revision, milliseconds=milliseconds, text=data.text
        )
        with self.lock:
            if self.closed or len(self.pending) >= 6:
                raise AppError("voice_busy", "请关闭旧的语音预览后再试。", 429)
            timer = threading.Timer(90, self.drop, args=(id,))
            timer.daemon = True
            self.pending[id] = Turn(
                session, offer, data.microphone, value, time.monotonic() + 90, timer, data.output
            )
            timer.start()
        return offer

    def execute(self, state, owner, cookie, session, data: q.QwenAccept):
        if not data.accept_metered:
            raise AppError("confirmation_required", "请确认本次内容和按量调用。", 403)
        id = data.id
        with self.lock:
            t = self.pending.get(id)
            if not t or t.session != session or t.running or time.monotonic() >= t.until:
                raise conflict()
            if any(other.running for other in self.pending.values()):
                raise AppError("voice_busy", "请先结束上一次语音。", 429)
            t.running = True
            t.timer.cancel()
            value = t.value
            t.value = ""

        def check():
            current = _authorize_turn(
                state, owner, t.offer.kind, t.offer.revision, t.microphone, t.output
            )
            if sessions.owner_for(state.db, cookie, current.invite) != owner:
                raise conflict()
            with self.lock:
                if self.closed or self.pending.get(id) is not t:
                    raise conflict()
            return current

        selected = t.output is not None and not t.output.legacy
        action = "voice_output" if selected else "qwen_" + t.offer.kind

        def record(status):
            with state.db.begin() as db:
                audit.log(db, owner, action, status)

        started = False
        try:
            current = check()
            record("confirmed")
            started = True
            if selected:
                try:
                    audio = voice_hub.speak(t.output.service, t.output.model, current, value, check)
                except providers.ProviderError:
                    raise AppError(
                        "voice_model_unavailable", "未收到可用音频，请检查所选模型或改用本机朗读。", 503
                    ) from None
                output = q.QwenOutput(kind="speak", id=id, audio=audio)
            else:
                result = qwen_voice.run(t.offer.kind, current.qwen_key, value, check)
                output = decode(t.offer, result, current)
            check()
            record("done")
            check()
            return output
        except Exception:
            if started:
                record("stopped")
            raise
        finally:
            self.drop(id)


def decode(offer, result, current):
    if not isinstance(result, dict) or not isinstance(result.get("text"), str):
        raise qwen_voice.unavailable()
    with protect_credentials(current):
        if offer.kind == "transcribe" and set(result) == {"text"}:
            return q.QwenOutput(
                kind=offer.kind, id=offer.id, transcript=voice.checked_text(result["text"])
            )
        if offer.kind != "speak":
            raise qwen_voice.unavailable()
        return q.QwenOutput(kind=offer.kind, id=offer.id, audio=realtime_audio(offer.text, result))


def realtime_audio(text, result):
    if (
        not isinstance(result, dict)
        or set(result) != {"audio", "text"}
        or not isinstance(result["text"], str)
        or "".join(text.split()) != "".join(result["text"].split())
        or not isinstance(result["audio"], str)
        or len(result["audio"]) > 6400000
    ):
        raise qwen_voice.unavailable()
    try:
        audio = base64.b64decode(result["audio"], validate=True)
        if not any(audio) or len(audio) % 2 or base64.b64encode(audio).decode() != result["audio"]:
            raise ValueError
    except ValueError:
        raise qwen_voice.unavailable() from None
    return result["audio"]
