"""Unbranded files through in-process HTTP, local intake and independent reader views."""

import json
import os

import pytest
from library_support import call, grant, sync
from sqlalchemy import select
from test_final_news_original import NUMBERED, receive
from test_grok_daily import MINUTE, NINE, E, F
from test_reading_feed import detail, page

from app.core.config import OWNER
from app.models.library import Entry, Origin, Source, now_ms
from app.repositories.owned import writing
from app.services.research import digest


def intake(t, kind="grok_file", *, content="# 松堤日报\n" + E, suffix="md"):
    inbox = t.folder.parent / "模拟收件"
    inbox.mkdir()
    path = inbox / ("虚构日报." + suffix)
    path.write_text(content, encoding="utf-8")
    os.utime(path, ((NINE - MINUTE) / 1000,) * 2)
    grant_row = grant(t, kind, path if kind == "grok_file" else inbox)
    t.now = NINE
    assert sync(t, grant_row)["added"] == 1
    assert path.read_text(encoding="utf-8") == content
    assert not t.state.accounts.calls
    return grant_row


@pytest.mark.parametrize("kind,label", [("grok_file", "指定文件"), ("grok_folder", "专用文件夹")])
def test_unbranded_grant_and_original_locator(t, kind, label):
    source = intake(t, kind)
    (card,) = call(t, "library", source="grok_daily")["items"]
    (trace,) = card["sources"]
    assert trace["source"] == "grok_daily"
    assert source["label"] == "每日资讯 · " + label
    assert trace["locator"].startswith(label + " · 2026-12-31 · ")
    assert "Grok" not in str(call(t, "library/" + card["id"] + "/evidence"))


@pytest.mark.parametrize("kind,label", [("grok_file", "指定文件"), ("grok_folder", "专用文件夹")])
def test_file_news_and_desktop_briefs_follow_same_receipt(t, kind, label):
    intake(t, kind)
    (feed,) = page(t, daily_only=True)["items"]
    evidence = call(t, "news")["groups"][0]["evidence"][0]
    (brief,) = call(t, "briefs")["news"]
    assert feed["source"].startswith(label + " · ")
    assert (
        feed["daily_original"]["url"]
        == brief["url"]
        == evidence["url"]
        == "https://release.example/new"
    )
    assert [evidence["source"], brief["source"]] == [label, label]
    t.now = NINE + 180 * MINUTE
    assert t.state.scheduler.publish() == 1
    assert call(t, "briefs", cutoff=t.now)["news"][0]["source"] == label


def test_legacy_auto_labels_render_without_rewriting_receipt(t):
    source = intake(t)
    locator = "Grok Bot · 2026-12-31 · 172b025"
    label = "Grok Bot 每日资讯 · 指定文件"
    with writing(t.state.db) as db:
        receipt = db.scalar(select(Origin))
        eid = receipt.entry_id
        receipt.locator = locator
        db.get(Source, source["id"]).label = label
    responses = [
        call(t, "sources"),
        call(t, "library", source="grok_daily"),
        call(t, "library/" + eid),
        call(t, "library/" + eid + "/evidence"),
    ]
    assert all("Grok" not in str(response) for response in responses)
    ledger = call(t, "reading/space/permissions")
    grant_row = next(r for r in ledger["allowed"] if r["key"] == "source." + source["id"])
    assert grant_row["label"] == "每日资讯 · 指定文件"
    assert responses[-1]["sources"][0]["locator"] == "指定文件 · 2026-12-31 · 172b025"
    with t.state.db() as db:
        assert db.get(Source, source["id"]).label == label
        assert db.scalar(select(Origin.locator)) == locator


def test_unlabelled_json_default_is_not_a_publisher(t):
    raw = json.dumps(dict(items=[dict(title="虚构版本更新", summary="增加离线模式。")]))
    intake(t, content=raw, suffix="json")
    (row,) = page(t, daily_only=True)["items"]
    assert row["daily_original"]["report"]["title"] == "每日资讯"
    assert row["daily_original"]["state"] == "missing"
    assert "Grok" not in str(detail(t, row["key"], daily_only=True))
    assert "Grok" not in str(call(t, "library"))


