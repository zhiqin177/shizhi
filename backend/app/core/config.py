import hashlib
import ipaddress
import os
import re
import secrets
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

from dotenv import dotenv_values

from app.core.errors import AppError, conflict
from app.schemas.contracts import ClearAPI, SaveAPI, SetMetered, SettingsView

BACKEND = Path(__file__).resolve().parents[2]
OWNER = "self"
ALLOWED_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9.:/@_+-]{0,127}")
DEFAULT_DSH_MODEL = "deepseek-flash"
SECRET_PATTERN = re.compile(r"(?:sk-[\w-]{8,}|AKI[AD]\w{8,}|AKLT\w{8,}|eyJ[\w-]{10,}\.)", re.I)


def secret_in(value: str, *credentials: str) -> bool:
    return bool(SECRET_PATTERN.search(value)) or any(
        secret and secret.casefold() in value.casefold() for secret in credentials
    )


@dataclass(frozen=True)
class Paths:
    data: Path
    env: Path

    @classmethod
    def local(cls) -> "Paths":
        # Only a process launching this backend may select an isolated verification directory.
        override = os.environ.get("SHIZHI_INSTANCE_DIR")
        if override:
            root = Path(override).resolve()
            return cls(root / "data", root / ".env")
        return cls(BACKEND.parent / "data", BACKEND / ".env")


def normalize_url(value: str) -> str:
    bad = AppError("invalid_endpoint", "请填 HTTPS 基础地址，不能含账号、密钥、参数或内网地址。", 422)
    if (
        not value.isascii()
        or len(value) > 384
        or re.search(r"[\x00-\x20\\?#%@]", value)
        or secret_in(value)
    ):
        raise bad
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        port = parts.port
    except ValueError:
        raise bad from None
    if parts.scheme != "https" or port == 0 or parts.netloc.endswith(":"):
        raise bad
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host):
        raise bad
    if host.endswith((".local", ".lan", ".internal", ".localhost", ".home", ".arpa")):
        raise bad
    if any(len(label) > 63 or label[0] == "-" or label[-1] == "-" for label in host.split(".")):
        raise bad
    if not re.fullmatch(r"[a-z]{2,63}", host.split(".")[-1]):
        raise bad
    path = parts.path.rstrip("/")
    if not re.fullmatch(r"(?:/[a-zA-Z0-9._~-]+)*", path) or any(
        part in {".", ".."} for part in path.split("/")
    ):
        raise bad
    if path.endswith("/chat/completions"):
        path = path.removesuffix("/chat/completions")
    return f"https://{host}" + (f":{port}" if port and port != 443 else "") + path


def public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and (
        ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip.scope_id
    ):
        return False
    return ip.is_global and not ip.is_multicast and not ip.is_unspecified and not ip.is_reserved


def positive_int(value: str | None, default: int, lo: int, hi: int) -> int:
    try:
        return min(hi, max(lo, int(value or default)))
    except ValueError:
        return default


@dataclass(frozen=True, repr=False)
class PrivateSettings:
    public: SettingsView
    api_key: str
    invite: str
    timeout: int
    max_tokens: int
    qwen_key: str = ""
    qwen_enabled: bool = False
    # The public settings object is serialized for legacy clients. These additional
    # credentials must stay on the private object, including during scoped dispatch.
    hub_env: dict[str, str] = field(default_factory=dict, repr=False)

    @property
    def secrets(self) -> tuple[str, ...]:
        keys = (v for k, v in self.hub_env.items() if k.endswith("_KEY"))
        return (self.invite, self.api_key, self.qwen_key, *keys)


