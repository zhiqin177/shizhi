"""Fresh approvals use the new restrictive policy even when a v1 client pairs."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from library_support import call, consent, project, upload
from test_reading_devices import approve, approve_migrated, clients, packet, scanned, send

from app.models.phone_scope import PhoneScope, PhoneSummary
from app.repositories.owned import writing
from app.services import phones


@pytest.fixture
def pair(paths):
    with clients(paths) as current:
        yield current


def pair_phone(t, *, legacy=False):
    d = scanned(t)
    (approve_migrated if legacy else approve)(t, d)
    return d, "phones/" + d.id + "/scope"


def configure(t, route, prev, code=200, **overrides):
    return call(
        t,
        route,
        "PUT",
        code,
        **(dict(**consent(prev), public_news=True, research=True, projects=True) | overrides),
    )


def share(t, route, prev, source, summary="仅供核对的概括。", kind="research", code=200):
    return call(
        t,
        route + "/summaries",
        "POST",
        code,
        **consent(prev),
        kind=kind,
        source_id=source["id"],
        source_version=source["version"],
        summary=summary,
    )


def test_new_device_never_inherits_a_previous_grant(paths):
    with clients(paths) as t:
        e = upload(t, "试刊.md", "山脚南侧的样本来自纸质登记表。")["entry"]
        p = project(t, name="样本计划", stage="调研", next_step="走访南侧")
        a, route = pair_phone(t)
        b, secondary = pair_phone(t)
        initial = call(t, route)
        assert initial["public_news"] and not any(
            initial[k] for k in ("legacy", "projects", "research", "summaries")
        )
        share(t, route, initial, e, code=409)
        options = configure(t, route, initial)
        configure(t, route, initial, 409)
        assert not send(t, a)["actions"] and not send(t, a)["items"]
        first = share(t, route, options, p, "已开始核对反馈。", "projects")
        saved = share(t, route, first, e, "研究样本已收齐。")
        assert len(saved["summaries"]) == 2
        assert send(t, a)["actions"][0]["stage"] == "已开始核对反馈。"
        assert send(t, a)["items"][0]["excerpt"] == "研究样本已收齐。"
        assert {c["section"] for c in send(t, a, "feed")["items"]} == {"research", "product"}
        assert "样本计划" not in str(send(t, a)) and "纸质登记表" not in str(send(t, a, "feed"))
        assert call(t, secondary) == initial and not send(t, b, "feed")["items"]
        call(
            t,
            secondary + "/summaries/" + saved["summaries"][0]["id"],
            "DELETE",
            404,
            **consent(initial),
        )
    with clients(paths) as t:
        assert call(t, route) == saved
        assert len(send(t, a, "feed")["items"]) == 2
        off = configure(t, route, saved, research=False, projects=False, public_news=False)
        assert not send(t, a, "feed")["items"] and not off["summaries"]
        send(t, a, "read", 401, cutoff=1)
        assert not configure(t, route, off)["summaries"]
        call(t, "phones/" + a.id, "DELETE", confirm=True)
        send(t, a, "read", 401)
        assert call(t, secondary) == initial
        _, fresh = pair_phone(t)
        assert call(t, fresh) == initial


@pytest.mark.parametrize(
    "text",
    [
        "山脚南侧的样本来自纸质登记表。",
        "山脚南侧的样本",
        "a@example.test",
        "/Users/fiction/a",
        "C:\\My\\notes",
        "https://example.test",
        "有记录\u200b",
        "123456789012",
    ],
)
def test_never_pass_through_a_source_or_private_locator(pair, text):
    _, route = pair_phone(pair)
    saved = configure(pair, route, call(pair, route))
    entry = upload(pair, "调研.md", "山脚南侧的样本来自纸质登记表。")["entry"]
    share(pair, route, saved, entry, text, code=422)
    assert call(pair, route) == saved


@pytest.mark.parametrize("field", ["public_news", "research", "projects", "confirm", "legacy"])
def test_scope_fields_are_not_truthy_coercions(pair, field):
    _, route = pair_phone(pair)
    state = call(pair, route)
    configure(pair, route, state, 422, **{field: 1})
    assert call(pair, route) == state


def test_old_contract_can_only_be_narrowed(pair):
    work = project(pair, name="测试专案", next_step="细看")
    dev, route = pair_phone(pair, legacy=True)
    old = call(pair, route)
    assert old["legacy"] and send(pair, dev)["actions"][0]["name"] == work["name"]
    new = configure(pair, route, old)
    assert not new["legacy"] and not send(pair, dev)["actions"]
    configure(pair, route, new, 422, legacy=True)
    with writing(pair.state.db) as db:
        db.delete(db.get(PhoneScope, dev.id))
    send(pair, dev, "read", 401)


@pytest.mark.parametrize("mode", ["read", "feed"])
@pytest.mark.parametrize("withdraw", ["source", "permission", "summary", "device"])
def test_outstanding_read_cannot_outrun_withdrawal(pair, monkeypatch, mode, withdraw):
    dev, route = pair_phone(pair)
    e = upload(pair, "测试.md", "仅供核对的原话。")["entry"]
    saved = share(pair, route, configure(pair, route, call(pair, route)), e, "本轮记录已整理。")
    observed, release = Event(), Event()
    fn = "reading" if mode == "read" else "feed"
    inner = getattr(phones, fn)

    def pause(*args, **kwargs):
        result = inner(*args, **kwargs)
        observed.set()
        assert release.wait(8)
        return result

    monkeypatch.setattr(phones, fn, pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(pair.phone.post, "/api/v1/reading", json=packet(dev, mode))
        try:
            assert observed.wait(5)
            if withdraw == "source":
                call(pair, "library/" + e["id"], "PATCH", **consent(e), body="修改后的原话。")
            elif withdraw == "permission":
                configure(pair, route, saved, research=False)
            elif withdraw == "summary":
                call(
                    pair,
                    route + "/summaries/" + saved["summaries"][0]["id"],
                    "DELETE",
                    **consent(saved),
                )
            else:
                call(pair, "phones/" + dev.id, "DELETE", confirm=True)
        finally:
            release.set()
        assert result.result().status_code == 401
        if withdraw != "device":
            assert not call(pair, route)["summaries"]
        if withdraw != "source":
            with pair.state.db() as db:
                assert not db.query(PhoneSummary).count()
