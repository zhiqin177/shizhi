"""OpenAI-compatible connections. API tests use only a local, simulated upstream."""

import json
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from conftest import ORIGIN, PREFIX, FakeAccounts, open_client, sign_in
from library_support import call
from test_metered_controls import change

from app.main import create_app
from app.services import hub_store, model_hub
from app.tools import providers

ROOT = "settings/model-hub"
A = "s_" + "a" * 32
B = "s_" + "b" * 32
BASE = "https://north.example.com/relay/openai/v1"
OTHER = "https://south.example.com:8443/v2"
MID = "shared-chat-1"


def invented(s):
    return "fictional-token-for-" + s[2:12]


def item(hub, task):
    return next(row for row in hub["tasks"] if row["task"] == task)


def service(hub, s=A):
    return next(row for row in hub["services"] if row["id"] == s)


def hub(u):
    return call(u, ROOT)


def payload(u, s=A, url=BASE, **extra):
    return (
        dict(confirm=True, revision=hub(u)["revision"], base_url=url, api_key=invented(s), service=s)
        | extra
    )


def listing(u, payload, status=200):
    return call(u, ROOT + "/catalog", "POST", status, **payload)


def save_conn(u, setup, status=200, **extra):
    return call(
        u, ROOT + "/service", "PUT", status, **(dict(enabled=True, clear=False) | setup | extra)
    )


def connect(u, s=A, url=BASE, **extra):
    data = payload(u, s, url, **extra)
    directory = listing(u, data)
    return save_conn(u, data, ticket=directory["ticket"])


def verify(u, s=A, task="chat", model=MID, status=200, **extra):
    data = dict(
        revision=hub(u)["revision"],
        confirm=True,
        request_id=uuid4().hex,
        accept_metered=True,
        service=s,
        task=task,
        model=model,
    )
    return call(u, ROOT + "/verify", "POST", status, **(data | extra))


def choose(u, *rows, status=200, **extra):
    data = dict(
        revision=hub(u)["revision"],
        confirm=True,
        items=[dict(task=task, service=s, model=model) for task, s, model in rows],
    )
    return call(u, ROOT + "/choices", "PUT", status, **(data | extra))


class Upstream:
    def __init__(self):
        self.rows = [
            {"id": MID, "input_modalities": ["text"]},
            {"id": "speech-1"},
            {"id": "relay-brandless"},
        ]
        self.status = 200
        self.history = []
        self.custom = None
        self.on_request = None

    def handle(self, req):
        assert req.url.host == "192.0.2.9"
        assert req.headers["host"].split(":")[0] == req.extensions["sni_hostname"]
        assert req.headers["accept-encoding"] == "identity"
        self.history.append(req)
        if self.on_request:
            self.on_request()
        if self.status != 200:
            return httpx.Response(
                self.status,
                json={"error": {"code": "ModelNotOpen", "message": "never forward this message"}},
            )
        if req.method == "GET":
            assert req.url.path.endswith("/models")
            return httpx.Response(200, json={"data": self.rows})
        body = json.loads(req.content)
        if self.custom:
            return self.custom(req, body)
        if req.url.path.endswith("/embeddings"):
            return httpx.Response(
                200,
                json={
                    "data": [{"index": i, "embedding": [1, i + 1]} for i in range(len(body["input"]))]
                },
            )
        if req.url.path.endswith("/rerank") or req.url.path.endswith("/text-rerank"):
            results = [
                {"index": i, "relevance_score": i}
                for i in range(len(body.get("input", body)["documents"]))
            ]
            return httpx.Response(200, json={"results": results})
        assert req.url.path.endswith("/chat/completions")
        content = body["messages"][-1]["content"]
        return completion(content.split("：")[-1])


def completion(answer):
    return httpx.Response(
        200, json={"choices": [{"finish_reason": "stop", "message": {"content": answer}}]}
    )


@pytest.fixture
def upstream(monkeypatch):
    fake = Upstream()
    real = httpx.AsyncClient

    async def address(base):
        host = urlsplit(base)
        return base.replace(host.netloc, "192.0.2.9") + "/chat/completions", host.netloc, host.hostname

    def mocked(**kw):
        assert kw["trust_env"] is kw["follow_redirects"] is False
        return real(transport=httpx.MockTransport(fake.handle), **kw)

    monkeypatch.setattr(providers, "composer_address", address)
    monkeypatch.setattr(providers, "api_address", address)
    monkeypatch.setattr(httpx, "AsyncClient", mocked)
    return fake


