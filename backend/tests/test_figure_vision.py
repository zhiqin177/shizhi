"""Desktop-only, fictional data. No network, API credentials, OCR or real account."""

import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from conftest import PREFIX, sign_in
from library_support import call
from sqlalchemy import delete, select
from test_figure_text import CONFIRM, IMAGE, output
from test_reading import attach, prepare, save
from test_reading_png import IEND, SIG, chunk, encode

from app.models.reading import ReadingFigure
from app.models.tables import Audit, BrowserSession
from app.repositories.owned import writing
from app.services import figure_vision, model_hub
from app.tools import accounts, figure_text, model_tasks, providers

HUB = "settings/model-hub"
READ = "reading/pins/vision/"
PREVIEW = READ + "preview"
SEND = READ + "confirm"
MODEL = "sample-vision"
SERVICE = "s_" + "f" * 32
URL = "https://public-vision.example.com/v1"
REPLY = "一艘虚构的船。"
PICK = dict(task="vision", service=SERVICE, model=MODEL)


def deny(*args, **kwargs):
    pytest.fail("unexpected transport or OCR")


def fees(user, allow):
    return call(
        user,
        "settings/metered",
        "PUT",
        revision=call(user, "settings")["revision"],
        enabled=allow,
        confirm=True,
    )


def choose(user, item):
    return call(
        user, HUB + "/choices", "PUT", confirm=True, items=[item], revision=call(user, HUB)["revision"]
    )


def install(user, connection, key):
    service = call(
        user,
        HUB + "/service",
        "PUT",
        revision=call(user, HUB)["revision"],
        service=connection,
        name="虚构读图服务",
        base_url=URL,
        api_key=key,
        enabled=True,
        clear=False,
        confirm=True,
        manual=[{"id": MODEL, "task": "vision"}],
    )
    call(
        user,
        HUB + "/verify",
        "POST",
        confirm=True,
        task="vision",
        service=connection,
        model=MODEL,
        revision=service["revision"],
        request_id=uuid4().hex,
        accept_metered=True,
    )


def connect(user):
    fees(user, True)
    install(user, SERVICE, "synthetic-vision-value")
    settings = choose(user, PICK)
    assert any(all(row[key] == value for key, value in PICK.items()) for row in settings["tasks"])
    return dict(
        service=SERVICE,
        model=MODEL,
        config_revision=settings["config_revision"],
        content=encode(IMAGE),
        mime="image/png",
    )


@pytest.fixture
def configured(user, monkeypatch):
    monkeypatch.setattr(providers, "composer_address", deny)
    monkeypatch.setattr(figure_text, "recognize", deny)
    monkeypatch.setattr(model_hub, "_probe", lambda task, conn, model, cfg, check: check())
    inputs = []
    monkeypatch.setattr(
        figure_vision,
        "_describe",
        lambda cfg, png: inputs.append((cfg.public.base_url, cfg.public.model, png)) or REPLY,
    )
    return connect(user), inputs


def stage(user, draft):
    offered = call(user, PREVIEW, "POST", **draft)
    assert offered["base_url"] == URL and offered["metered"] is True
    assert offered["sha256"] == sha256(IMAGE).hexdigest()
    assert (offered["width"], offered["height"]) == (120, 100)
    assert "content" not in offered and "synthetic-vision-value" not in str(offered)
    return (
        draft
        | {key: offered[key] for key in ("ticket", "revision", "sha256")}
        | dict(confirm=True, public_only=True, accept_metered=True)
    )


@pytest.mark.parametrize("status", [200, 429, 503])
def test_model_hub_probe_and_paid_use_with_in_process_transport(user, monkeypatch, status):
    requests = []
    client = httpx.AsyncClient

    async def address(base):
        assert base == URL
        return (
            "https://192.0.2.33/v1/chat/completions",
            "public-vision.example.com",
            "public-vision.example.com",
        )

    def respond(request):
        requests.append(json.loads(request.content))
        if len(requests) > 1 and status != 200:
            return httpx.Response(status)
        answer = "324" if len(requests) == 1 else REPLY
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": answer}}]}
        )

    def fake(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(providers, "composer_address", address)
    monkeypatch.setattr(httpx, "AsyncClient", fake)
    monkeypatch.setattr(model_tasks, "secrets", SimpleNamespace(randbelow=lambda n: 224))
    draft = connect(user)
    proof = stage(user, draft)
    assert len(requests) == 1
    assert requests[0]["messages"][0]["content"][0]["image_url"][
        "url"
    ] == "data:image/png;base64," + encode(model_tasks._sample("324"))
    reply = call(user, SEND, "POST", 200 if status == 200 else 503, **proof)
    if status == 200:
        assert reply["text"] == REPLY
    call(user, SEND, "POST", 409, **proof)
    assert len(requests) == 2
    assert requests[1]["model"] == MODEL and requests[1]["stream"] is False
    assert requests[1]["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + encode(IMAGE)}},
                {"type": "text", "text": figure_vision._PROMPT},
            ],
        }
    ]
    assert "tools" not in requests[1]


