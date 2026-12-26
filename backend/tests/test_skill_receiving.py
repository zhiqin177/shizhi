"""Local SQLite handoffs. No listeners, network adapters, real mailboxes or models."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from itertools import permutations
from types import SimpleNamespace

import pytest
from conftest import open_client, sign_in
from library_support import call, consent, project

from app.api.routes import logged_in
from app.core.config import OWNER, Paths
from app.core.errors import AppError
from app.main import create_app
from app.models.skill_receiving import LocalFragment
from app.repositories.owned import writing
from app.services import skill_receiving as delivery
from app.services import skill_tasks as tasks
from app.services.phones import snapshot

SKILL = "open-technology"
BOX = tasks.Mailbox(OWNER, "specialist", "fiction-research", None)
GRANT = delivery.Receiver(BOX, "first")
OTHER = replace(GRANT, generation="second")


@contextmanager
def local(root, *receivers):
    paths = Paths(root / "isolated/data", root / "isolated/.env")
    app = create_app(
        paths,
        accounts=object(),
        skill_receivers=receivers,
        generate=lambda *_: pytest.fail("manual receipt tried to use a model"),
    )
    with open_client(app) as client:
        sign_in(client)
        yield SimpleNamespace(state=app.state, client=client)


@pytest.fixture
def t(tmp_path):
    with local(tmp_path, GRANT) as t:
        enable(t)
        yield t


def enable(t, enabled=True, skill=SKILL):
    row = next(r for r in call(t, "skills") if r["skill"] == skill)
    return call(t, "skills/" + skill, "PUT", **consent(row), enabled=enabled)


def prepare(t):
    setting = next(r for r in call(t, "skills") if r["skill"] == SKILL)
    return call(
        t,
        "skill-tasks",
        "POST",
        201,
        **consent(setting),
        skill=SKILL,
        role=BOX.role,
        target=BOX.target,
        public_only=True,
        subject="虚构松针目录",
    )


def route(task):
    return "skill-tasks/" + task["id"]


def put(t, task, status=200):
    return call(
        t,
        route(task) + "/parts",
        "POST",
        status,
        confirm=True,
        task_id=task["id"],
        role=BOX.role,
        target=BOX.target,
        part=1,
        total=3,
        quote="手工回填",
        locator="手工附件",
    )


def dispatch(t, task):
    path = route(task) + "/delivery"
    p = call(t, path)
    assert p["state"] == "draft" and not p["sent"]
    q = call(t, path, "POST", **consent(p), binding=p["binding"])
    assert q["state"] == "queued" and not q["sent"]
    assert q["instruction"] == task["instruction"] and p["binding"] == q["binding"]
    return q


def read(t, q, receiver=GRANT):
    return delivery.read_local(t.state, receiver, q["task_id"])


def sign(t, q, receiver=GRANT):
    return delivery.acknowledge(t.state, receiver, q["task_id"], q["binding"])


def signed(t):
    task = prepare(t)
    q = dispatch(t, task)
    assert read(t, q).model_dump() == q
    assert sign(t, q)
    return task, q


def offer(t, q, part=1, quote=None, receiver=GRANT, **updates):
    fields = dict(part=part, total=3, quote=quote or f"虚构原文第{part}段。", locator=f"页 {part}")
    return delivery.offer(t.state, receiver, q["task_id"], q["binding"], **(fields | updates))


def incoming(task, slot):
    return route(task) + "/delivery/incoming/" + slot


def release(t, task, slot):
    path = incoming(task, slot)
    p = call(t, path)
    return call(t, path, "POST", confirm=True, binding=p["binding"])["progress"]


@pytest.mark.parametrize("order", list(permutations([1, 2, 3])))
def test_receive_correction_replay_revoke(t, order):
    task, q = signed(t)
    path = route(task)
    assert read(t, q) is None and not sign(t, q)
    assert call(t, path + "/delivery")["state"] == "received"
    for n, part in enumerate(order):
        slot = offer(t, q, part)
        assert call(t, path + "/delivery/incoming") == [slot]
        assert call(t, path + "/progress")["received"] == n
        result = release(t, task, slot)
        assert result["received"] == n + 1 and result["complete"] == (n == 2)

    correction = offer(t, q, 2, "勘误后为 14 条。")
    assert release(t, task, correction)["conflict"]
    call(t, path + "/parts/2", status=409)
    conflict = path + "/disputes/2"
    dispute = call(t, conflict)
    assert dispute["original"]["quote"] == "虚构原文第2段。"
    assert dispute["incoming"]["quote"] == "勘误后为 14 条。"
    choice = "original" if order[0] < order[1] else "incoming"
    result = call(t, conflict, "POST", choice=choice, **consent(dispute))
    assert result["complete"]
    offer(t, q, 2)
    offer(t, q, 2, "勘误后为 14 条。")
    assert call(t, path + "/delivery/incoming") == []
    assert call(t, path + "/parts/2")["quote"] == dispute[choice]["quote"]
    held = offer(t, q, 2, "还未核对。")
    call(t, path, "DELETE", **consent(q))
    call(t, incoming(task, held), status=409)
    call(t, path + "/parts/2", status=409)
    with pytest.raises(AppError):
        offer(t, q, 2, "迟到的回报。")


def test_early_offer_changed_binding_wrong_recipient_and_manual_paste(t):
    task = prepare(t)
    path = route(task) + "/delivery"
    p = call(t, path)
    data = dict(**consent(p), binding=p["binding"])
    for change in ({"confirm": False}, {"confirm": 1}, {"received": True}, {"target": BOX.target}):
        call(t, path, "POST", 422, **(data | change))
    call(t, path, "POST", 409, **(data | {"binding": "b" * 64}))
    q = dispatch(t, task)
    call(t, path, "POST", 409, **data)
    with pytest.raises(AppError):
        offer(t, q)
    with pytest.raises(AppError):
        sign(t, q | {"binding": "x" * 64})
    for grant in (replace(GRANT), OTHER, replace(GRANT, box=replace(BOX, owner="other"))):
        with pytest.raises(AppError):
            read(t, q, grant)
        with pytest.raises(AppError):
            sign(t, q, grant)
    assert call(t, path)["state"] == "queued"
    assert put(t, task, 409)["error"]["code"] == "receiver_only"
    assert sign(t, q)
    with pytest.raises(AppError):
        offer(t, q, receiver=replace(GRANT))
    assert put(t, task, 409)["error"]["code"] == "receiver_only"


@pytest.mark.parametrize(
    "receivers",
    [
        (),
        (GRANT, GRANT),
        (GRANT, OTHER),
        (replace(GRANT, generation=" "),),
        (replace(GRANT, box=replace(BOX, owner="other")),),
        (replace(GRANT, box=replace(BOX, target="other")),),
        (replace(GRANT, box=replace(BOX, role="coordinator")),),
        (replace(GRANT, box=replace(BOX, project_id="a" * 32)),),
    ],
)
def test_missing_ambiguous_or_mismatched_recipient_keeps_manual_mode(t, receivers):
    task = prepare(t)
    t.state.skill_receivers = receivers
    path = route(task) + "/delivery"
    p = call(t, path)
    assert p["binding"] is None and not p["sent"] and "未代发" in p["notice"]
    call(t, path, "POST", 403, **consent(p), binding="a" * 64)
    assert put(t, task)["received"] == 1
    t.state.skill_receivers = (GRANT,)
    p = call(t, path)
    call(t, path, "POST", 409, **consent(p), binding=p["binding"])


def test_writes_atomic_retries_and_original_confirmation(t):
    task, q = signed(t)
    slot = offer(t, q)
    path = incoming(task, slot)
    p = call(t, path)
    call(t, path, "POST", 422, confirm=False, binding=p["binding"])
    call(t, path, "POST", 422, confirm=True, binding=p["binding"], quote="改写")
    call(t, path, "POST", 409, confirm=True, binding=q["binding"])
    other, _ = signed(t)
    call(t, incoming(other, slot), status=409)
    assert call(t, route(task) + "/progress")["received"] == 0
    with writing(t.state.db) as db:
        row = db.get(LocalFragment, slot)
        raw = row.body
        row.body = raw.replace("虚构", "改写")
    call(t, path, status=409)
    call(t, path, "POST", 409, confirm=True, binding=p["binding"])
    with writing(t.state.db) as db:
        db.get(LocalFragment, slot).body = raw
    assert release(t, task, slot)["received"] == 1
    assert call(t, path, "POST", confirm=True, binding=p["binding"]) == {
        "duplicate": True,
        "progress": None,
    }
    with snapshot(t.state.db) as db:
        assert db.get(LocalFragment, slot).body is None


def test_restart_before_after_ack_and_before_after_approval(tmp_path):
    with local(tmp_path, GRANT) as t:
        enable(t)
        task = prepare(t)
        q = dispatch(t, task)
        assert read(t, q).model_dump() == q
    fresh = replace(GRANT)
    with local(tmp_path, fresh) as t:
        with pytest.raises(AppError):
            read(t, q)
        assert read(t, q, fresh).model_dump() == q
        assert sign(t, q, fresh)
        slot = offer(t, q, receiver=fresh)
    with local(tmp_path, GRANT) as t:
        assert read(t, q) is None and not sign(t, q)
        assert offer(t, q) == slot
        assert release(t, task, slot)["received"] == 1
    with local(tmp_path, GRANT) as t:
        assert offer(t, q) == slot
        assert call(t, route(task) + "/progress")["received"] == 1
        assert not call(t, route(task) + "/delivery/incoming")


def test_parallel_ack_and_replayed_offer_are_one(t):
    task = prepare(t)
    q = dispatch(t, task)
    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(lambda _: sign(t, q), range(6))) == 1
        slots = set(pool.map(lambda _: offer(t, q), range(6)))
    assert len(slots) == 1
    assert call(t, route(task) + "/delivery/incoming") == list(slots)


def test_foreign_owner_anonymous_and_rotated_generation(t):
    task, q = signed(t)
    slot = offer(t, q)
    path = incoming(task, slot)
    p = call(t, path)
    t.client.app.dependency_overrides[logged_in] = lambda: "other"
    try:
        call(t, path, status=404)
        call(t, path, "POST", 404, confirm=True, binding=p["binding"])
    finally:
        t.client.app.dependency_overrides.pop(logged_in)
    t.client.cookies.clear()
    call(t, path, status=401)
    sign_in(t.client)
    for grants in ((), (OTHER,)):
        t.state.skill_receivers = grants
        call(t, path, status=409)
        call(t, path, "POST", 409, confirm=True, binding=p["binding"])
        with pytest.raises(AppError):
            offer(t, q, receiver=OTHER)
    assert not call(t, route(task) + "/progress")["received"]


def test_sensitive_and_invalid_payloads_not_staged(t):
    task, q = signed(t)
    for change in ({"part": 4}, {"quote": t.state.config.read().invite}, {"locator": "a\nb"}):
        with pytest.raises(AppError):
            offer(t, q, **change)
    assert not call(t, route(task) + "/delivery/incoming")


def test_reenable_cannot_reactivate_pending_approval(t):
    task, q = signed(t)
    path = incoming(task, offer(t, q))
    p = call(t, path)
    enable(t, False)
    enable(t)
    call(t, path, "POST", 409, confirm=True, binding=p["binding"])
    with pytest.raises(AppError):
        offer(t, q)
    assert not call(t, "skill-tasks")


def test_project_version_change_blocks_claim(t):
    pr = project(t)
    grant = delivery.Receiver(tasks.Mailbox(OWNER, "orca", "orca-test", pr["id"]), "first")
    t.state.skill_receivers = (grant,)
    row = enable(t, skill="project-progress")
    task = call(
        t,
        "skill-tasks",
        "POST",
        201,
        **consent(row),
        skill="project-progress",
        role="orca",
        target=grant.box.target,
        project_id=pr["id"],
        project_version=pr["version"],
    )
    q = dispatch(t, task)
    assert read(t, q, grant)
    call(t, "projects/" + pr["id"], "PATCH", state="paused", **consent(pr))
    with pytest.raises(AppError):
        sign(t, q, grant)
    call(t, route(task) + "/delivery", status=409)


def test_old_queue_cannot_claim_new_task_or_the_reverse(t):
    old = prepare(t)
    t.state.skill_mailboxes = (BOX,)
    call(t, route(old) + "/queue", "POST", role=BOX.role, target=BOX.target, **consent(old))
    task = prepare(t)
    q = dispatch(t, task)
    assert delivery.waiting(t.state, GRANT) == [task["id"]]
    assert delivery.waiting(t.state, replace(GRANT)) == []
    with snapshot(t.state.db) as db:
        assert [r.id for r in tasks.pending(db, BOX, (BOX,))] == [old["id"]]
    assert put(t, old)["received"] == 1
    assert sign(t, q)
    assert not delivery.waiting(t.state, GRANT)
    with pytest.raises(AppError):
        read(t, q | {"task_id": old["id"]})


def test_legacy_instance_does_not_install_receiver(paths):
    app = create_app(paths, accounts=object(), skill_receivers=(GRANT,))
    with open_client(app):
        assert not app.state.skill_receivers


def test_ignore_proposal_is_not_approval_and_replay_stays_hidden(t):
    task, q = signed(t)
    slot = offer(t, q)
    path = incoming(task, slot)
    p = call(t, path)
    call(t, path, "DELETE", 409, confirm=True, binding=q["binding"])
    call(t, path, "DELETE", 422, confirm=False, binding=p["binding"])
    assert call(t, path, "DELETE", confirm=True, binding=p["binding"])["removed"]
    assert offer(t, q) == slot
    assert not call(t, route(task) + "/delivery/incoming")
    assert (
        call(t, path, "POST", 409, confirm=True, binding=p["binding"])["error"]["code"]
        == "discarded_fragment"
    )
    assert not call(t, route(task) + "/progress")["received"]
    with snapshot(t.state.db) as db:
        row = db.get(LocalFragment, slot)
        assert row.body is None and row.discarded_at is not None
    renewed = offer(t, q, quote="另有已核对的新内容。")
    reviewed = call(t, incoming(task, renewed))
    assert release(t, task, renewed)["received"] == 1
    call(t, incoming(task, renewed), "DELETE", 409, confirm=True, binding=reviewed["binding"])


def test_invalid_receiver_body_and_list_offset(t):
    task, q = signed(t)
    for field in ({"part": True}, {"total": "2"}, {"locator": ""}, {"quote": "字" * 65537}):
        with pytest.raises(AppError) as err:
            offer(t, q, **field)
        assert err.value.code == "invalid_fragment"
    slots = {offer(t, q, i) for i in (1, 2, 3)}
    path = route(task) + "/delivery/incoming"
    observed = call(t, path)
    assert slots == set(observed)
    assert call(t, path, offset=1) == observed[1:]
    call(t, path, status=422, offset=-1)