def billing(u):
    return change(u, call(u, "settings"), True)


def test_openai_compatible_registry_independent_accounts(user, upstream):
    assert hub(user)["services"] == []
    assert len(hub(user)["tasks"]) == 7 and not upstream.history
    billing(user)
    connect(user, A, name="北区")
    result = connect(user, B, name="北区")
    assert len(result["services"]) == 2
    assert {r["name"] for r in result["services"]} == {"北区"}
    assert all(invented(s) not in str(result) for s in (A, B))
    assert [r.url.path for r in upstream.history] == ["/relay/openai/v1/models"] * 2
    verify(user, A, "chat")
    choose(user, ("chat", B, MID), status=409)
    verify(user, B, "text")
    chosen = choose(user, ("chat", A, MID), ("text", B, MID))
    assert item(chosen, "chat")["service"] == A
    assert item(chosen, "text")["service"] == B
    for req, s in zip(upstream.history, [A, B, A, B], strict=True):
        assert req.headers["authorization"] == "Bearer " + invented(s)
    for task, s in (("text", B), ("chat", A)):
        route = model_hub.resolve(user.state, "self", task, user.state.config.read())
        assert route.service == s and route.config.api_key == invented(s)
        assert route.config.public.model == MID and route.config.public.base_url == BASE
    assert hub(user) == chosen


def test_reopen_keeps_verified_binding(paths, upstream):
    with open_client(create_app(paths, accounts=FakeAccounts())) as client:
        sign_in(client)
        u = SimpleNamespace(client=client)
        billing(u)
        connect(u)
        verify(u)
        chosen = choose(u, ("chat", A, MID))
    with open_client(create_app(paths, accounts=FakeAccounts())) as client:
        sign_in(client)
        assert client.get(PREFIX + ROOT).json() == chosen


def test_unbranded_directory_and_safe_ids(user, upstream):
    upstream.rows = [{"id": f"team-{i}/deployment.foo"} for i in range(620)] + [
        {"id": "offline-1", "status": "disabled"},
        {"id": "audio-synthesis", "output_modalities": ["audio"]},
        {"id": "private-" + invented(A)},
        {"id": "bad name"},
    ]
    data = payload(user, url=OTHER + "/chat/completions/")
    result = listing(user, data)
    assert len(result["models"]) == 622
    assert all(m["tasks"] == ["chat", "text"] and m["verified"] == [] for m in result["models"][:620])
    assert not any(m["tasks"] for m in result["models"][-2:])
    assert invented(A) not in str(result)
    assert upstream.history[0].url.path == "/v2/models"
    assert upstream.history[0].headers["host"] == "south.example.com:8443"
    assert hub(user)["services"] == []
    saved = save_conn(user, data, ticket=result["ticket"])
    assert service(saved)["name"] == "south.example.com" and service(saved)["base_url"] == OTHER
    assert len(service(saved)["models"]) == 622
    assert not saved["metered_allowed"] and len(upstream.history) == 1
    verify(user, model=upstream.rows[0]["id"], status=409)
    choose(user, ("chat", A, upstream.rows[0]["id"]), status=409)
    assert len(upstream.history) == 1


def test_no_directory_add_opaque_model_explicitly_then_use_in_question(user, upstream):
    from test_composer_input import envelope, make, preview, submit

    user.client.headers["origin"] = ORIGIN
    billing(user)
    upstream.status = 404
    setup = payload(user)
    assert listing(user, setup, 422)["error"]["code"] == "probe_directory"
    assert not hub(user)["services"]
    mid = "tenant/project:model-a"
    saved = save_conn(user, setup, manual=[dict(id=mid, task="chat")])
    assert service(saved)["models"][0]["manual"] and len(upstream.history) == 1
    choose(user, ("chat", A, mid), status=409)
    upstream.status = 200
    verify(user, model=mid)
    choose(user, ("chat", A, mid))
    assert item(hub(user), "text")["service"] == "local"
    user.state.agent.generate = providers.generate
    turn = make(user, provider="api", question="虚构晴天适合做什么？")
    prev = preview(user, turn)
    assert prev["destination"]["target"] == BASE and prev["destination"]["model"] == mid
    upstream.custom = lambda req, body: completion(json.dumps({"answer": "适合散步。"}))
    answer = submit(user, envelope(turn, prev))
    assert answer["answer"] == "适合散步。" and answer["model"] == mid
    assert upstream.history[-1].url.path == "/relay/openai/v1/chat/completions"
    assert json.loads(upstream.history[-1].content)["model"] == mid
    assert len(upstream.history) == 3
    submit(user, envelope(turn, prev), 409)
    assert len(upstream.history) == 3


