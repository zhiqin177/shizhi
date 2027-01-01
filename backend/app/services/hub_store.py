"""Private service slots. Only the selected, sealed directory is read after a restart."""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import TypeAdapter

from app.core.config import OWNER, PrivateSettings, normalize_url, secret_in
from app.core.errors import AppError, conflict
from app.schemas import model_hub as spec
from app.tools.documents import private_text

# Only used for opening preexisting configuration. New connections are
# independent of vendor names, protocol aliases and the number of domains.
LEGACY = {
    "aihubmix": ("AIHubMix", "https://aihubmix.com/v1"),
    "bailian": ("阿里云百炼", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    "ark": ("火山引擎方舟", "https://ark.cn-beijing.volces.com/api/v3"),
    "custom": ("自定义接口", ""),
}
MAX_BYTES = 2_000_000
DIRECTORY = TypeAdapter(list[spec.HubEntry])


def tag(*values) -> str:
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def require_owner(owner):
    if owner != OWNER:
        raise AppError("login_required", "请用本机账号操作。", 401)


def _path(config, service, slot) -> Path:
    root = config.paths.data
    if (
        not is_service(service)
        or slot not in ("a", "b")
        or root.is_symlink()
        or root.resolve() != root.absolute()
    ):
        raise AppError("unsafe_config", "请检查本机配置目录。", 503)
    return root / f"service-{service}-{slot}.v1.json"


def _seal(key, url, service, generation, raw):
    header = tag(service, url, generation).encode()
    return hmac.digest(key.encode(), header + raw, "sha256").hex()


def _read(config, service, record, key):
    path = _path(config, service, record["SLOT"])
    flags = os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW)
    with os.fdopen(os.open(path, flags), "rb") as f:
        meta = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_mode & 0o077
            or meta.st_nlink != 1
            or meta.st_uid != os.getuid()
            or not 0 < meta.st_size <= MAX_BYTES
        ):
            raise ValueError
        raw = f.read(MAX_BYTES + 1)
    expected = _seal(key, record["URL"], service, record["GENERATION"], raw)
    if not hmac.compare_digest(expected, record["SEAL"]):
        raise ValueError
    result = DIRECTORY.validate_json(raw)
    if len(result) > 4160 or len({item.id for item in result}) != len(result):
        raise ValueError
    return result


@dataclass(frozen=True, repr=False)
class Connection:
    view: spec.ServiceView
    key: str
    generation: str
    legacy: bool = False

    def bind(self, cfg, task, model):
        return tag(
            self.generation,
            self.view.id,
            self.view.base_url,
            task,
            model,
            cfg.hub_env.get("SHIZHI_BILLING_GENERATION", ""),
        )

    def config(self, cfg, model):
        bailian = self.view.base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"
        public = cfg.public.model_copy(
            update={
                "base_url": self.view.base_url,
                "model": model,
                "enabled": self.view.enabled,
                "has_key": bool(self.key),
            }
        )
        public._api_binding = tag(self.generation, model)[:32]
        # Even when this is the user's existing API, never hand a connector another service's key.
        return replace(
            cfg,
            public=public,
            api_key=self.key,
            hub_env={
                **cfg.hub_env,
                "PREVIOUS_API_KEY": cfg.api_key,
                "PREVIOUS_VOICE_KEY": cfg.qwen_key,
            },
            qwen_key=self.key if bailian else "",
            qwen_enabled=bailian and self.view.enabled,
        )


_ID = re.compile(r"s_[0-9a-f]{32}")
_MAX = 32


def is_service(service):
    return isinstance(service, str) and (service in LEGACY or bool(_ID.fullmatch(service)))


def choice_key(service):
    # The existing DB column is 24 characters. Represent the UUID losslessly
    # without changing the user's schema or the meaning of the v1 provider IDs.
    if service in LEGACY:
        return service
    if not is_service(service):
        raise conflict()
    return "h:" + base64.urlsafe_b64encode(bytes.fromhex(service[2:])).decode().rstrip("=")


def service_id(choice):
    if choice in LEGACY:
        return choice
    if not choice or not re.fullmatch(r"h:[a-zA-Z0-9_-]{22}", choice):
        return None
    value = "s_" + base64.urlsafe_b64decode(choice[2:] + "==").hex()
    return value if choice_key(value) == choice else None


def _prefix(service):
    if not is_service(service):
        raise conflict()
    return "SHIZHI_HUB_" + service.upper() + "_"


def _legacy_id(cfg):
    return next((k for k, (_, url) in LEGACY.items() if url == cfg.public.base_url), "custom")


def installed(cfg):
    ids = {
        k.removeprefix("SHIZHI_HUB_").removesuffix("_KEY").lower()
        for k, v in cfg.hub_env.items()
        if k.startswith("SHIZHI_HUB_") and k.endswith("_KEY") and v
    }
    if cfg.api_key and cfg.public.base_url:
        ids.add(_legacy_id(cfg))
    return sorted(s for s in ids if is_service(s))


def service_name(cfg, service):
    prefix = _prefix(service)
    name = cfg.hub_env.get(prefix + "NAME", "")
    if name and not secret_in(name, *cfg.secrets) and not private_text(name):
        return name
    url = cfg.hub_env.get(prefix + "URL", "")
    if not url and service == _legacy_id(cfg):
        url = cfg.public.base_url
    try:
        name = urlsplit(normalize_url(url)).hostname or ""
    except AppError:
        name = ""
    if name and not secret_in(name, *cfg.secrets):
        return name
    return "兼容接口"


