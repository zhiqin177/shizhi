"""Only a proven series of favorite changes preserves reading progress. Local fixtures."""

import pytest
from library_support import call, consent, upload
from sqlalchemy import event, select
from test_final_news_original import NUMBERED, receive
from test_reading_feed import dates, detail, page
from test_reading_index import LOCATE, history, mark
from test_research_replay import offline

from app.core.config import OWNER
from app.models.reading import FavoriteRun
from app.models.reading_index import Visit
from app.repositories.owned import writing


def change(t, entry, **changes):
    return call(t, "library/" + entry["id"], "PATCH", **consent(entry), **changes)


def locate(t, entry, status=200):
    return call(t, LOCATE, "POST", status, key="entry:" + entry["id"], source_version=entry["version"])


def test_favorite_only_updates_preserve_position_and_keep_strict_write_versions(paths):
    with offline(paths) as t:
        first = upload(t, "虚构手记.md", "样本的第一段。\n这里是第二段。")["entry"]
        visit = mark(t, first, 6150)
        current = first
        for favorite in (True, False, True):
            current = change(t, current, favorite=favorite)
            location = locate(t, current)
            assert location["position"] == 6150 and not location["visit_changed"]
            assert location["visit_version"] == visit["version"]
            assert location["source_version"] == current["version"]
            (row,) = history(t)["items"]
            assert row["position"] == 6150 and not row["changed"]
            assert row["item"]["favorite"] == favorite and row["item"]["version"] == current["version"]
            assert row["version"] == visit["version"] and row["updated_at"] == visit["updated_at"]
    with offline(paths) as t:
        assert locate(t, current)["position"] == 6150 and history(t)["items"] == [row]
        locate(t, first, 409)
        mark(t, first, 7100, visit["version"], 409)
        mark(t, current, 7100, 0, 409)
        again = mark(t, current, 7100, visit["version"])
        toggled = change(t, current, favorite=False)
        assert locate(t, toggled)["position"] == 7100
        assert history(t)["items"][0]["version"] == again["version"]


@pytest.mark.parametrize(
    "edits",
    [
        {"body": "这是新的正文。"},
        {"title": "修改的标题"},
        {"favorite": False, "tags": ["修订版"]},
    ],
)
def test_a_revision_breaks_the_run_even_after_more_toggles(user, edits):
    first = upload(user, "虚构现场.md", "这是原始文章。")["entry"]
    visit = mark(user, first, 3210)
    current = change(user, first, favorite=True)
    row = change(user, current, **edits)
    for toggle in (False, True):
        if toggle:
            row = change(user, row, favorite=not row["favorite"])
        location = locate(user, row)
        assert location["visit_changed"] and location["position"] == 0
        (record,) = history(user)["items"]
        assert record["changed"] and record["position"] == 0
    updated = mark(user, row, 2800, visit["version"])
    assert locate(user, row)["position"] == 2800 and history(user)["items"] == [updated]


@pytest.mark.parametrize("fault", ["owner", "gap", "missing"])
def test_unproven_run_cannot_rescue_a_stale_visit(user, fault):
    entry = upload(user, "虚构观察.md", "旧的虚构观察记录。")["entry"]
    mark(user, entry, 5340)
    current = change(user, entry, favorite=True)
    with writing(user.state.db) as db:
        run = db.get(FavoriteRun, (entry["id"], OWNER))
        if fault == "owner":
            run.owner_id = "unrelated"
        elif fault == "gap":
            run.end_version += 1
        else:
            db.delete(run)
    assert locate(user, current)["visit_changed"]
    assert history(user)["items"][0]["changed"]


def test_favorites_in_history_do_not_rewrite_visits_or_fetch_one_run_per_row(user):
    expected = {}
    for i in range(12):
        entry = upload(user, f"虚构稿{i}.md", f"虚构稿件第{i}号。")["entry"]
        visit = mark(user, entry, 500 + i)
        change(user, entry, favorite=True)
        expected[visit["id"]] = entry["version"]
    engine = user.state.db.kw["bind"]
    lookups = []

    def observe(conn, cursor, sql, *args):
        if "reading_favorite_runs" in sql or "reading_visits" in sql:
            lookups.append(sql.lstrip().split()[0].upper())

    event.listen(engine, "before_cursor_execute", observe)
    try:
        first = history(user, limit=6)
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert lookups == ["SELECT"]
    second = history(user, limit=6, before=first["next_before"])
    both = first["items"] + second["items"]
    assert len(both) == len(expected) and {i["id"] for i in both} == set(expected)
    assert all(not record["changed"] and record["position"] >= 500 for record in both)
    with user.state.db() as db:
        assert dict(db.execute(select(Visit.id, Visit.source_version)).all()) == expected


@pytest.mark.parametrize("legacy", [True, False])
def test_daily_source_preserves_original_title_after_a_private_library_rename(user, legacy):
    eid, version = receive(user, NUMBERED, legacy=legacy)
    personal = "个人项目的查阅备注"
    edited = change(user, {"id": eid, "version": version}, title=personal)
    assert edited["title"] == personal and edited["corrected"]
    assert edited["body"] == NUMBERED and edited["version"] > version
    result = page(user, daily_only=True)
    assert len(result["items"]) == 2 and personal not in str(result)
    for card in result["items"]:
        report = card["daily_original"]["report"]
        assert report["id"] == eid and report["version"] == edited["version"]
        assert report["title"] == "虚构资讯简报"
        opened = detail(user, card["key"], daily_only=True, snapshot=result["snapshot"])
        assert personal not in str(opened) and opened["article_evidence"]["origin_ids"] == [eid]
    assert not dates(user, daily_only=True, q=personal)["days"]
    change(user, edited, body="本人另写的资料。")
    assert not page(user, daily_only=True)["items"]
