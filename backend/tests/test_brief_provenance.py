"""A brief quotes the effective text, not every source ever attached to the entry."""

import os

import pytest
from library_support import call, consent, grant, sync, upload
from sqlalchemy import event
from test_brief_issues import EVENING, NOON, publish
from test_brief_issues import timeline as timeline
from test_report_identity import as_legacy_import

from app.models.library import Edition, Entry, Origin
from app.services import briefs, library

OLD = "蓝组在初访记录中投入了三台设备。"
NEW = "青组在复访记录中投入了七台设备。"
MINE = "我复核过的数量是四台。"
OTHER = {"manual": "reports", "reports": "manual"}


@pytest.fixture
def sources(timeline, monkeypatch, tmp_path):
    t = timeline
    inbox = tmp_path / "收取"
    inbox.mkdir()
    src = grant(t, "reports", inbox)
    file = inbox / "收件副本.md"
    monkeypatch.setattr(library, "now_ms", lambda: t.now)

    def receive(_mapper, _connection, row):
        row.created_at = t.now

    def deliver(kind, body, expected, *, file_time=None):
        t.now += 1000
        if kind == "manual":
            assert upload(t, "手工原稿.md", body)["action"] == expected
        else:
            file.write_text(body, encoding="utf-8")
            os.utime(file, ns=((file_time or t.now) * 1_000_000,) * 2)
            assert sync(t, src)[expected] == 1
        (record,) = call(t, "library")["items"]
        return record

    models = (Entry, Edition, Origin)
    for model in models:
        event.listen(model, "before_insert", receive)
    try:
        yield t, deliver
    finally:
        for model in models:
            event.remove(model, "before_insert", receive)
        assert not t.state.accounts.calls


def brief(t, **params):
    (item,) = call(t, "briefs", **params)["items"]
    assert "收件副本.md" not in str(item) and "手工原稿.md" not in str(item)
    return item


@pytest.mark.parametrize("first", OTHER)
def test_brief_limits_sources_to_support_for_this_body(sources, first):
    t, deliver = sources
    deliver(first, OLD, "added")
    deliver(OTHER[first], OLD, "duplicates")
    assert brief(t)["sources"] == ["manual", "reports"]
    latest = deliver(first, NEW, "updated")
    live = brief(t)
    assert live["excerpt"] == NEW and live["sources"] == [first]
    assert live["revision"] == "update"
    assert publish(t, NOON) == 1
    assert brief(t, cutoff=NOON) == live
    t.now += 1000
    edit = call(t, "library/" + latest["id"], "PATCH", **consent(latest), body=MINE)
    assert brief(t, cutoff=NOON)["state"] == "corrected"
    assert publish(t, EVENING) == 1
    corrected = brief(t, cutoff=EVENING)
    assert corrected["revision"] == "manual" and corrected["excerpt"] == MINE
    assert corrected["sources"] == []
    call(t, "library/" + latest["id"], "DELETE", **consent(edit))
    for cutoff in (NOON, EVENING):
        withdrawn = brief(t, cutoff=cutoff)
        assert withdrawn["state"] == "withdrawn"
        assert not withdrawn["sources"] and not withdrawn["excerpt"]


@pytest.mark.parametrize("first", OTHER)
@pytest.mark.parametrize(
    ("patch", "text", "reason"),
    [
        ({"body": MINE}, MINE, "manual"),
        ({"title": "我的标题"}, NEW, "manual"),
        ({"tags": ["纯标签"]}, NEW, "update"),
        ({"favorite": True}, NEW, "update"),
    ],
)
def test_personal_field_survives_new_original_in_brief(sources, first, patch, text, reason):
    t, deliver = sources
    deliver(first, OLD, "added")
    item = deliver(OTHER[first], OLD, "duplicates")
    t.now += 1
    call(t, "library/" + item["id"], "PATCH", **consent(item), **patch)
    deliver(first, NEW, "updated")
    view = brief(t)
    assert view["excerpt"] == text
    if "title" in patch:
        assert view["title"] == patch["title"]
    assert view["revision"] == reason
    assert view["sources"] == ([] if text == MINE else [first])


