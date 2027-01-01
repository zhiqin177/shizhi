"""Resolve saved selections without probing accounts, granting access or incurring cost."""

from hashlib import sha256

from app.core.config import ALLOWED_MODEL
from app.core.errors import AppError, conflict
from app.models.model_choices import ModelChoice
from app.schemas import model_choices as spec
from app.tools import sentence_vectors
from app.tools.documents import private_text

TASKS = {
    "text": ("文本整理", "本机摘录", "只显示原文与出处，无需模型"),
    "vision": ("图像阅读", "本机原图回查", "回看原图和选区，不能推断图意"),
    "retrieval": ("资料检索", "本机全文检索", "只检索本人范围内的现行原文"),
    "rerank": ("证据重排", "本机逐问补查", "逐问比对原句，按相关度排列，不把问题发给模型"),
}


def ocr_available():
    # Never compile or inspect a platform capability under the SQLite writer lock.
    try:
        from app.tools import figure_text

        return figure_text.available() is True
    except (ImportError, OSError, RuntimeError):
        return False


def vector_available(state):
    # Capability checks run before opening a SQLite writer. A demo cannot opt in.
    return None if state.demonstration else sentence_vectors.available()


def options(state, cfg, task, vision, vectors=None):
    _, name, note = TASKS[task]
    values = []

    def add(key, label, model, selectable, reason):
        values.append(
            spec.Option(key=key, label=label, model=model, selectable=selectable, reason=reason)
        )

    add("local", name, name, True, note)
    if task == "text":
        cache = getattr(state.accounts, "current", None)
        cached = getattr(getattr(cache, "chatgpt", None), "model", None)
        gpt = cfg.chatgpt_model or cached or "本机订阅默认模型"
        if not isinstance(gpt, str) or not ALLOWED_MODEL.fullmatch(gpt) or private_text(gpt):
            gpt = "本机订阅默认模型"
        add("chatgpt", "ChatGPT 订阅", gpt, True, "仅保存偏好，发送前另核实登录和额度")
        add("deepseek", "DeepSeek Harness", cfg.deepseek_model, True, "使用前另核实余额和按量许可")
        ready = bool(cfg.enabled and cfg.has_key and cfg.model)
        add(
            "api",
            "自填兼容接口",
            cfg.model if ready else "未启用",
            ready,
            "使用前仍须预览材料并确认费用" if ready else "先在接口设置中保存并启用",
        )
    elif task == "vision":
        add(
            "ocr",
            "本机文字识别",
            "Apple Vision",
            vision,
            "仅在本机按确认的原图识字" if vision else "当前设备无法使用本机识字",
        )
        for key, label in [
            ("chatgpt", "ChatGPT 订阅"),
            ("deepseek", "DeepSeek Harness"),
            ("api", "自填兼容接口"),
        ]:
            add(key, label, "未接入", False, "未验证图像输入，不能发送图片")
    if task in ("retrieval", "rerank"):
        add(
            "embedding",
            "本机语义补查" if task == "retrieval" else "本机语义重排",
            vectors.label if vectors else "未检测到可用的本机中文句向量",
            vectors is not None,
            (
                "按中文语义从相关候选段落中补查可能的依据，不替换已有引文。"
                if task == "retrieval"
                else "仅重排已有原句，不改变内容，也不移除相互矛盾的依据。"
            )
            if vectors
            else "需要本机已有的中文句向量和编译工具，不会联网下载。",
        )
    if task == "rerank":
        ready = bool(state.ask_selector is not None and state.ask_allowlist)
        add(
            "deepseek",
            "DeepSeek Harness",
            "deepseek-flash",
            ready,
            "仅限已核准的开发实例，另行确认每次预览" if ready else "当前实例未启用获准的判证通道",
        )
    add("off", "无模型偏好", "", True, "不自动替换已有任务的设置")
    return values


def stamp(task, option, cfg):
    revision = (getattr(cfg, "_api_binding", "") or cfg.revision) if option.key == "api" else ""
    return sha256("\0".join((task, option.key, option.model, revision)).encode()).hexdigest()


