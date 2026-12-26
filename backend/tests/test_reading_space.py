"""Temporary signed-in HTTP sessions, synthetic material and no audio or provider."""

from uuid import uuid4

import pytest
from library_support import call, consent
from test_companion import BODY, QUESTION, QUOTE, begin, path, positions, show
from test_research_replay import offline

from app.api.routes import logged_in
from app.core.config import OWNER
from app.models.briefs import Phone
from app.models.library import Source, now_ms
from app.repositories.owned import writing

ROOT = "reading/space"
SET = ROOT + "/settings"
HISTORY = ROOT + "/sessions"
ACTIVE = HISTORY + "/current"
INPUT = HISTORY + "/input"
OPEN = HISTORY + "/open"
PERM = ROOT + "/permissions"


def question(target, version=1, **more):
    data = dict(
        version=version,
        confirm=True,
        question=QUESTION,
        request_id=uuid4().hex,
        scope="paragraph",
        mode="text",
    )
    if "pin_id" in target:
        data.update(target)
    else:
        data.update(dialogue_id=target["id"], dialogue_version=target["version"])
    return data | more


def select(card, version):
    return dict(dialogue_id=card["id"], dialogue_version=card["version"], confirm=True, version=version)


def test_saved_settings_and_session_survive_two_reopens(paths):
    with offline(paths) as u:
        initial = call(u, SET)
        assert initial["preferences"] == initial["defaults"]
        assert not call(u, ACTIVE)["dialogue"]
        prefs = dict(
            font="serif",
            font_size=23,
            line_height=2,
            paper="custom",
            custom_color="#001122",
            theme="light",
        )
        p = call(u, SET + "/preview", "POST", preferences=prefs)
        assert p["preview"]["background"] == "#001122" and p["preview"]["foreground"] == "#FFFFFF"
        assert call(u, SET) == initial
        updated = call(u, SET, "PUT", preferences=prefs, **consent(initial))
        assert updated["preferences"] == prefs
        call(u, SET + "/reset", "POST", 409, **consent(initial))
        _, a, b = positions(u)
        start = question(b)
        first = call(u, INPUT, "POST", **start)
        assert first["dialogue"]["pin"]["span"]["start"] == BODY.rindex(QUOTE)
        assert first["dialogue"]["turns"][0]["citation"]["quote"] == "四人去剧场。"
        assert first["sources"] and first["title"]
        call(u, INPUT, "POST", 409, **start)
        assert len(call(u, HISTORY)["items"]) == 1
    with offline(paths) as u:
        assert call(u, SET) == updated
        assert call(u, ACTIVE) == first
        second = call(
            u,
            INPUT,
            "POST",
            **question(
                a, first["version"], mode="transcript", transcript_confirmed=True, scope="selection"
            ),
        )
        assert second["dialogue"]["pin"]["span"]["start"] == BODY.index(QUOTE)
        assert second["dialogue"]["turns"][0]["citation"]["quote"] == QUOTE
        assert second["dialogue"]["processing"] == "local"
        part = call(u, HISTORY, limit=1)
        assert part["more"] and part["current_id"] == second["dialogue"]["id"]
        assert call(u, HISTORY, offset=1, limit=1)["items"][0]["id"] == first["dialogue"]["id"]
        call(u, INPUT, "POST", 409, **question(first["dialogue"], second["version"]))
        call(u, OPEN, "POST", 409, **select(first["dialogue"], first["version"]))
        switched = call(u, OPEN, "POST", **select(first["dialogue"], second["version"]))
        assert switched["dialogue"] == first["dialogue"]
        third = call(
            u,
            INPUT,
            "POST",
            **question(
                switched["dialogue"], switched["version"], scope="follow_up", question="有什么局限？"
            ),
        )
        assert third["dialogue"]["turns"][1]["citation"]["quote"] == "没有晴天样本，无法确认天气影响。"
        assert call(u, ACTIVE, limit=1)["dialogue"]["more"]
        dark = call(u, SET, "PUT", preferences=prefs | dict(theme="dark"), **consent(updated))
        assert dark["preview"]["foreground"] == "#FFFFFF"
        assert dark["preferences"]["custom_color"] == prefs["custom_color"]
    with offline(paths) as u:
        assert call(u, ACTIVE) == third and call(u, SET) == dark
        assert call(u, SET + "/reset", "POST", **consent(dark))["preferences"] == initial["defaults"]
        call(u, path(third["dialogue"]), "DELETE", **consent(third["dialogue"]))
        assert call(u, ACTIVE)["dialogue"] is None
        assert len(call(u, HISTORY)["items"]) == 1