def test_saved_and_reusable_practice_share_receipt(t):
    intake(t, content="# 松堤日报\n" + F)
    art = call(t, "news", channel="practice")["groups"][0]["evidence"][0]
    recipe = dict(
        title="虚构复核流程",
        applies="同一任务",
        limit="不同输入不比较",
        steps=["取样", "核对"],
        example="虚构任务",
        template="虚构任务与核对结果",
    )
    saved = call(
        t,
        "bookmarks/" + art["id"],
        "PUT",
        recipe=recipe,
        confirm=True,
        version=0,
        project_id=None,
        article_version=art["version"],
    )
    method = call(t, "methods", q=recipe["title"])["items"][0]
    assert saved["source"] == method["source"] == "指定文件 · 本人整理"
    assert saved["evidence"]["source"] == "指定文件"
    assert "Grok" not in str(call(t, "bookmarks"))


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("native", "Grok Bot 日报"),
        ("mixed", "每日资讯"),
        ("unknown", "每日资讯"),
    ],
)
def test_news_and_briefs_require_matching_native_receipt(user, mode, expected):
    eid, _ = receive(user, NUMBERED, legacy=True)
    with writing(user.state.db) as db:
        if mode == "unknown":
            db.scalar(select(Source)).kind = "reports"
        if mode == "mixed":
            extra = Source(
                owner_id=OWNER, kind="grok_folder", identity=digest("extra"), label="Grok Bot"
            )
            db.add(extra)
            db.flush()
            db.add(
                Origin(
                    owner_id=OWNER,
                    entry_id=eid,
                    source_id=extra.id,
                    kind="grok_daily",
                    fingerprint=digest("extra-receipt"),
                    locator="Grok Bot · 虚构旁证",
                    observed_at=now_ms() - 1,
                    digest=db.get(Entry, eid).digest,
                )
            )
    rows = [a for g in call(user, "news")["groups"] for a in g["evidence"]]
    briefs = call(user, "briefs")["news"]
    assert len(rows) == len(briefs) == 2
    assert {r["source"] for r in rows + briefs} == {expected}


@pytest.mark.parametrize(
    "case,expected",
    [
        ("signed", "Grok Bot 日报"),
        ("filename", "指定文件"),
        ("mention", "指定文件"),
        ("stored_title_only", "指定文件"),
        ("body_only", "指定文件"),
        ("old_default", "指定文件"),
        ("dated_daily_heading", "Grok Bot 日报"),
        ("daily_heading_with_unverified_suffix", "指定文件"),
        ("another_receipt", "指定文件"),
        ("other_publication", "指定文件"),
    ],
)
def test_recipe_can_cite_unique_signed_heading_without_relabeling_the_delivery(t, case, expected):
    from test_evidence_continuity import RECIPE, save

    signed = "Grok Bot AI 日报 · 2026-12-31"
    title = {
        "filename": "虚构手记",
        "mention": "关于 Grok Bot 日报的讨论",
        "stored_title_only": "松堤早报",
        "old_default": "Grok Bot 每日资讯",
        "dated_daily_heading": "Grok Bot 每日资讯 · 2026-12-31",
        "daily_heading_with_unverified_suffix": "Grok Bot 每日资讯 · 私人笔记",
        "other_publication": "虚构账号 AI 日报 · 2026-12-31",
    }.get(case, signed)
    path = t.folder / (signed + ".md" if case == "filename" else "日报.md")
    text = F.replace("比较两个流程", "检查 Grok Bot 日报的示例") if case == "mention" else F
    path.write_text("# " + title + "\n" + text, encoding="utf-8")
    os.utime(path, ((NINE - MINUTE) / 1000,) * 2)
    src = grant(t, "grok_file", path)
    t.now = NINE
    assert sync(t, src)["added"] == 1
    with writing(t.state.db) as db:
        entry = db.scalar(select(Entry))
        if case in ("body_only", "stored_title_only"):
            entry.title = signed if case == "stored_title_only" else "松堤早报"
        if case == "another_receipt":
            db.add(
                Origin(
                    owner_id=OWNER,
                    entry_id=entry.id,
                    source_id=src["id"],
                    kind="grok_daily",
                    fingerprint=digest("extra-receipt"),
                    locator="Grok Bot · 虚构旁证",
                    observed_at=NINE - 1,
                    digest=entry.digest,
                )
            )
    art = call(t, "news", channel="practice")["groups"][0]["evidence"][0]
    saved = save(t, art, recipe=RECIPE)
    assert art["source"] == saved["evidence"]["source"] == "指定文件"
    assert call(t, "briefs")["news"][0]["source"] == expected
    assert page(t, daily_only=True)["items"][0]["source"].startswith("指定文件 · ")
    assert saved["source"] == expected + " · 本人整理"
    assert call(t, "methods", q=RECIPE["title"])["items"][0]["source"] == saved["source"]


