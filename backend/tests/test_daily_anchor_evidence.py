"""Local daily anchors and provenance. All examples are fictional and offline."""

import os
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, grant, sync
from sqlalchemy import select
from test_brief_issues import NOON
from test_daily_provenance import preview, prior_key, save
from test_grok_daily import MINUTE, NINE, deliver

from app.core.config import OWNER
from app.main import create_app
from app.models.insights import Article, ArticleOrigin
from app.models.library import Entry
from app.repositories.owned import writing
from app.services import news
from app.tools import daily

ONE = "https://release.example/one"
TWO = "https://release.example/two"
HEAD = "- 【官方发布】弦音 2.0｜"
YES = "弦音 2.0开放公测。"
NO = "弦音 2.0尚未开放公测。"
POSITIVE = HEAD + YES + "｜" + ONE
NEGATIVE = HEAD + f"弦音 2.0[尚未]({ONE})开放公测。"
OTHER = HEAD + YES + "｜" + TWO


def add(t, path, *lines):
    source = grant(t, "grok_file", deliver(path, *lines, at=t.now))
    assert sync(t, source)["added"] == 1
    return source


def stories(t):
    return [e for group in call(t, "news")["groups"] for e in group["evidence"]]


def test_cutoff_and_reactivation_apply_to_the_same_current_origin(t):
    t.now = NINE
    add(t, t.folder / "日报.md", POSITIVE)
    with writing(t.state.db) as db:
        row = db.scalar(select(Entry))
        ref = db.scalar(select(ArticleOrigin))
        article_id = ref.article_id

        def active(before):
            return db.scalar(select(Article.id).where(news.active_article(OWNER, before=before)))

        assert not active(NINE) and active(NINE + 1) == article_id
        news.reconcile(db, OWNER, row, row.body, NINE + MINUTE)
        assert ref.created_at == NINE
        news.detach(db, OWNER, row.id, keep=set())
        news.reconcile(db, OWNER, row, row.body, NOON)
        assert ref.created_at == NOON
        assert not active(NOON) and active(NOON + 1) == article_id
        news.detach(db, OWNER, row.id, keep=set())
        news.reconcile(db, OWNER, row, row.body, NINE)
        assert ref.created_at == NOON


@pytest.mark.parametrize(
    "text,expected",
    [
        (f"弦音 2.0[尚未]({ONE})开放公测。", NO),
        (f"最低延迟[不少于]({ONE})30 毫秒。", "最低延迟不少于30 毫秒。"),
        (f"限[两台]({ONE})设备同时登录。", "限两台设备同时登录。"),
        (f"仅对[Mini]({ONE})版本开放。", "仅对Mini版本开放。"),
        (NO + "｜" + ONE, NO),
        (NO + f"｜[原文]({ONE})", NO),
    ],
)
def test_visible_words_reach_every_surface_with_their_own_link(t, text, expected):
    t.now = NINE
    add(t, t.folder / "日报.md", HEAD + text, OTHER)
    home = [s["evidence"] for s in call(t, "home")["daily"]]
    for surface in (stories(t), home, call(t, "briefs")["news"]):
        assert {e["url"]: e["excerpt"] for e in surface} == {ONE: expected, TWO: YES}
    for item in stories(t):
        material = preview(t, item)["materials"][0]
        assert material["text"] == (expected if item["url"] == ONE else YES)
    assert not t.state.accounts.calls


def test_only_the_changed_item_loses_its_preview_and_old_issue_line(t):
    t.now = NINE
    path = t.folder / "日报.md"
    source = add(t, path, POSITIVE, OTHER)
    original = {e["url"]: e for e in stories(t)}
    prior = preview(t, original[ONE])
    t.now = NOON
    assert t.state.scheduler.publish() == 1
    t.now += MINUTE
    deliver(path, NEGATIVE, OTHER, at=t.now)
    assert sync(t, source)["updated"] == 1
    after = {e["url"]: e for e in stories(t)}
    assert after[TWO] == original[TWO]
    assert after[ONE]["excerpt"] == NO and after[ONE]["id"] != original[ONE]["id"]
    assert not call(t, "organizer/" + prior["id"])["materials"]
    states = call(t, "briefs", cutoff=NOON)["news"]
    assert sorted(e["state"] for e in states) == ["available", "corrected"]


