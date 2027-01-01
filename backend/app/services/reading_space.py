"""Reuse the verified companion timeline. No duplicate source bodies or question logs."""

from sqlalchemy import select

from app.core.errors import AppError, conflict
from app.models.app_profiles import AppProfile
from app.models.briefs import Phone
from app.models.companion import Dialogue, ReadingTurn
from app.models.library import AppDiscovery, Entry, Source, now_ms
from app.models.reading_space import ReadingSpace
from app.models.skill_drafts import SkillDraft
from app.repositories.owned import owned
from app.schemas import companion as chat
from app.schemas import reading_space as spec
from app.services import companion, library, provenance, reading, skill_drafts, skill_tasks
from app.services.sources import PROFILE_PREFIX, display_label
from app.tools.documents import private_text

PAPERS = {
    "white": "#FFFFFF",
    "ivory": "#FAF8F2",
    "sage": "#E1EBDC",
    "gray": "#E9EBEF",
    "mist": "#EAF2F8",
    "night": "#363B42",
}


def state(db, owner):
    row = db.get(ReadingSpace, owner)
    if row is None:
        row = ReadingSpace(owner_id=owner, settings_version=1, session_version=1)
    return row


def preview(p):
    color = PAPERS.get(p.paper, p.custom_color).upper()
    if p.theme == "dark" and p.paper != "night":
        color = "#1C2025"

    def channel(i):
        value = int(color[i : i + 2], 16) / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    light = 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)
    return spec.ReadingPreview(
        text="从原文里读到新的线索，随时可以回看出处。",
        background=color,
        foreground="#000000" if light > 0.179 else "#FFFFFF",
    )


def settings(row, options=None):
    if options is None:
        options = (
            spec.ReadingPreferences.model_validate_json(row.preferences)
            if row.preferences
            else spec.ReadingPreferences()
        )
    return spec.Settings(
        version=row.settings_version,
        preferences=options,
        defaults=spec.ReadingPreferences(),
        preview=preview(options),
    )


def save(db, owner, data, options):
    row = state(db, owner)
    if data.version != row.settings_version:
        raise conflict()
    stored = None if options == spec.ReadingPreferences() else options.model_dump_json()
    if row.preferences != stored:
        row.preferences = stored
        row.settings_version += 1
        db.add(row)
        db.flush()
    return settings(row)


def _title(db, owner, entry_id):
    row = owned(db, Entry, owner, entry_id)
    title = library.effective(row)["title"]
    return "阅读资料" if private_text(title) else title


def _current_id(db, owner, row):
    if not row.dialogue_id:
        return None
    return db.scalar(select(Dialogue.id).filter_by(id=row.dialogue_id, owner_id=owner))


def history(db, owner, offset, limit):
    row = state(db, owner)
    items = []
    page = companion.page(db, owner, Dialogue, offset, limit + 1)
    for card in page[:limit]:
        dialogue = owned(db, Dialogue, owner, card.id, card.version)
        try:
            pin = reading.current(db, owner, dialogue.pin_id, dialogue.pin_version)[0]
            title = _title(db, owner, pin.entry_id)
            available = True
        except AppError as exc:
            if exc.status not in (404, 409, 422):
                raise
            title = "原文已变化，请重新选择"
            available = False
        items.append(spec.Session(**card.model_dump(), title=title, available=available))
    return spec.ReadingHistory(
        version=row.session_version,
        current_id=_current_id(db, owner, row),
        items=items,
        more=len(page) > limit,
    )


def current(db, owner, offset=0, limit=20):
    row = state(db, owner)
    key = _current_id(db, owner, row)
    if not key:
        return spec.Current(version=row.session_version, dialogue=None, title="", sources=[])
    conversation = owned(db, Dialogue, owner, key)
    detail = companion.detail(db, owner, key, conversation.version, offset, limit, 64)
    pin = detail.pin
    entry = pin.reference.id
    sources = []
    if pin.kind == "original":
        proof = provenance.evidence(db, owner, entry, version=pin.current_version)
        sources = [r for r in proof.sources if r.relation == "supports" and not private_text(r.locator)]
    return spec.Current(
        version=row.session_version, dialogue=detail, title=_title(db, owner, entry), sources=sources
    )