def test_two_verified_reports_and_a_frozen_edition(t):
    from app.services import library
    from app.tools import daily

    intake(t, content="# 松堤日报\n" + E)
    snapshot = page(t, daily_only=True)["snapshot"]
    t.now = NINE + 180 * MINUTE
    assert t.state.scheduler.publish() == 1
    with writing(t.state.db) as db:
        src = Source(owner_id=OWNER, kind="grok_daily", identity=digest("native-copy"), label="示例")
        db.add(src)
        db.flush()
        report = daily.Report("second", "另一份日报", "# 另一份日报\n" + E, t.now + MINUTE)
        assert library.put_daily(db, OWNER, src, report, t.now + MINUTE) == "added"
    t.now += 2 * MINUTE
    assert page(t, daily_only=True, snapshot=snapshot)["items"][0]["source"].startswith("指定文件 · ")
    assert call(t, "briefs", cutoff=NINE + 180 * MINUTE)["news"][0]["source"] == "指定文件"
    assert page(t, daily_only=True)["items"][0]["source"].startswith("每日资讯 · ")
    assert call(t, "news")["groups"][0]["evidence"][0]["source"] == "每日资讯"


def test_generated_heading_keeps_old_revision_and_removal_marks(t):
    from library_support import consent

    from app.services import library
    from app.tools import daily

    title = "Grok Bot 每日资讯"
    data = dict(items=[dict(title="虚构版本更新", summary="增加离线模式。")])
    path = t.folder / "日报.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    os.utime(path, ((NINE - MINUTE) / 1000,) * 2)
    source = grant(t, "grok_file", path)
    t.now = NINE
    with writing(t.state.db) as db:
        src = db.get(Source, source["id"])
        report = daily.structured({**data, "title": title}, NINE - MINUTE, digest("daily", path.name))
        assert library.put_daily(db, OWNER, src, report, NINE) == "added"
        entry = db.scalar(select(Entry))
        state = (entry.id, entry.version, entry.body, entry.digest)
    assert sync(t, source)["duplicates"] == 1
    with t.state.db() as db:
        entry = db.scalar(select(Entry))
        assert state == (entry.id, entry.version, entry.body, entry.digest)
    route = "library/" + state[0]
    old = call(t, route)
    assert len(old["versions"]) == 1
    assert old["body"] == report.text
    call(t, route, "DELETE", **consent(old))
    other = t.folder / "另一份日报.json"
    other.write_text(path.read_text(), encoding="utf-8")
    os.utime(other, ((NINE - MINUTE) / 1000,) * 2)
    assert sync(t, grant(t, "grok_file", other))["removed"] == 1
    assert call(t, "library")["total"] == 0


@pytest.mark.parametrize(
    "prior,altered", [("松堤日报", False), ("Grok Bot 日报", False), ("Grok Bot 日报", True)]
)
def test_frozen_citation_requires_the_old_version_of_the_same_signed_article(t, prior, altered):
    from app.models.library import Edition

    source = intake(t, content="# " + prior + "\n" + E)
    t.now = NINE + 180 * MINUTE
    cutoff = t.now
    assert t.state.scheduler.publish() == 1
    path = t.folder.parent / "模拟收件" / "虚构日报.md"
    t.now += MINUTE
    path.write_text("# Grok Bot 日报\n" + E + "\n" + F, encoding="utf-8")
    os.utime(path, (t.now / 1000,) * 2)
    assert sync(t, source)["updated"] == 1
    if altered:
        with writing(t.state.db) as db:
            old = db.scalar(select(Edition).where(Edition.reason == "import"))
            old.body = old.body.replace("增加标点", "未增加标点")
    (current,) = call(t, "briefs")["news"]
    assert current["source"] == "Grok Bot 日报"
    (frozen,) = call(t, "briefs", cutoff=cutoff)["news"]
    assert frozen["source"] == (
        "Grok Bot 日报" if prior == "Grok Bot 日报" and not altered else "每日资讯"
    )


def test_no_heading_does_not_derive_a_publication_from_the_file_name(t):
    path = t.folder / "Grok Bot 日报.md"
    path.write_text(E, encoding="utf-8")
    os.utime(path, ((NINE - MINUTE) / 1000,) * 2)
    src = grant(t, "grok_file", path)
    t.now = NINE
    assert sync(t, src)["added"] == 1
    (item,) = page(t, daily_only=True)["items"]
    assert item["daily_original"]["report"]["title"] == "每日资讯"
    assert item["source"].startswith("指定文件 · ")
    assert call(t, "briefs")["news"][0]["source"] == "指定文件"