@pytest.mark.parametrize(
    "change",
    [
        dict(mode="transcript"),
        dict(mode="transcript", transcript_confirmed=1),
        dict(transcript_confirmed=True),
        dict(mode="audio"),
        dict(audio="test"),
        dict(confirm=1),
        dict(confirm=False),
        dict(question="    "),
        dict(provider="deepseek"),
        dict(pin_version=None),
        dict(question="x" * 141),
        dict(question="x\ny"),
        dict(dialogue_id=uuid4().hex, dialogue_version=1),
        dict(reference={"id": "x"}),
    ],
)
def test_no_audio_unconfirmed_transcript_or_forged_inputs(user, change):
    _, a, _ = positions(user)
    call(user, INPUT, "POST", 422, **(question(a) | change))
    assert not call(user, HISTORY)["items"] and not user.calls and not user.accounts.calls


@pytest.mark.parametrize(
    "value",
    [
        dict(font="url(bad)"),
        dict(custom_color="#000;"),
        dict(paper="local"),
        dict(theme="auto"),
        dict(font_size=True),
        dict(font_size=37),
        dict(line_height=0),
        dict(line_height="1.5"),
        dict(font_size=2),
        dict(recording=True),
    ],
)
def test_settings_accept_only_known_styles(user, value):
    baseline = call(user, SET)
    call(user, SET, "PUT", 422, preferences=value, **consent(baseline))
    call(user, SET + "/preview", "POST", 422, preferences=value)
    assert call(user, SET) == baseline


def test_no_stale_quote_in_history_or_overwritten_draft(user):
    entry, a, _ = positions(user)
    old = begin(user, a, draft="保留这句")
    opened = call(user, OPEN, "POST", **select(old, 1))
    call(user, INPUT, "POST", 409, **question(old, opened["version"]))
    assert show(user, old)["draft"] == "保留这句"
    call(user, "library/" + entry["id"], "PATCH", body="材料有变。", **consent(entry))
    call(user, ACTIVE, status=409)
    history = call(user, HISTORY)
    assert not history["items"][0]["available"] and "保留这句" not in str(history)
    call(user, OPEN, "POST", 409, **select(old, opened["version"]))


def test_manual_selection_keeps_originals_out_of_scope(user):
    _, _, b = positions(user, manual=True)
    active = call(user, INPUT, "POST", **question(b, scope="source"))
    assert active["dialogue"]["pin"]["kind"] == "manual"
    assert not active["sources"] and not active["dialogue"]["turns"][0]["sources"]


def test_permission_ledger_read_only_owned_and_redacted(user):
    with writing(user.state.db) as db:
        for idx, (owner, enabled) in enumerate(((OWNER, True), (OWNER, False), ("other", True))):
            db.add(
                Source(
                    owner_id=owner,
                    kind="reports",
                    identity=str(idx),
                    enabled=enabled,
                    label="/private/hidden" if idx == 0 else ("停用目录" if idx == 1 else "外人"),
                    location="/private/hidden",
                )
            )
        db.add(
            Phone(
                owner_id=OWNER, label="已撤销的手机", expires_at=now_ms() + 60000, revoked_at=now_ms()
            )
        )
    ledger = call(user, PERM)
    assert "外人" not in str(ledger) and "/private" not in str(ledger)
    assert [r["label"] for r in ledger["allowed"] if r["key"].startswith("source.")] == ["本机来源"]
    assert {"已撤销的手机", "停用目录", "录制声音", "手机修改资料和设置"} <= {
        r["label"] for r in ledger["blocked"]
    }
    assert ledger == call(user, PERM)
    assert user.client.put("/api/v1/" + PERM, json={"enable": True}).status_code == 405
    assert not user.calls and not user.accounts.calls


def test_foreign_pin_and_version_never_open(user):
    _, a, _ = positions(user)
    card = call(user, INPUT, "POST", **question(a))["dialogue"]
    overrides = user.client.app.dependency_overrides
    overrides[logged_in] = lambda: "other"
    try:
        call(user, OPEN, "POST", 401, **select(card, 1))
        call(user, INPUT, "POST", 401, **question(a))
    finally:
        overrides.clear()
    assert len(call(user, HISTORY)["items"]) == 1


@pytest.mark.parametrize("route", [SET, HISTORY, ACTIVE, PERM])
def test_no_anonymous_reads(context, route):
    call(context, route, status=401)


def test_device_route_has_no_settings_or_chat_write(paths):
    from test_reading_devices import clients

    with clients(paths) as pair:
        for route, verb in [(HISTORY, "GET"), (SET, "PUT"), (INPUT, "POST"), (PERM, "GET")]:
            result = pair.phone.request(verb, "/api/v1/" + route, json={"confirm": True})
            assert result.status_code in (401, 403, 404, 405)
        assert call(pair, SET)["version"] == 1