@pytest.mark.parametrize("first", OTHER)
def test_personal_reversion_is_supported_only_by_the_unchanged_copy(sources, first):
    t, deliver = sources
    deliver(first, OLD, "added")
    deliver(OTHER[first], OLD, "duplicates")
    latest = deliver(first, NEW, "updated")
    t.now += 1
    call(t, "library/" + latest["id"], "PATCH", **consent(latest), body=OLD)
    item = brief(t)
    assert item["excerpt"] == OLD and item["revision"] == "manual"
    assert item["sources"] == [OTHER[first]]


@pytest.mark.parametrize("first", OTHER)
def test_copy_received_after_issue_is_not_evidence_in_it(sources, first):
    t, deliver = sources
    deliver(first, OLD, "added")
    assert publish(t, NOON) == 1
    prior = brief(t, cutoff=NOON)
    assert prior["sources"] == [first]
    deliver(OTHER[first], OLD, "duplicates")
    assert brief(t, cutoff=NOON) == prior


@pytest.mark.parametrize("first", OTHER)
def test_existing_copy_catches_up_only_after_cutoff(sources, first):
    t, deliver = sources
    deliver(first, OLD, "added")
    deliver(OTHER[first], OLD, "duplicates")
    deliver(first, NEW, "updated")
    assert publish(t, NOON) == 1
    # This origin existed at publication, but its latest content did not.
    current = deliver(OTHER[first], NEW, "duplicates")
    assert len(current["sources"]) == 2
    assert call(t, "library", q="七台", source=OTHER[first])["total"] == 1
    archived = brief(t, cutoff=NOON)
    assert archived["excerpt"] == NEW
    assert archived["sources"] == [first]


@pytest.mark.parametrize("stamp", [NOON - 5000, NOON, NOON + 5000])
def test_copy_arriving_after_publication_cannot_backdate_support(sources, stamp):
    t, deliver = sources
    deliver("manual", OLD, "added")
    deliver("reports", OLD, "duplicates")
    item = deliver("manual", NEW, "updated")
    route = "library/" + item["id"]
    assert publish(t, NOON) == 1
    saved = brief(t, cutoff=NOON)
    assert saved["sources"] == ["manual"]
    t.now += 30000
    deliver("reports", NEW, "duplicates", file_time=stamp)
    assert brief(t, cutoff=NOON) == saved
    assert call(t, "library", q="七台", source="reports")["total"] == 1
    current = call(t, route)
    assert len(current["versions"]) == 2
    assert {s["source"]: s["observed_at"] for s in current["sources"]}["reports"] == stamp
    # The primary still owns the next revision, even when its copy catches up.
    deliver("manual", "青组第三次更新，使用八台。", "updated")
    assert len(call(t, route)["versions"]) == 3
    assert brief(t, cutoff=NOON)["state"] == "corrected"


@pytest.mark.parametrize("first", OTHER)
def test_later_file_clock_alone_cannot_withdraw_a_matching_source(sources, first):
    t, deliver = sources
    deliver(first, OLD, "added")
    deliver(OTHER[first], OLD, "duplicates")
    assert publish(t, NOON) == 1
    before = brief(t, cutoff=NOON)
    assert before["sources"] == ["manual", "reports"]
    current = deliver("reports", OLD, "duplicates")
    assert {s["source"]: s["observed_at"] for s in current["sources"]}["reports"] > NOON
    assert brief(t, cutoff=NOON) == before


def test_folded_old_digests_do_not_prove_exact_source_wording(sources):
    t, deliver = sources
    deliver("reports", "结果为 5 mW。", "added")
    item = deliver("manual", "结果为 5 mW。", "duplicates")
    as_legacy_import(t, item["id"])
    assert brief(t)["sources"] == []
    deliver("reports", "结果为 5 MW。", "updated")
    current = brief(t)
    assert current["excerpt"] == "结果为 5 MW。" and current["sources"] == ["reports"]


def test_repeated_unsupported_copies_do_not_rescan_the_body(sources, monkeypatch):
    t, deliver = sources
    deliver("reports", OLD, "added")
    for n in range(12):
        assert upload(t, f"存档{n}.md", OLD)["action"] == "duplicates"
    deliver("reports", NEW, "updated")
    checked = []
    actual = briefs.supports_body

    def count(entry, origin):
        checked.append((entry.id, origin.kind, origin.digest))
        return actual(entry, origin)

    monkeypatch.setattr(briefs, "supports_body", count)
    assert brief(t)["sources"] == ["reports"]
    assert len(checked) == len(set(checked)) == 2