def _activate(db, owner, row, key):
    row.dialogue_id = key
    row.session_version += 1
    db.add(row)
    db.flush()
    return current(db, owner)


def switch(db, owner, data):
    row = state(db, owner)
    if data.version != row.session_version:
        raise conflict()
    dialogue = owned(db, Dialogue, owner, data.dialogue_id, data.dialogue_version)
    return _activate(db, owner, row, dialogue.id)


def ask(db, owner, data):
    """One versioned write. No live model, microphone, automatic send or general-library fallback."""
    row = state(db, owner)
    if row.session_version != data.version:
        raise conflict()
    if data.dialogue_id:
        dialogue = owned(db, Dialogue, owner, data.dialogue_id, data.dialogue_version)
        if dialogue.id != row.dialogue_id:
            raise conflict()
        if dialogue.draft.strip() and (dialogue.draft, dialogue.scope) != (data.question, data.scope):
            raise AppError("draft_exists", "请先确认或清空这次会话中尚未发送的草稿。", 409)
        card = companion.revise(
            db,
            owner,
            dialogue.id,
            chat.ReviseDraft(
                version=data.dialogue_version, confirm=True, scope=data.scope, draft=data.question
            ),
        )
    else:
        if db.scalar(select(Dialogue.id).filter_by(owner_id=owner, request_id=data.request_id)):
            raise conflict()
        card = companion.begin(
            db,
            owner,
            chat.BeginDialogue(
                confirm=True,
                pin_id=data.pin_id,
                pin_version=data.pin_version,
                request_id=data.request_id,
                scope=data.scope,
                draft=data.question,
            ),
        )
    submit = chat.SubmitDraft(confirm=True, request_id=data.request_id, version=card.version)
    pending = companion.prepare(db, owner, card.id, submit)
    companion.submit(db, owner, card.id, submit, pending)
    db.flush()
    return _activate(db, owner, row, card.id)


