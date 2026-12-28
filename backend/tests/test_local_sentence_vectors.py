"""Real local API with synthetic passages and a strict substitute for Apple Natural Language."""

import json
import subprocess
from unittest.mock import Mock

import pytest
from library_support import call, project, upload
from test_ask_candidates import FEE, WHEN, Q
from test_library_ask import ASK, QUESTION, REF, A, B, add, ask
from test_model_choices import items, pick
from test_project_topics import link
from test_research_replay import offline

from app.core.errors import AppError
from app.services import model_choices
from app.tools import sentence_vectors as nl

META = {"revision": 5, "dimension": 512}


@pytest.fixture
def engine(monkeypatch):
    requests = []

    def mock(mode, payload=b""):
        if mode == "--check":
            assert not payload
            return dict(META)
        assert mode == "--distances" and len(payload) <= 131072
        data = json.loads(payload)
        assert set(data) == {"revision", "dimension", "query", "rows"}
        assert data["revision"] == 5 and data["dimension"] == 512
        assert 1 <= len(data["rows"]) <= 36
        requests.append(data)
        # Earlier exact references are farther, to force a visible reordering.
        return dict(META, distances=[1 / (i + 1) for i in range(len(data["rows"]))])

    monkeypatch.setattr(nl, "_request", mock)
    monkeypatch.setattr(model_choices, "ocr_available", lambda: False)
    return requests


def test_only_locally_reported_capabilities_and_explicit_tasks(user, engine):
    for task in ["retrieval", "rerank"]:
        option = next(o for o in items(user)[task]["options"] if o["key"] == "embedding")
        assert option["selectable"] and "512 维" in option["model"]
        pick(user, task, "embedding", status=422, confirm=False)
        first = pick(user, task, "embedding")
        assert first["selected"] == "embedding" and not first["needs_confirmation"]
        pick(user, task, "embedding", status=409)
    for task in ["text", "vision"]:
        pick(user, task, "embedding", status=409)
    assert not engine and not user.accounts.calls and not user.calls


def test_supplement_preserves_preexisting_reference_and_rechecks_long_tail(paths, engine):
    with offline(paths) as t:
        state = t.client.app.state
        generator = Mock(wraps=state.agent.generate)
        state.agent.generate = generator
        upload(t, "虚构材料.md", FEE + "春山🍁。" * 880 + WHEN)
        base = ask(t, Q)
        assert [x["quote"] for x in base["items"]] == [FEE]
        pref = pick(t, "retrieval", "embedding")
        assert not engine
        extra = ask(t, Q)
        assert extra["status"] == "partial" and extra["items"][0] == base["items"][0]
        assert [x["quote"] for x in extra["items"]] == [FEE, WHEN]
        assert engine[-1]["query"] == Q and engine[-1]["rows"] == [WHEN]
        for item in extra["items"]:
            receipt = call(t, REF, "POST", **item)
            assert receipt["body"][item["start"] : item["end"]] == item["quote"]
        assert not state.accounts.calls
        generator.assert_not_called()
    with offline(paths) as t:
        assert items(t)["retrieval"] == pref
        generator = Mock(wraps=t.client.app.state.agent.generate)
        t.client.app.state.agent.generate = generator
        assert ask(t, Q) == extra
        pick(t, "retrieval", "off", pref["version"])
        assert ask(t, Q) == base
        assert len(engine) == 2
        generator.assert_not_called()


@pytest.mark.parametrize("conflict", [False, True])
def test_reordering_changes_only_the_order_and_keeps_conflicts(user, engine, conflict):
    if conflict:
        add(user, "记录甲写道昨晚报时钟响了五声。", "记录乙写道昨晚报时钟响了七声。")
        q = "昨晚报时钟响了五声还是七声？"
    else:
        add(user, A, B)
        q = QUESTION
    before = ask(user, q)
    assert len(before["items"]) == 2 and before["status"] == ("conflict" if conflict else "evidence")
    pick(user, "rerank", "embedding")
    assert ask(user, q) == dict(before, items=list(reversed(before["items"])))
    assert engine[0]["rows"] == [x["quote"] for x in before["items"]]
    assert not user.accounts.calls and not user.calls


def test_equal_distances_never_change_ties(user, engine, monkeypatch):
    add(user, A, B)
    before = ask(user)
    pick(user, "rerank", "embedding")
    fake = nl._request

    def stable(mode, payload=b""):
        result = fake(mode, payload)
        if mode == "--distances":
            result["distances"] = [0.5] * 2
        return result

    monkeypatch.setattr(nl, "_request", stable)
    assert ask(user) == before
    assert len(engine) == 1