@pytest.mark.parametrize(
    "change_to", ["address", "credential", "name", "service", "revision", "session"]
)
def test_directory_cannot_be_rebound_to_different_configuration(user, upstream, change_to):
    data = payload(user)
    ticket = listing(user, data)["ticket"]
    if change_to == "address":
        data["base_url"] = OTHER
    elif change_to == "credential":
        data["api_key"] = invented(B)
    elif change_to == "name":
        data["name"] = "另一条线路"
    elif change_to == "service":
        data["service"] = B
    elif change_to == "revision":
        billing(user)
    else:
        user.client.cookies.clear()
        sign_in(user.client)
    save_conn(user, data, 409, ticket=ticket)
    assert not hub(user)["services"]
    assert len(upstream.history) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://relay.example.org/v1",
        "https://relay.example.org/v1?key=demo",
        "https://localhost:5555",
        "https://user@relay.example.org",
        "https://192.168.2.2/v1",
        "https://relay.example.org/../a",
        "https://relay.example.org/v1#key",
    ],
)
def test_reject_unsafe_endpoints_without_requests(user, upstream, url):
    data = payload(user, url=url)
    assert listing(user, data, 422)["error"]["code"] == "invalid_endpoint"
    assert (
        save_conn(user, data, 422, manual=[dict(id=MID, task="text")])["error"]["code"]
        == "invalid_endpoint"
    )
    assert upstream.history == [] and hub(user)["services"] == []


@pytest.mark.parametrize("action", ["key", "address", "disable", "remove", "catalog", "billing"])
def test_service_invalidated_without_reviving_on_reverification(user, upstream, action):
    billing(user)
    connect(user)
    verify(user)
    choose(user, ("chat", A, MID))
    if action in ("key", "address"):
        if action == "address":
            for cred in ("", invented(A)):
                listing(user, payload(user, url=OTHER, api_key=cred), 422)
            assert len(upstream.history) == 2
        connect(user, url=OTHER if action == "address" else BASE, api_key=invented(B))
    elif action == "disable":
        save_conn(user, payload(user, api_key=""), enabled=False)
        assert item(hub(user), "chat")["service"] == "local"
        save_conn(user, payload(user, api_key=""))
    elif action == "remove":
        save_conn(user, payload(user, api_key=""), enabled=False, clear=True)
        assert not hub(user)["services"]
        connect(user)
    elif action == "catalog":
        prior = upstream.rows
        upstream.rows = prior[1:]
        connect(user)
        assert item(hub(user), "chat")["service"] == "local"
        upstream.rows = prior
        connect(user)
    else:
        change(user, call(user, "settings"), False)
        assert item(hub(user), "chat")["service"] == "local"
        billing(user)
    assert item(hub(user), "chat")["service"] == "local"
    if action != "billing":
        verify(user)
    assert item(hub(user), "chat")["service"] == "local"
    selected = choose(user, ("chat", A, MID))
    assert item(selected, "chat")["service"] == A


def test_changing_one_service_does_not_revoke_another(user, upstream):
    billing(user)
    connect(user)
    connect(user, B, OTHER)
    verify(user, A)
    verify(user, B, "text")
    choose(user, ("chat", A, MID), ("text", B, MID))
    cfg = save_conn(user, payload(user, A, api_key=""), enabled=False)
    assert item(cfg, "chat")["service"] == "local"
    assert item(cfg, "text")["service"] == B
    assert service(cfg, B)["models"][0]["verified"] == ["text"]