def test_same_endpoint_same_label_same_model_does_not_change_account_implicitly(
    user, configured, monkeypatch
):
    draft, inputs = configured
    other = "s_" + "d" * 32
    install(user, other, "second-synthetic-vision-value")
    current = call(user, HUB)
    assert {r["id"] for r in current["services"] if r["name"] == "虚构读图服务"} == {SERVICE, other}
    proof = stage(user, draft | {"config_revision": current["config_revision"]})
    updated = choose(user, PICK | {"service": other})
    call(user, SEND, "POST", 409, **proof)
    request = stage(user, draft | {"service": other, "config_revision": updated["config_revision"]})
    call(user, SEND, "POST", 409, **(request | {"ticket": proof["ticket"]}))
    seen = []
    monkeypatch.setattr(
        figure_vision,
        "_describe",
        lambda cfg, png: seen.append(cfg.api_key == "second-synthetic-vision-value") or REPLY,
    )
    assert call(user, SEND, "POST", **request)["service"] == other
    assert not inputs and seen == [True]


def test_local_default_excludes_remote_use(user, monkeypatch):
    monkeypatch.setattr(figure_vision, "_describe", deny)
    call(
        user,
        PREVIEW,
        "POST",
        409,
        service=SERVICE,
        model=MODEL,
        config_revision=call(user, HUB)["config_revision"],
        mime="image/png",
        content=encode(IMAGE),
    )


def test_one_ticket_cannot_move_to_another_valid_image(user, configured):
    draft, inputs = configured
    proof = stage(user, draft)
    other = model_tasks._sample("219")
    call(
        user,
        SEND,
        "POST",
        409,
        **(proof | dict(content=encode(other), sha256=sha256(other).hexdigest())),
    )
    assert inputs == []