class Config:
    """One protected file per local instance. The browser only receives SettingsView."""

    def __init__(self, paths: Paths):
        self.paths = paths
        self.lock = RLock()
        paths.data.mkdir(parents=True, exist_ok=True, mode=0o700)
        if paths.env.is_symlink() or paths.data.is_symlink():
            raise RuntimeError("不接受符号链接作为数据或配置位置。")
        paths.env.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            if not self._values().get("SHIZHI_INVITE_CODE"):
                self._replace({"SHIZHI_INVITE_CODE": secrets.token_urlsafe(24)})
            if paths.env.stat().st_mode & 0o077:
                paths.env.chmod(0o600)

    def _values(self) -> dict[str, str]:
        if self.paths.env.is_symlink():
            raise AppError("unsafe_config", "配置文件位置不安全。", 500)
        return {k: v or "" for k, v in dotenv_values(self.paths.env, interpolate=False).items()}

    def _replace(self, changes: dict[str, str]):
        # Replace the selected variables as a group, preserving unrelated settings and comments.
        path = self.paths.env
        if path.is_symlink():
            raise AppError("unsafe_config", "配置文件位置不安全。", 500)
        before = path.read_text("utf-8") if path.exists() else ""
        keep = []
        for line in before.splitlines():
            key = re.match(r"^\s*(?:export\s+)?([A-Za-z0-9_]+)\s*(?:=|$)", line)
            if not key or key[1] not in changes:
                keep.append(line)
        for key, value in changes.items():
            if "\n" in value or "\r" in value or '"' in value or "\\" in value:
                raise AppError("invalid_setting", "配置值中含不支持的字符。", 422)
            if value:
                keep.append(f'{key}="{value}"')
        fd, name = tempfile.mkstemp(dir=path.parent, prefix=".env.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as writer:
                writer.write("\n".join(keep) + "\n")
                writer.flush()
                os.fsync(writer.fileno())
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)

    def read(self) -> PrivateSettings:
        with self.lock:
            env = self._values()
            invite = env.get("SHIZHI_INVITE_CODE", "")
            if not invite:
                raise AppError("missing_invite", "本机登录配置已变化，请重启。", 503)
            endpoint, model, key = (
                env.get(k, "") for k in ("MODEL_BASE_URL", "MODEL_NAME", "MODEL_API_KEY")
            )
            try:
                endpoint = normalize_url(endpoint) if endpoint else ""
            except AppError:
                endpoint = ""

            qwen_key = env.get("SHIZHI_QWEN_API_KEY", "")
            hub = {
                k: v
                for k, v in env.items()
                if k.startswith("SHIZHI_HUB_") or k == "SHIZHI_BILLING_GENERATION"
            }
            protected = tuple(v for k, v in hub.items() if k.endswith("_KEY"))

            def safe_model(value):
                return (
                    value
                    if ALLOWED_MODEL.fullmatch(value)
                    and not secret_in(value, key, invite, qwen_key, *protected)
                    else ""
                )

            if secret_in(endpoint, key, invite, qwen_key, *protected):
                endpoint = ""
            model = safe_model(model)
            dsh = env.get("SHIZHI_DEEPSEEK_MODEL") or DEFAULT_DSH_MODEL
            gpt = env.get("SHIZHI_CHATGPT_MODEL") or ""
            active = env.get("MODEL_ENABLED", "false").lower() == "true"
            rev = hashlib.blake2s(
                self.paths.env.read_bytes(),
                key=hashlib.sha256(invite.encode()).digest(),
                digest_size=16,
            ).hexdigest()
            settings = SettingsView(
                revision=rev,
                base_url=endpoint,
                model=model,
                has_key=bool(key),
                enabled=bool(active and key and endpoint and model),
                metered_allowed=env.get("SHIZHI_ALLOW_METERED", "").lower() == "true",
                chatgpt_model=safe_model(gpt),
                deepseek_model=safe_model(dsh) or DEFAULT_DSH_MODEL,
            )

            # Keep the full revision for every request and pending authorization.
            # A credential in the other tab is not a change to this selection.
            def binding(provider, *parts):
                stamp = hashlib.blake2s(key=hashlib.sha256(invite.encode()).digest(), digest_size=16)
                for item in (
                    provider,
                    env.get(f"SHIZHI_{provider}_GENERATION", ""),
                    env.get("SHIZHI_BILLING_GENERATION", ""),
                    str(settings.metered_allowed),
                    *parts,
                ):
                    stamp.update(item.encode())
                    stamp.update(b"\x00")
                return stamp.hexdigest()

            settings._api_binding = binding("API", endpoint, model, key, str(settings.enabled))
            settings._qwen_binding = binding("QWEN", qwen_key, env.get("SHIZHI_QWEN_ENABLED", ""))
            return PrivateSettings(
                settings,
                key,
                invite,
                positive_int(env.get("SHIZHI_TIMEOUT_SECONDS"), 70, 5, 180),
                positive_int(env.get("SHIZHI_MAX_OUTPUT_TOKENS"), 1800, 256, 4096),
                qwen_key,
                bool(qwen_key and env.get("SHIZHI_QWEN_ENABLED") == "true"),
                hub,
            )

    def set_qwen(self, revision: str, enabled: bool, key: str, clear: bool):
        with self.lock:
            current = self.read()
            if revision != current.public.revision:
                raise conflict()
            if (clear and (enabled or key)) or (enabled and not (current.qwen_key or key)):
                raise AppError("voice_key_required", "请先填写千问北京地域的专用密钥。", 422)
            require_qwen_key(current, key)
            changes = {
                "SHIZHI_QWEN_ENABLED": str(enabled).lower(),
                "SHIZHI_QWEN_GENERATION": secrets.token_hex(16),
                "SHIZHI_CONFIG_VERSION": secrets.token_hex(12),
            }
            if clear or key:
                changes["SHIZHI_QWEN_API_KEY"] = key
            self._replace(changes)
            return self.read()

    def set_metered(self, payload: SetMetered) -> SettingsView:
        """A distinct decision from configuring an API or paying for a specific request."""
        with self.lock:
            current = self.read().public
            if payload.revision != current.revision:
                raise conflict()
            if current.metered_allowed == payload.enabled:
                return current
            # Rotate even on a disable + re-enable cycle. Old job and Skill
            # previews must never regain the ability to dispatch.
            self._replace(
                {
                    "SHIZHI_ALLOW_METERED": str(payload.enabled).lower(),
                    "SHIZHI_BILLING_GENERATION": secrets.token_hex(16),
                    "SHIZHI_CONFIG_VERSION": secrets.token_hex(12),
                }
            )
            return self.read().public

    def update(self, payload: SaveAPI | ClearAPI) -> SettingsView:
        with self.lock:
            current = self.read()
            if payload.revision != current.public.revision:
                raise conflict()
            changes = dict.fromkeys(
                ("MODEL_BASE_URL", "MODEL_NAME", "MODEL_API_KEY", "MODEL_ENABLED"), ""
            )
            if isinstance(payload, SaveAPI):
                url, key = api_credentials(current, payload)
                changes.update(
                    MODEL_BASE_URL=url,
                    MODEL_NAME=payload.model,
                    MODEL_API_KEY=key,
                    MODEL_ENABLED=str(payload.enabled).lower(),
                )
            # Older clients can still replace, clear, or switch off the
            # pre-registry connection. Invalidate only its exact mirror, in
            # the same atomic file replacement. Other accounts are unrelated.
            for entry_key, old_key in current.hub_env.items():
                if not (current.api_key and entry_key.endswith("_KEY") and old_key == current.api_key):
                    continue
                prefix = entry_key.removesuffix("KEY")
                if current.hub_env.get(prefix + "URL") != current.public.base_url:
                    continue
                if (changes["MODEL_API_KEY"], changes["MODEL_BASE_URL"]) != (
                    old_key,
                    current.public.base_url,
                ):
                    changes.update({k: "" for k in current.hub_env if k.startswith(prefix)})
                elif changes["MODEL_ENABLED"] == "false":
                    changes[prefix + "ENABLED"] = "false"
            changes["SHIZHI_API_GENERATION"] = secrets.token_hex(16)
            changes["SHIZHI_CONFIG_VERSION"] = secrets.token_hex(12)
            self._replace(changes)
            return self.read().public


def api_credentials(current: PrivateSettings, payload: SaveAPI) -> tuple[str, str]:
    """Bind an existing secret to its original HTTPS endpoint, including the path."""
    url = normalize_url(payload.base_url)
    key = payload.api_key.get_secret_value() if payload.api_key else ""
    if not key and url == current.public.base_url:
        key = current.api_key
    if not key:
        raise AppError("key_required", "首次设置或更换地址时请重新输入密钥。", 422)
    if key in current.secrets[3:] and (key != current.api_key or url != current.public.base_url):
        raise AppError("secret_in_metadata", "请使用当前接口自己的密钥。", 422)
    if key in (current.invite, current.qwen_key) or any(
        secret_in(field, key, *current.secrets) for field in (url, payload.model)
    ):
        raise AppError("secret_in_metadata", "密钥只能放在专用输入框。", 422)
    return url, key


def require_qwen_key(current: PrivateSettings, key: str):
    if key and (
        not re.fullmatch(r"[0-9A-Za-z._-]{8,512}", key)
        or current.invite in key
        or key == current.api_key
        or key in current.secrets[3:]
        or key in current.public.base_url
        or key in current.public.model
    ):
        raise AppError("voice_key_invalid", "请检查密钥格式。", 422)