def test_no_matches_or_ambiguous_product_do_not_supply_a_prompt(user, engine):
    pick(user, "retrieval", "embedding")
    pick(user, "rerank", "embedding")
    add(user, "海面上的小船。")
    assert ask(user, Q)["status"] == "empty"
    for edition, action in [("零售版", "允许"), ("团购版", "不允许")]:
        title = "银铃钱包" + edition
        upload(user, title + ".txt", title + action + "转移余额。")
    assert ask(user, "这个版本是否允许转移余额？")["status"] == "clarify"
    assert engine == []


@pytest.mark.parametrize("changed", [None, dict(META, revision=6), dict(META, dimension=128)])
def test_missing_or_changed_model_requires_new_confirmation(user, engine, monkeypatch, changed):
    add(user, A, B)
    original = ask(user)
    picked = pick(user, "rerank", "embedding")
    monkeypatch.setattr(nl, "_request", lambda *a: changed)
    assert items(user)["rerank"]["needs_confirmation"]
    assert call(user, ASK, "POST", 409, q=QUESTION)["error"]["code"] == "vectors_unavailable"
    assert not engine and not user.accounts.calls and not user.calls
    pick(user, "rerank", "local", picked["version"])
    assert set(x["quote"] for x in ask(user)["items"]) == set(x["quote"] for x in original["items"])


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        {"revision": True, "dimension": 512},
        {"revision": 0, "dimension": 1},
        dict(META, extra=True),
        dict(META, dimension=-2),
        dict(META, dimension=65537),
        {"revision": "1", "dimension": 512},
    ],
)
def test_unknown_model_description_fails_closed(monkeypatch, bad):
    monkeypatch.setattr(nl, "_request", lambda *a: bad)
    assert nl.available() is None


@pytest.mark.parametrize(
    "scores", [[True], [float("nan")], [3], [-1], [], [0, 0], [None], ["0.2"], {}, None]
)
def test_malformed_output_does_not_choose_a_reference(monkeypatch, scores):
    monkeypatch.setattr(nl, "_request", lambda *_: dict(META, distances=scores))
    with pytest.raises(AppError, match="本机句向量"):
        nl.distances(nl.Capability(**META), Q, [FEE])


@pytest.mark.parametrize(
    "problem", [subprocess.TimeoutExpired("offline", 2), OSError("private"), ValueError("private")]
)
def test_unavailable_process_does_not_retry_or_reveal_details(monkeypatch, problem):
    def broken(*args):
        raise problem

    monkeypatch.setattr(nl, "_request", broken)
    assert nl.available() is None
    with pytest.raises(AppError) as failure:
        nl.distances(nl.Capability(**META), Q, [FEE])
    assert "private" not in str(failure.value)


def test_scope_and_boundaries_checked_before_vectorizing(user, engine):
    first = project(user)
    second = project(user, "外地巡展")
    link(user, first, WHEN)
    link(user, second, FEE, "巡展.md")
    pick(user, "retrieval", "embedding")
    result = ask(user, Q, project_id=first["id"])
    assert [it["quote"] for it in result["items"]] == [WHEN]
    assert engine and all(row["rows"] == [WHEN] for row in engine)
    assert not user.calls and not user.accounts.calls


def test_concurrent_choice_change_rejects_late_answer(user, engine, monkeypatch):
    add(user, A, B)
    pref = pick(user, "rerank", "embedding")
    original = nl._request

    def change(mode, payload=b""):
        result = original(mode, payload)
        if mode == "--distances":
            pick(user, "rerank", "off", pref["version"])
        return result

    monkeypatch.setattr(nl, "_request", change)
    assert call(user, ASK, "POST", 409, q=QUESTION)["error"]["code"] == "stale_preview"
    assert len(engine) == 1 and not user.accounts.calls and not user.calls


def test_another_model_reply_is_rejected_even_if_length_matches(monkeypatch):
    monkeypatch.setattr(nl, "_request", lambda *_: dict(META, revision=7, distances=[0.1]))
    with pytest.raises(AppError) as failure:
        nl.distances(nl.Capability(**META), Q, [WHEN])
    assert failure.value.code == "vectors_unavailable"


def test_isolated_instance_never_starts_an_engine(monkeypatch):
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", "test-instance")
    monkeypatch.setattr(nl, "run", lambda *_: pytest.fail("real model"))
    assert nl.available() is None