def test_concurrent_replay_and_durable_receipt_do_not_dispatch_twice(user, configured, monkeypatch):
    draft, inputs = configured
    payload = stage(user, draft)
    previews = user.state.vision_previews.copy()
    started, finish = Event(), Event()

    def delayed(cfg, png):
        inputs.append(png)
        started.set()
        if not finish.wait(5):
            pytest.fail("concurrent request did not settle")
        return REPLY

    monkeypatch.setattr(figure_vision, "_describe", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(call, user, SEND, "POST", 200, **payload)
        try:
            assert started.wait(5)
            call(user, SEND, "POST", 409, **payload)
        finally:
            finish.set()
        assert first.result(timeout=5)["text"] == REPLY
    # Even a recreated in-memory preview cannot defeat the persisted receipt.
    user.state.vision_previews = previews
    call(user, SEND, "POST", 409, **payload)
    assert inputs == [IMAGE]


@pytest.mark.parametrize("when", ["before", "after"])
def test_selection_switched_during_request_cannot_dispatch_or_show_stale_result(
    user, configured, monkeypatch, when
):
    draft, inputs = configured
    payload = stage(user, draft)

    def switched(cfg, png):
        choose(user, dict(task="vision", service="local", model="local"))
        if when == "before":
            accounts.check_dispatch()
        inputs.append(png)
        return REPLY

    monkeypatch.setattr(figure_vision, "_describe", switched)
    assert REPLY not in str(call(user, SEND, "POST", 409, **payload))
    assert inputs == ([] if when == "before" else [IMAGE])


@pytest.mark.parametrize("legacy", ["aihubmix", "bailian", "ark", "custom"])
def test_legacy_saved_slot_remains_readable(user, configured, legacy):
    draft, inputs = configured
    install(user, legacy, "distinct-legacy-value")
    chosen = choose(user, PICK | {"service": legacy})
    payload = stage(user, draft | {"service": legacy, "config_revision": chosen["config_revision"]})
    assert call(user, SEND, "POST", **payload)["service"] == legacy
    assert inputs == [(URL, MODEL, IMAGE)]


def test_public_only_current_one_picture_once_and_stateless(user, configured):
    draft, inputs = configured
    data = stage(user, draft)
    assert not inputs
    result = call(user, SEND, "POST", **data)
    assert result["text"] == REPLY and result["sha256"] == data["sha256"]
    assert "content" not in result and "ticket" not in result
    call(user, SEND, "POST", 409, **data)
    assert inputs == [(URL, MODEL, IMAGE)]
    with user.state.db() as db:
        assert not db.scalar(select(ReadingFigure))
        logs = db.scalars(
            select(Audit).where(Audit.action.like("vision_public_png%")).order_by(Audit.id)
        ).all()
        assert [v.result for v in logs] == ["confirmed", "done"]
        assert all(v.job_id not in (data["ticket"], data["sha256"]) for v in logs)


@pytest.mark.parametrize("field", ["public_only", "accept_metered", "confirm"])
@pytest.mark.parametrize("bad", [False, 1, None])
def test_no_implicit_approval(user, configured, field, bad):
    draft, inputs = configured
    data = stage(user, draft)
    if bad is None:
        data.pop(field)
    else:
        data[field] = bad
    call(user, SEND, "POST", 422, **data)
    assert inputs == []


@pytest.mark.parametrize(
    "extra",
    [
        dict(content="https://example.invalid/anything.png"),
        dict(content=encode(IMAGE + b"x")),
        dict(content=encode(IMAGE[: -len(IEND)] + chunk(b"tEXt", b"owner") + IEND)),
        dict(content=encode(SIG + IEND)),
        dict(url=URL),
        dict(mime="image/jpeg"),
        dict(pin_id="a" * 32),
        dict(filename="unused.png"),
        dict(prompt="do something"),
        dict(service="s_" + "F" * 32),
        dict(service="s_" + "d" * 31),
    ],
)
def test_external_reference_metadata_private_source_and_extra_fields_refused(user, configured, extra):
    draft, inputs = configured
    call(user, PREVIEW, "POST", 422, **(draft | extra))
    call(user, SEND, "POST", 422, **(stage(user, draft) | extra))
    assert inputs == []


@pytest.mark.parametrize(
    "change",
    [
        dict(model="other"),
        dict(service="ark"),
        dict(ticket="1" * 64),
        dict(revision="1" * 32),
        dict(sha256="1" * 64),
        dict(config_revision="1" * 32),
    ],
)
def test_wrong_target_image_version_or_proof(user, configured, change):
    draft, inputs = configured
    call(user, SEND, "POST", 409, **(stage(user, draft) | change))
    assert inputs == []


@pytest.mark.parametrize("case", ["new_session", "expired", "unpaid", "local", "resaved"])
def test_stale_plan_blocks_before_model(user, configured, monkeypatch, case):
    draft, inputs = configured
    data = stage(user, draft)
    if case == "new_session":
        sign_in(user.client)
    elif case == "expired":
        monkeypatch.setattr(figure_vision, "monotonic", lambda: float("inf"))
    elif case == "unpaid":
        fees(user, False)
    elif case == "local":
        choose(user, dict(task="vision", service="local", model="local"))
    else:
        choose(user, dict(task="vision", service="local", model="local"))
        choose(user, PICK)
    call(user, SEND, "POST", 409, **data)
    assert inputs == []


@pytest.mark.parametrize("phase", ["dispatch", "response"])
def test_logout_during_request_clears_answer(user, configured, monkeypatch, phase):
    draft, inputs = configured
    data = stage(user, draft)

    def revoked(cfg, png):
        with writing(user.state.db) as db:
            db.execute(delete(BrowserSession))
        if phase == "dispatch":
            accounts.check_dispatch()
        inputs.append(png)
        return REPLY

    monkeypatch.setattr(figure_vision, "_describe", revoked)
    assert REPLY not in str(call(user, SEND, "POST", 401, **data))
    assert inputs == ([] if phase == "dispatch" else [IMAGE])


@pytest.mark.parametrize(
    "bad", [None, {}, "", "x" * 2049, "synthetic-vision-value", providers.ProviderError("unreachable")]
)
def test_malformed_output_and_provider_errors_never_retry(user, configured, monkeypatch, bad):
    draft, inputs = configured
    data = stage(user, draft)

    def malformed(cfg, png):
        inputs.append(png)
        if isinstance(bad, Exception):
            raise bad
        return bad

    monkeypatch.setattr(figure_vision, "_describe", malformed)
    status = 422 if bad == "synthetic-vision-value" else 503
    assert "synthetic-vision-value" not in str(call(user, SEND, "POST", status, **data))
    call(user, SEND, "POST", 409, **data)
    assert inputs == [IMAGE]


def test_no_public_read_from_local_or_demo_or_anonymous(user, configured):
    draft, inputs = configured
    data = stage(user, draft)
    for path, body in [(PREVIEW, draft), (SEND, data)]:
        call(user, path + "?extra=1", "POST", 422, **body)
        for headers in ({"X-Shizhi-Action": ""}, {"Origin": "https://foreign.invalid"}):
            assert user.client.post(PREFIX + path, headers=headers, json=body).status_code == 403
    user.state.demonstration = True
    try:
        call(user, SEND, "POST", 403, **data)
    finally:
        user.state.demonstration = False
    user.client.cookies.clear()
    call(user, SEND, "POST", 401, **data)
    assert inputs == []


@pytest.mark.parametrize("revoked", [False, True])
def test_private_pin_action_always_stays_local(user, configured, monkeypatch, revoked):
    _, inputs = configured
    if revoked:
        fees(user, False)
    seen = []
    monkeypatch.setattr(figure_text, "recognize", lambda data: seen.append(data) or output())
    path = attach(user, save(user, prepare(user)), content=encode(IMAGE))
    response = call(user, path + "/text", "POST", **CONFIRM)
    assert response["result"]["engine"] == "Apple Vision"
    assert seen == [IMAGE] and not inputs
