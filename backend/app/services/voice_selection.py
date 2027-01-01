"""Persist voice routing in the same transaction as the other model choices.

The original private preference file is the initial slot. For a combined update,
stage the inactive slot and switch one small DB pointer alongside the task rows.
After a crash only the committed slot can be read. No recording or key is stored.
"""

from hashlib import sha256

from app.core.errors import AppError, conflict
from app.models.model_choices import ModelChoice
from app.repositories import sessions
from app.repositories.owned import snapshot, writing
from app.schemas import model_choices
from app.schemas.voice_input import VoiceInputPreference
from app.services import model_choices as tasks
from app.services import voice
from app.tools.documents import protect_credentials

PRIMARY = "voice-input.v1.json"
_FILES = {"main": PRIMARY, "alternate": "voice-input-alternate.v1.json"}
_TASK = "voice_input"


def _stamp(pref):
    return sha256(pref.model_dump_json().encode()).hexdigest()


def _load(db, config, owner):
    pointer = db.get(ModelChoice, (owner, _TASK))
    filename = _FILES.get(pointer.choice if pointer else "main")
    invalid = AppError("voice_invalid", "无法核对语音偏好，已暂停语音。", 503)
    if not filename:
        raise invalid
    pref = voice.read_private(config, owner, filename, VoiceInputPreference)
    if pointer and (pref is None or pointer.binding != _stamp(pref)):
        raise invalid
    return pref or VoiceInputPreference(revision="0" * 32, preferred="local", model="")


def read(state, owner):
    with snapshot(state.db) as db:
        return _load(db, state.config, owner)


def capabilities(state, changes):
    if not changes:
        return False, None
    keys = {i.task for i in changes.items}
    vision = "vision" in keys and tasks.ocr_available()
    vectors = tasks.vector_available(state) if keys & {"retrieval", "rerank"} else None
    return vision, vectors


def _items(db, state, owner, cfg, data, caps, *, commit):
    if not data.choices:
        return
    if data.choices.revision != cfg.public.revision:
        raise conflict()
    for item in data.choices.items:
        if commit:
            change = model_choices.ModelChoiceSelection(
                version=item.version, choice=item.choice, confirm=data.choices.confirm
            )
            tasks.save(db, owner, state, cfg.public, item.task, change, *caps)
        else:
            current = tasks.view(db, owner, state, cfg.public, item.task, *caps)
            if item.version != current.version:
                raise conflict()
            if not any(o.key == item.choice and o.selectable for o in current.options):
                raise AppError("model_not_ready", "有一项选择不可用，请重新选择。", 409)


def validate(state, owner, cfg, data, caps):
    if data.choices:
        with snapshot(state.db) as db, protect_credentials(cfg):
            _items(db, state, owner, cfg, data, caps, commit=False)


def save(state, owner, cookie, data, caps, pref):
    from app.services import model_hub

    config = state.config
    with writing(state.db) as db, config.lock:
        cfg = config.read()
        if sessions.active_owner(db, cookie, cfg.invite) != owner:
            raise conflict()
        if (
            cfg.public.revision != data.config_revision
            or model_hub.resolve(state, owner, "voice_input", cfg, db=db) is not None
            or _load(db, config, owner).revision != data.revision
        ):
            raise conflict()
        with protect_credentials(cfg):
            _items(db, state, owner, cfg, data, caps, commit=True)
        pointer = db.get(ModelChoice, (owner, _TASK))
        if pointer is None and not data.choices:
            # A standalone v1 write still needs just the one original file.
            voice.save_private(config, owner, PRIMARY, pref)
            return
        if pointer is None:
            pointer = ModelChoice(owner_id=owner, task=_TASK, choice="main", version=1)
            db.add(pointer)
        slot = "alternate" if pointer.choice == "main" else "main"
        voice.save_private(config, owner, _FILES[slot], pref)
        pointer.choice = slot
        pointer.version += 1
        pointer.binding = _stamp(pref)
        db.flush()