def test_permission_list_tracks_real_skill_switch(user):
    scope = "skill.research-recall"
    before = call(user, PERM)
    assert sum(r["key"].startswith("skill.") for r in before["blocked"]) == 6
    assert any(r["key"] == scope for r in before["blocked"])
    call(user, "skills/research-recall", "PUT", confirm=True, version=1, enabled=True)
    after = call(user, PERM)
    assert any(r["key"] == scope for r in after["allowed"])
    assert any(r["key"] == "upload" for r in after["blocked"])
    assert not user.calls and not user.accounts.calls


TOPICS = HISTORY + "/topics"


def test_topics_same_article_switch_reopen_draft_and_edited_source(paths):
    from test_companion import draft

    with offline(paths) as t:
        entry, a, b = positions(t)
        one = call(t, INPUT, "POST", **question(b))
        previous = one["dialogue"]
        two = call(
            t,
            INPUT,
            "POST",
            **question(previous, one["version"], scope="follow_up", question="有什么局限？"),
        )
        note = draft(t, two["dialogue"], "这是还没有发出的文字")
        other = call(
            t,
            INPUT,
            "POST",
            **question(a, two["version"], question="选的这句是什么？", scope="selection"),
        )
        page = call(t, TOPICS)
        cards = {r["id"]: r for r in page["items"]}
        old, new = cards[note["id"]], cards[other["dialogue"]["id"]]
        assert old["title"] == new["title"] and old["first_question"] == QUESTION
        assert old["latest_question"] == "有什么局限？" and new["first_question"] == "选的这句是什么？"
        assert old["has_draft"] and "还没有发出" not in str(cards)
        assert not old["current"] and new["current"]
        assert call(t, TOPICS, limit=1)["more"]
        assert call(t, TOPICS, limit=1, offset=1)["items"] == page["items"][1:]
        saved = call(t, OPEN, "POST", **select(old, page["version"]))
        assert saved["dialogue"]["draft"] == "这是还没有发出的文字"
    with offline(paths) as t:
        assert call(t, ACTIVE) == saved
        assert [r["id"] for r in call(t, TOPICS)["items"] if r["current"]] == [old["id"]]
        call(t, "library/" + entry["id"], "PATCH", body="时段已调整。", **consent(entry))
    with offline(paths) as t:
        unseen = call(t, TOPICS)
        assert len(unseen["items"]) == 2
        assert not any(r["available"] or r["current"] or r["has_draft"] for r in unseen["items"])
        assert all(not r["first_question"] and not r["latest_question"] for r in unseen["items"])
        assert old["title"] not in str(unseen) and QUESTION not in str(unseen)
        call(t, OPEN, "POST", 409, **select(old, unseen["version"]))
        call(t, ACTIVE, status=409)


def test_topics_only_show_verified_submitted_questions(user):
    from sqlalchemy import update

    from app.models.companion import Dialogue, ReadingTurn

    _, a, b = positions(user)
    begin(user, a, draft="只保留未发草稿")
    card = call(user, TOPICS)["items"][0]
    assert card["available"] and card["has_draft"] and "未发草稿" not in str(card)
    long = "逐句核对这处看图人数" * 7
    sent = call(user, INPUT, "POST", **question(b, question=long))
    item = next(r for r in call(user, TOPICS)["items"] if r["current"])
    assert item["first_question"] == long[:16] and item["latest_question"] == long[:48]
    with writing(user.state.db) as db:
        db.execute(update(ReadingTurn).values(question="被替换的原问题"))
        db.execute(update(Dialogue).where(Dialogue.id == card["id"]).values(owner_id="other"))
    page = call(user, TOPICS)
    assert len(page["items"]) == 1 and not page["items"][0]["available"]
    assert page["items"][0]["id"] == sent["dialogue"]["id"]
    assert "被替换" not in str(page) and "看图人数" not in str(page)
    assert not user.calls and not user.accounts.calls


def test_topic_rechecks_before_return(user, monkeypatch):
    from sqlalchemy import update

    from app.models.companion import ReadingTurn
    from app.services import reading_space

    _, a, _ = positions(user)
    call(user, INPUT, "POST", **question(a))
    original = reading_space.topics

    def replace(*args):
        result = original(*args)
        with writing(user.state.db) as db:
            db.execute(update(ReadingTurn).values(question="变动"))
        return result

    monkeypatch.setattr(reading_space, "topics", replace)
    call(user, TOPICS, status=409)


def test_topics_and_location_not_on_device(paths):
    from test_reading_devices import clients

    with clients(paths) as pair:
        for route, verb in [(TOPICS, "GET"), ("reading/history/locate", "POST")]:
            result = pair.phone.request(verb, "/api/v1/" + route, json={"key": "entry:" + "a" * 32})
            assert result.status_code in (401, 403, 404, 405)


def test_topics_unauthenticated(context):
    call(context, TOPICS, status=401)