@contextmanager
def local(paths, now):
    app = create_app(
        paths, clock=lambda: now, accounts=FakeAccounts(), generate=lambda *_: pytest.fail()
    )
    with open_client(app) as client:
        sign_in(client)
        yield SimpleNamespace(client=client, state=app.state, now=now)
        assert not app.state.accounts.calls


@pytest.mark.parametrize("folded", [False, True])
@pytest.mark.parametrize("mode", ["alone", "shared", "removed"])
def test_old_stripped_anchor_on_cold_read_and_replay(paths, tmp_path, monkeypatch, folded, mode):
    path = tmp_path / "旧日报.md"
    # Reproduce the old parser's lost word without changing the actual source.
    blocks = daily.blocks
    with local(paths, NINE) as t, monkeypatch.context() as old:
        old.setattr(daily, "blocks", lambda s: (b.replace("[尚未]", "[]") for b in blocks(s)))
        source = add(t, path, NEGATIVE)
        if folded:
            with writing(t.state.db) as db:
                row = db.scalar(select(Article))
                row.fingerprint = prior_key(row)
        (wrong,) = stories(t)
        assert wrong["excerpt"] == YES
        save(t, wrong)
        prior = preview(t, wrong)
        if mode == "shared":
            add(t, tmp_path / "独立日报.md", POSITIVE)
        if mode == "removed":
            call(t, "news/" + wrong["id"], "DELETE", **consent(wrong))

    with local(paths, NINE + MINUTE) as t:
        if mode == "shared":
            (valid,) = stories(t)
            assert len(valid["origin_ids"]) == 1 and valid["origin_ids"] != wrong["origin_ids"]
            assert preview(t, valid)["materials"][0]["text"] == YES
        else:
            assert not stories(t) and not call(t, "home")["daily"] and not call(t, "briefs")["news"]
            assert not call(t, "organizer/" + prior["id"])["materials"]
            if mode == "alone":
                preview(t, wrong, status=409)
                assert call(t, "bookmarks")["items"][0]["evidence"]["archived"]
        os.utime(path, (t.now / 1000,) * 2)
        sync(t, source)
        if mode == "removed":
            assert not stories(t)
        else:
            assert {e["excerpt"] for e in stories(t)} == ({NO, YES} if mode == "shared" else {NO})


@pytest.mark.parametrize("together", [True, False])
def test_removing_a_genuine_positive_does_not_erase_a_retained_negation(t, together):
    t.now = NINE
    path = t.folder / "主日报.md"
    source = add(t, path, NEGATIVE, *([POSITIVE] if together else []))
    if not together:
        add(t, t.folder / "另一份.md", POSITIVE)
    original = {item["excerpt"]: item for item in stories(t)}
    assert set(original) == {NO, YES}
    call(t, "news/" + original[YES]["id"], "DELETE", **consent(original[YES]))
    os.utime(path, ((NINE + MINUTE) / 1000,) * 2)
    assert sync(t, source)["duplicates"] == 1
    assert stories(t) == [original[NO]]


def test_title_and_limit_use_visible_text_and_never_the_link_destination(t):
    t.now = NINE
    line = f"- 【独立评测】弦音 2.0 [Mini]({ONE})｜新机测得转写延迟。｜结果：25 毫秒"
    quantity = f"- 【独立评测】弦音 2.0｜新机测得转写延迟。｜结果：[不少于]({TWO})25 毫秒"
    add(t, t.folder / "日报.md", line, quantity)
    rows = {e["url"]: e for e in stories(t)}
    assert rows[ONE]["title"] == "弦音 2.0 Mini"
    assert rows[TWO]["facts"]["result"] == "不少于25 毫秒"
    assert all("https://" not in e["title"] + e["excerpt"] for e in rows.values())