def permissions(db, owner, settings, endpoint, *, recording=False):
    result = spec.Permissions(allowed=[], blocked=[])

    def add(ok, key, label, scope):
        target = result.allowed if ok else result.blocked
        target.append(spec.Permission(key=key, label=label, scope=scope))

    from app.services.discovery import selected

    scan = db.get(AppDiscovery, owner)
    add(
        bool(scan and scan.scan_enabled and selected(scan)),
        "discovery",
        "查找本机应用",
        "仅发现应用，读取内容须单独授权",
    )
    grants = set()
    for profile in db.scalars(
        select(AppProfile)
        .filter_by(owner_id=owner)
        .order_by(AppProfile.created_at.desc(), AppProfile.id)
    ):
        if profile.source_id:
            grants.add(profile.source_id)
        else:
            label = profile.name
            if private_text(label) or "/" in label or "\\" in label:
                label = "本机来源"
            add(False, "profile." + profile.id, label, "未允许读取")
    sources = db.scalars(
        select(Source).filter_by(owner_id=owner).order_by(Source.created_at.desc(), Source.id)
    )
    for source in sources:
        # A replaced or revoked binding is kept for origin history, not as a second current setting.
        if (
            not source.enabled
            and source.id not in grants
            and (source.app_key or "").startswith(PROFILE_PREFIX)
        ):
            continue
        name = display_label(source)
        if private_text(name) or "/" in name or "\\" in name:
            name = "本机来源"
        add(
            source.enabled or source.id in grants,
            "source." + source.id,
            name,
            "按计划收件"
            if source.enabled and source.automatic
            else "手动收件"
            if source.enabled
            else "已允许读取，收件已暂停"
            if source.id in grants
            else "已暂停读取",
        )
    add(
        settings.enabled and settings.has_key,
        "api",
        "自填接口",
        "发送材料前仍需确认" if settings.enabled and settings.has_key else "未配置或未启用",
    )
    switches = {r.skill: r for r in skill_tasks.catalog(db, owner)}
    for switch in switches.values():
        add(
            switch.enabled,
            "skill." + switch.skill,
            switch.title,
            skill_drafts.scope(switch.skill).scope + "，不自动派发",
        )
    drafts = db.execute(
        select(SkillDraft.id, SkillDraft.name, SkillDraft.skill, SkillDraft.generation)
        .where(SkillDraft.owner_id == owner)
        .order_by(SkillDraft.updated_at.desc(), SkillDraft.id)
    )
    for key, name, skill, generation in drafts:
        item = switches.get(skill)
        enabled = bool(item and item.enabled and item.version == generation)
        add(
            enabled,
            "draft." + key,
            "自定义技能" if private_text(name) else name,
            "遵循所属技能的权限，不新增读取或发送许可",
        )
    add(settings.metered_allowed, "metered", "按量调用", "每次另行确认，不能自动充值")
    add(
        recording,
        "recording",
        "录制声音",
        "已开启本机语音。开始前仍需浏览器允许，转写由本人核对。"
        if recording
        else "可在电脑上按次录音，转写后先核对，声音不离开本机。",
    )
    add(False, "upload", "自动外发伴读内容", "本机伴读不对外发送问题、选文或历史")
    add(False, "phone_write", "手机修改资料和设置", "已配对设备只读")
    at = now_ms()
    for phone in db.scalars(
        select(Phone).filter_by(owner_id=owner).order_by(Phone.created_at.desc(), Phone.id)
    ):
        ok = phone.revoked_at is None and phone.expires_at > at
        scope = (
            "已撤销"
            if phone.revoked_at is not None
            else "已到期"
            if not ok
            else "只读，入口已开启"
            if endpoint
            else "只读，入口未开启"
        )
        label = "配对设备" if private_text(phone.label) else phone.label
        add(ok, "phone." + phone.id, label, scope)
    return result


def _topic(db, owner, dialogue, current_id):
    """Use only submitted questions verified against a live pin. Never title a draft from its text."""
    key = dialogue.id
    try:
        pin = reading.current(db, owner, dialogue.pin_id, dialogue.pin_version)[0]
        title = _title(db, owner, pin.entry_id)
        first = latest = ""
        if dialogue.turn_count:
            numbers = {1, dialogue.turn_count}
            turns = db.scalars(
                select(ReadingTurn).where(
                    ReadingTurn.dialogue_id == key,
                    ReadingTurn.owner_id == owner,
                    ReadingTurn.number.in_(numbers),
                )
            )
            questions = {t.number: companion._verified(pin, t).question.strip() for t in turns}
            if questions.keys() != numbers:
                raise conflict()
            first = questions[1][:16]
            latest = questions[dialogue.turn_count][:48]
        available = True
    except AppError as exc:
        if exc.status not in (404, 409, 422):
            raise
        available = False
        title = "原文已变化，请重新选择"
        first = latest = ""
    return spec.ReadingSessionTopic(
        id=key,
        version=dialogue.version,
        title=title,
        current=available and current_id == key,
        available=available,
        first_question=first,
        latest_question=latest,
        has_draft=available and bool(dialogue.draft.strip()),
    )


def topics(db, owner, offset, limit):
    row = state(db, owner)
    page = db.scalars(
        select(Dialogue)
        .where(Dialogue.owner_id == owner)
        .order_by(Dialogue.updated_at.desc(), Dialogue.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return spec.ReadingSessionTopics(
        version=row.session_version,
        items=[_topic(db, owner, d, row.dialogue_id) for d in page[:limit]],
        more=len(page) > limit,
    )