def test_all_or_none_and_metered_gate(user, upstream):
    billing(user)
    connect(user)
    verify(user, status=409, accept_metered=False)
    assert len(upstream.history) == 1
    verify(user)
    old = hub(user)
    choose(user, ("chat", A, MID), ("text", A, MID), status=409)
    assert hub(user) == old
    assert item(old, "chat")["service"] == "local"
    assert len(upstream.history) == 2


@pytest.mark.parametrize(
    "task,model", [("chat", MID), ("rerank", "rank-endpoint"), ("retrieval", "semantic-1")]
)
@pytest.mark.parametrize("status", [401, 403, 429])
def test_auth_errors_do_not_fabricate_denial_or_confirmation(user, upstream, task, model, status):
    billing(user)
    before = save_conn(user, payload(user), manual=[{"id": model, "task": task}])
    upstream.status = status
    error = verify(user, task=task, model=model, status=422)
    assert error["error"]["code"] == ("probe_limit" if status == 429 else "probe_auth")
    assert "never forward" not in str(error)
    assert hub(user) == before and len(upstream.history) == 1


def settings_for_order(u, upstream, task="rerank"):
    from test_composer_input import ARTICLE, make, upload

    u.client.headers["origin"] = ORIGIN
    billing(u)
    connect(u)
    verify(u)
    mid = "independent-model"
    save_conn(u, payload(u, B, OTHER), manual=[dict(id=mid, task=task)])
    verify(u, B, task, mid)
    config = choose(u, ("chat", A, MID), (task, B, mid))
    u.state.agent.generate = providers.generate
    upstream.history.clear()
    origin = dict(task=task, service=B, model=mid, target=OTHER, revision=config["revision"])
    f = upload(u, ARTICLE + "\n这是第二段星桥问题的虚构原句。")
    return make(u, "api", attachment=f["id"], order=origin)


def ranking_response(req, body):
    from test_composer_input import GOOD

    if req.url.path.endswith("/chat/completions"):
        return completion(json.dumps(GOOD, ensure_ascii=False))
    if req.url.path.endswith("/embeddings"):
        return httpx.Response(
            200,
            json={
                "data": [
                    {"embedding": [0, 1], "index": 1},
                    {"embedding": [1, 0], "index": 2},
                    {"embedding": [1, 0], "index": 0},
                ]
            },
        )
    assert req.url.path == "/v2/rerank"
    return httpx.Response(
        200,
        json={
            "results": [{"index": 1, "relevance_score": 0.97}, {"index": 0, "relevance_score": 0.21}]
        },
    )


@pytest.mark.parametrize("task", ["retrieval", "rerank"])
def test_approved_public_excerpt_order_keeps_original_evidence_and_destination(user, upstream, task):
    from test_composer_input import GOOD, envelope, preview, submit

    draft = settings_for_order(user, upstream, task)
    p = preview(user, draft)
    assert not upstream.history and len(p["quotes"]) == 2
    request = envelope(draft, p)
    submit(user, request, 409)
    assert not upstream.history
    upstream.custom = ranking_response
    out = submit(user, request | dict(accept_order_metered=True))
    assert len(upstream.history) == 2
    first, second = upstream.history
    assert first.headers["host"] == "south.example.com:8443" and first.headers[
        "authorization"
    ] == "Bearer " + invented(B)
    assert second.headers["host"] == "north.example.com" and second.headers[
        "authorization"
    ] == "Bearer " + invented(A)
    body = json.loads(first.content)
    texts = [q["text"] for q in p["quotes"]]
    assert body["model"] == draft["order"]["model"]
    if task == "rerank":
        assert body["documents"] == texts and body["query"] == draft["question"]
    else:
        assert body["input"] == [draft["question"], *texts]
    materials = json.loads(json.loads(second.content)["messages"][-1]["content"])
    assert materials[1:] == list(reversed(p["quotes"]))
    assert out["quotes"] == [{"ref": c["ref"], "text": c["quote"]} for c in GOOD["citations"]]
    assert out["quotes"] == p["quotes"][:1] and out["kind"] == "grounded"
    assert out["answer"] == GOOD["answer"]
    submit(user, request | dict(accept_order_metered=True), 409)
    assert len(upstream.history) == 2