def get(config, cfg: PrivateSettings, service: spec.Service) -> Connection:
    prefix = _prefix(service)
    values = {k.removeprefix(prefix): v for k, v in cfg.hub_env.items() if k.startswith(prefix)}
    key = values.get("KEY", "")
    enabled = False
    rows = []
    generation = ""
    url = ""
    legacy = bool(not values and cfg.api_key and cfg.public.base_url and _legacy_id(cfg) == service)
    if legacy:
        url, key = cfg.public.base_url, cfg.api_key
        enabled = cfg.public.enabled
        generation = cfg.public._api_binding
    elif key:
        try:
            url = normalize_url(values["URL"])
            if secret_in(url, *cfg.secrets) or private_text(url):
                url = ""
                raise ValueError
            generation = values["GENERATION"]
            rows = _read(config, service, values, key)
            enabled = values.get("ENABLED") == "true"
            if any(secret_in(item.id, *cfg.secrets) for item in rows):
                raise ValueError
        except (ValueError, OSError, KeyError, AppError):
            # A changed key or damaged file cannot activate a previously verified model.
            # The user can still replace or clear that service in Settings.
            rows, generation, enabled = [], "", False
    view = spec.ServiceView(
        id=service,
        name=service_name(cfg, service),
        base_url=url,
        has_key=bool(key),
        enabled=enabled,
        models=rows,
    )
    return Connection(view, key, generation, legacy)


def draft(old: Connection, cfg, data: spec.Draft) -> Connection:
    url = normalize_url(data.base_url)
    if not old.key and len(installed(cfg)) >= _MAX:
        raise AppError("service_limit", "已保存 32 个接口，请先清理不用的连接。", 409)
    supplied = data.api_key.get_secret_value()
    if not supplied and (old.view.base_url != url or not old.generation):
        raise AppError("key_required", "首次设置或更换地址时请重新输入密钥。", 422)
    key = supplied or old.key
    if (
        not key
        or cfg.invite in key
        or key == cfg.qwen_key
        or secret_in(url, key, *cfg.secrets)
        or private_text(url)
    ):
        raise AppError("secret_in_metadata", "请核对接口地址和专用密钥。", 422)
    if key != old.key and key in cfg.secrets:
        raise AppError("secret_in_metadata", "请使用该服务自己的密钥。", 422)
    if url != old.view.base_url and key == old.key:
        raise AppError("key_required", "更换地址请使用新地址的专用密钥。", 422)
    if any(
        key.lower() in v.lower()
        for v in (
            cfg.public.base_url,
            cfg.public.model,
            cfg.public.chatgpt_model,
            cfg.public.deepseek_model,
        )
    ):
        raise AppError("secret_in_metadata", "请勿把密钥填入接口地址或模型名。", 422)
    if key != old.key and any(
        key.casefold() in value.casefold() or value.casefold() in key.casefold()
        for value in (cfg.invite, cfg.qwen_key)
        if value
    ):
        raise AppError("secret_in_metadata", "请使用独立的接口密钥。", 422)
    title = data.name
    if title is None:
        title = cfg.hub_env.get(_prefix(data.service) + "NAME", "")
    title = title or urlsplit(url).hostname
    if not title or private_text(title) or secret_in(title, key, *cfg.secrets):
        raise AppError("secret_in_metadata", "名称不能含密钥或个人信息。", 422)
    view = old.view.model_copy(
        update={"name": title, "base_url": url, "has_key": True, "enabled": True}
    )
    return Connection(view, key, old.generation, old.legacy)


def put(config, cfg, conn: Connection, *, clear=False):
    """Stage only non-secret metadata, then publish the key and pointer in one atomic .env write."""
    if config.read().public.revision != cfg.public.revision:
        raise conflict()
    service = conn.view.id
    prefix = _prefix(service)
    changes = dict.fromkeys(
        (prefix + k for k in ("NAME", "URL", "KEY", "GENERATION", "SLOT", "SEAL", "ENABLED")), ""
    )
    if not clear:
        slot = "b" if cfg.hub_env.get(prefix + "SLOT") == "a" else "a"
        path = _path(config, service, slot)
        raw = DIRECTORY.dump_json(conn.view.models)
        if len(raw) > MAX_BYTES:
            raise AppError("request_too_large", "服务目录过大。", 413)
        seal = _seal(conn.key, conn.view.base_url, service, conn.generation, raw)
        try:
            fd, name = tempfile.mkstemp(prefix=".directory-", dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(name, path)
            finally:
                Path(name).unlink(missing_ok=True)
        except OSError:
            raise AppError("unsafe_config", "未能保存服务目录，旧配置未变。", 503) from None
        changes.update(
            {
                prefix + "NAME": (
                    conn.view.name if conn.view.name != urlsplit(conn.view.base_url).hostname else ""
                ),
                prefix + "URL": conn.view.base_url,
                prefix + "KEY": conn.key,
                prefix + "ENABLED": str(conn.view.enabled).lower(),
                prefix + "SLOT": slot,
                prefix + "GENERATION": conn.generation,
                prefix + "SEAL": seal,
            }
        )
    if (
        cfg.api_key
        and _legacy_id(cfg) == service
        and (conn.legacy or cfg.api_key == cfg.hub_env.get(prefix + "KEY"))
    ):
        # A pre-1.6 endpoint cannot stay live in the background after disable/clear/key replacement.
        if clear or cfg.api_key != conn.key or cfg.public.base_url != conn.view.base_url:
            changes.update(
                dict.fromkeys(("MODEL_BASE_URL", "MODEL_NAME", "MODEL_API_KEY", "MODEL_ENABLED"), "")
            )
            changes["SHIZHI_API_GENERATION"] = secrets.token_hex(16)
        elif not conn.view.enabled and cfg.public.enabled:
            changes.update(MODEL_ENABLED="false", SHIZHI_API_GENERATION=secrets.token_hex(16))
    changes["SHIZHI_CONFIG_VERSION"] = secrets.token_hex(12)
    config._replace(changes)