def view(db, owner, state, cfg, task, vision, vectors=None):
    options_list = options(state, cfg, task, vision, vectors)
    choices = {item.key: item for item in options_list}
    row = db.get(ModelChoice, (owner, task))
    choice = row.choice if row else "off"
    pick = choices.get(choice)
    # Existing 1.4 selections were bound to the entire configuration. Accept
    # that exact legacy stamp only while the entire revision is still current.
    stale = False
    if row:
        stale = not pick or not pick.selectable or row.binding != stamp(task, pick, cfg)
        if stale and pick and pick.selectable and choice == "api":
            old = "\0".join((task, choice, pick.model, cfg.revision))
            stale = row.binding != sha256(old.encode()).hexdigest()
    # Project the service-scoped selection onto the old contract. The old
    # protocol may use the chosen text model, but never upload a library or
    # image to a newly selected auxiliary service without per-use consent.
    from app.services import hub_store, model_hub

    if hub_store.service_id(choice):
        route = model_hub.resolve(state, owner, task, state.config.read(), db=db)
        choice = "local"
        stale = False
        if task == "text" and route and hub_store.is_service(route.service):
            if route.config.public.revision != cfg.revision:
                raise conflict()
            choice = "api"
            api = choices["api"]
            api.selectable = True
            api.model = route.model
            api.label = hub_store.service_name(route.config, route.service)
            api.reason = "按轻量生成偏好选择，每次使用仍需预览并确认"
        elif task == "text":
            stale = True
    recommended = (
        "chatgpt"
        if task == "text"
        else "ocr"
        if task == "vision" and vision
        else "deepseek"
        if task == "rerank" and choices["deepseek"].selectable
        else "local"
    )
    return spec.ModelChoiceItem(
        task=task,
        title=TASKS[task][0],
        version=row.version if row else 1,
        selected=choice,
        recommended=recommended,
        options=options_list,
        needs_confirmation=stale,
    )


def resolve(db, owner, state, cfg, task, *, vision=False, expected=None):
    """Bind the choice again at use. An unavailable selection never picks another provider."""
    current = view(db, owner, state, cfg, task, vision)
    if current.needs_confirmation or expected is not None and expected != current.version:
        raise conflict()
    return current


def choice_stamp(db, owner, *tasks):
    """Private DB state for binding a pending action, never a token authorizing it."""
    return tuple(
        (task, row.version, row.choice, row.binding)
        for task in tasks
        if (row := db.get(ModelChoice, (owner, task))) is not None
    )


def local_selected(db, owner, task):
    row = db.get(ModelChoice, (owner, task))
    if row is None or row.choice != "local":
        return False
    # The local option is versioned independently of any account or endpoint.
    expected = sha256("\0".join((task, "local", TASKS[task][1], "")).encode()).hexdigest()
    return expected == row.binding


def checked_vectors(choices, tasks):
    requested = {
        name: binding for name, _, key, binding in choices if key == "embedding" and name in tasks
    }
    if not requested:
        return None
    current = sentence_vectors.available()
    if current is None:
        raise sentence_vectors.unavailable()
    for task, binding in requested.items():
        expected = sha256("\0".join((task, "embedding", current.label, "")).encode()).hexdigest()
        if binding != expected:
            raise sentence_vectors.unavailable()
    return current


def save(db, owner, state, cfg, task, data, vision, vectors=None):
    prior = view(db, owner, state, cfg, task, vision, vectors)
    if data.version != prior.version:
        raise conflict()
    target = next((o for o in prior.options if o.key == data.choice and o.selectable), None)
    if not target:
        raise AppError("model_not_ready", "该任务尚未接入这项能力，请选择可用的方式。", 409)
    row = db.get(ModelChoice, (owner, task))
    if not row:
        row = ModelChoice(owner_id=owner, task=task, version=1)
    if (
        row.choice is not None
        and row.choice not in {o.key for o in prior.options}
        and data.choice == "api"
    ):
        # A v1 client cannot rebind a v2 service to the legacy URL.
        if prior.selected == "api" and not prior.needs_confirmation:
            return prior
        raise conflict()
    binding = stamp(task, target, cfg)
    if row.binding != binding:
        row.choice = data.choice
        row.binding = binding
        row.version += 1
        db.add(row)
        db.flush()
    return view(db, owner, state, cfg, task, vision, vectors)