def test_selected_auxiliary_model_never_receives_default_requests(user, upstream):
    from test_composer_input import envelope, preview, submit

    draft = settings_for_order(user, upstream)
    draft.pop("order")
    request = envelope(draft, preview(user, draft))
    upstream.custom = ranking_response
    submit(user, request)
    assert len(upstream.history) == 1 and upstream.history[0].headers["host"] == "north.example.com"


@pytest.mark.parametrize(
    "change_to",
    [
        "model",
        "target",
        "service",
        "task",
        "revision",
        "public_only",
        "one",
        "local",
        "missing",
        "revoked",
        "failed",
        "stale",
    ],
)
def test_no_unreviewed_or_repeat_ordering(user, upstream, change_to):
    from test_composer_input import envelope, preview, submit, upload

    draft = settings_for_order(user, upstream)
    plan = preview(user, draft)
    request = envelope(draft, plan) | dict(accept_order_metered=True)
    count = 0
    expected = 409
    if change_to in {"model", "target", "service", "task", "revision"}:
        draft["order"][change_to] = {
            "model": "other-model",
            "target": BASE,
            "service": A,
            "task": "retrieval",
            "revision": "f" * 32,
        }[change_to]
    elif change_to == "public_only":
        request["public_only"] = False
    elif change_to == "one":
        draft["attachment"] = upload(user)["id"]
        expected = 422
    elif change_to == "local":
        draft["provider"] = "local"
        expected = 422
    elif change_to == "missing":
        draft["attachment"] = None
        expected = 422
    elif change_to == "revoked":
        save_conn(user, payload(user, B, OTHER, api_key=""), enabled=False)
    elif change_to == "stale":
        upstream.on_request = lambda: save_conn(
            user, payload(user, B, OTHER, api_key=""), enabled=False
        )
        count = 1
    else:
        upstream.custom = lambda r, b: httpx.Response(
            200, json={"results": [{"index": 1, "relevance_score": 1.0}] * 2}
        )
        count = 1
        expected = 503
    submit(user, request, expected)
    assert len(upstream.history) == count and all(
        r.headers["host"] == "south.example.com:8443" for r in upstream.history
    )


def test_dynamic_preference_used_by_skill_preview_confirmation_and_wire(user, upstream):
    import test_authoring_runtime as author

    billing(user)
    connect(user)
    verify(user, task="text")
    choose(user, ("text", A, MID))
    data = author.enable(user)
    pre = call(user, author.BASE + "preview", "POST", **data)
    assert pre["provider"] == "api" and pre["model"] == MID and pre["metered"]
    request = data | {"id": pre["id"]}
    upstream.custom = lambda req, body: completion(json.dumps(author.DRAFT, ensure_ascii=False))
    user.state.agent.generate = providers.generate
    upstream.history.clear()
    author.confirm(user, request, accept_metered=True)
    result = author.settle(user, request)
    assert (
        result["status"] == "done"
        and not result["proposal"]["saved"]
        and result["proposal"]["draft"] == dict(skill=data["skill"], **author.DRAFT)
    )
    assert len(upstream.history) == 1
    assert (
        upstream.history[0].headers["host"] == "north.example.com"
        and json.loads(upstream.history[0].content)["model"] == MID
    )


def test_dynamic_preference_used_by_job_preview_confirmation_and_wire(user, upstream):
    from conftest import confirm, preview, wait_result

    billing(user)
    connect(user)
    verify(user, task="text")
    choose(user, ("text", A, MID))
    choices = call(user, "settings/models")["items"]
    pref = next(r for r in choices if r["task"] == "text")
    assert pref["selected"] == "api"
    job = preview(user, provider="api", preference_version=pref["version"])
    assert job["model"] == MID and job["target"] == BASE and job["can_confirm"]
    upstream.history.clear()

    def capture(job, cfg, usage):
        from conftest import answer

        assert cfg.api_key == invented(A) and cfg.public.base_url == BASE and job.model == MID
        upstream.history.append(job.id)
        return answer(job, cfg, usage)

    user.state.agent.generate = capture
    response = confirm(user, job, accept_metered=True)
    assert response.status_code == 202, response.text[:160]
    assert wait_result(user, job)["state"] == "done" and upstream.history == [job["id"]]


def test_dynamic_preference_used_by_companion(user, upstream):
    from app.repositories.owned import snapshot
    from app.services import companion_model

    billing(user)
    connect(user)
    verify(user)
    choose(user, ("chat", A, MID))
    with snapshot(user.state.db) as db:
        cfg = model_hub.task_config(user.state, "self", "chat", user.state.config.read(), db=db)
        dest, _ = companion_model._route(user.state, db, "self", cfg)
        assert dest["model"] == MID and dest["target"] == BASE


@pytest.mark.parametrize("action", ["clear", "rotate", "disable"])
def test_legacy_mutation_cannot_leave_previous_mirrored_account_enabled(user, upstream, action):
    from conftest import save

    billing(user)
    assert save(user, base_url=BASE, api_key=invented(A), model=MID).status_code == 200
    connect(user, "custom", BASE, api_key="")
    connect(user, B, OTHER)
    verify(user, "custom")
    choose(user, ("chat", "custom", MID))
    if action == "clear":
        call(user, "settings/api", "DELETE", revision=call(user, "settings")["revision"], confirm=True)
    else:
        assert (
            save(
                user,
                base_url=BASE,
                model=MID,
                enabled=action != "disable",
                api_key=invented(A) if action == "disable" else "fictional-rotation-value",
            ).status_code
            == 200
        )
    after = hub(user)
    assert item(after, "chat")["service"] == "local"
    assert service(after, B)["enabled"] and service(after, B)["base_url"] == OTHER
    if action == "clear":
        assert all(x["id"] != "custom" for x in after["services"])
    if action == "disable":
        assert not service(after, "custom")["enabled"]
    if action != "disable":
        assert invented(A) not in user.paths.env.read_text()


def test_no_reuse_of_hub_key_in_old_settings(user, upstream):
    from conftest import save

    connect(user)
    start = hub(user)
    assert save(user, base_url=OTHER, api_key=invented(A), model=MID).status_code == 422
    assert hub(user) == start
    assert len(upstream.history) == 1


def test_local_privacy_and_catalog_waiting_for_save(user, upstream, caplog):
    data = payload(user)
    assert not hub(user)["services"]
    for field in ("name", "base_url"):
        attempt = data | {field: ((BASE + "/") if field == "base_url" else "") + invented(A)}
        assert invented(A) not in str(listing(user, attempt, 422))
    invalid = listing(user, data | {"api_key": "bad-" + invented(A) + "\nmore"}, 422)
    assert invented(A) not in str(invalid)
    assert not upstream.history
    ticket = listing(user, data)["ticket"]
    assert invented(A) not in user.paths.env.read_text()
    assert invented(A) not in repr(user.state.hub_tickets)
    result = save_conn(user, data, ticket=ticket)
    assert invented(A) not in repr(result) and invented(A) not in caplog.text
    assert (user.paths.env.stat().st_mode & 0o077) == 0
    old = user.state.config.read()
    slot = old.hub_env[hub_store._prefix(A) + "SLOT"]
    sidecar = hub_store._path(user.state.config, A, slot)
    assert (sidecar.stat().st_mode & 0o077) == 0
    assert invented(A) not in sidecar.read_text()
    sidecar.write_text("[]")
    lost = hub(user)
    assert not service(lost)["enabled"] and not service(lost)["models"]
    verify(user, status=409)
    assert len(upstream.history) == 1


def test_development_demo_has_no_model_registry(paths, upstream):
    with open_client(create_app(paths, demonstration=True, accounts=FakeAccounts())) as c:
        sign_in(c)
        assert c.get(PREFIX + ROOT).status_code == 403
    assert not upstream.history


def test_owner_session_origins_and_extra_query(context, upstream):
    c = context.client
    assert c.get(PREFIX + ROOT).status_code == 401
    sign_in(c)
    assert c.get(PREFIX + ROOT + "?q=x").status_code == 422
    data = payload(context)
    for headers in [
        {"origin": "https://foreign.example.com"},
        {"sec-fetch-site": "cross-site"},
        {"X-Shizhi-Action": "0"},
    ]:
        assert c.post(PREFIX + ROOT + "/catalog", json=data, headers=headers).status_code == 403
    assert not upstream.history
