"""Read the real local daily projection in isolated, owner-scoped SQLite snapshots."""

import pytest
from sqlalchemy import delete, event, update

from app.models.insights import Article, ArticleOrigin, Preference
from app.models.library import Entry, Origin, Project, Source
from app.repositories.database import database
from app.repositories.owned import writing
from app.schemas.insights import Facts, Review
from app.schemas.library import Decision
from app.services import library, news
from app.services.phones import snapshot
from app.services.research import digest
from app.services.topic_frontier import frontier
from app.tools.daily import Report

NOW = 1_800_000_000_000
DAY = 86_400_000
NOTICE = "【官方发布】弦音 2.0 开放试用｜开放离线转写。｜范围：内测用户｜https://trial.example/release"
TEST = (
    "【独立评测】弦音 2.1 延迟实测｜无噪音条件下首字结果。"
    "｜任务：转写｜条件：静室｜结果：220 毫秒｜https://trial.example/bench"
)
METHOD = "【产品方法】如何核对摘要｜准备相同输入并核对引文。｜https://trial.example/method"


@pytest.fixture
def store(tmp_path):
    with database(tmp_path) as factory:
        yield factory


def seed(factory, rows, owner="a", at=NOW):
    with writing(factory) as db:
        src = Source(owner_id=owner, kind="grok_daily", label="虚构日报", identity=digest("sample", at))
        db.add(src)
        db.flush()
        body = "# 今日 AI 日报\n" + "\n".join("- " + line for line in rows)
        assert library.put_daily(db, owner, src, Report("r", "AI 日报", body, at), at) == "added"


def read(factory, owner="a", at=NOW):
    with snapshot(factory) as db:
        return frontier(db, owner, at)


def test_no_project_or_other_owner_can_change_or_expand_the_links(store):
    assert not read(store)
    seed(store, [NOTICE, TEST, METHOD])
    rows = read(store)
    assert [r["kind"] for r in rows] == ["benchmark", "practice", "announcement"]
    with snapshot(store) as db:
        for row in rows:
            article = db.get(Article, row["id"])
            assert row == {
                "id": article.id,
                "version": article.version,
                "kind": article.kind,
                "title": article.title,
                "label": news.LABELS[article.kind],
            }
    assert read(store, "b") == []
    seed(store, [NOTICE], owner="b")
    assert read(store, "b")[0]["id"] not in {r["id"] for r in rows}
    with writing(store) as db:
        db.add(Project(owner_id="a", name="花园", state="active", next_step="计划首次除草"))
    assert read(store) == rows


def test_rank_whole_day_before_shortlist_and_keep_all_news(store):
    notices = [NOTICE.replace("2.0", f"3.{i}") for i in range(32)]
    copies = [TEST.replace("/bench", f"/mirror{i}") for i in range(120)]
    seed(store, [*notices, *copies, METHOD])
    statements = []

    def observe(_conn, _cursor, sql, *_):
        statements.append(sql)

    with snapshot(store) as db:
        conn = db.connection()
        event.listen(conn, "before_cursor_execute", observe)
        rows = frontier(db, "a", NOW)
        event.remove(conn, "before_cursor_execute", observe)
        assert [r["kind"] for r in rows] == ["benchmark", "practice", "announcement"]
        assert len({r["title"] for r in rows}) == 3
        assert all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
        assert len(statements) <= 6
        assert news.page(db, "a").total == 34


def test_lead_or_inline_warning_and_incomplete_test_stay_out_of_highlights(store):
    seed(
        store,
        [
            NOTICE.replace("官方发布", "热传待核"),
            NOTICE.replace("官方发布", "官方发布】【存疑"),
            NOTICE.replace("开放离线转写", "网传即将开放"),
            NOTICE.replace("开放试用", "传闻已开放"),
            NOTICE.replace("内测用户", "尚未得到证实"),
            NOTICE.replace("开放试用", "Rumoured release"),
            NOTICE.replace("开放离线转写", "Unconfirmed report"),
            NOTICE.replace("官方发布", "个人反馈"),
            NOTICE.replace("https://trial.example/release", ""),
            TEST.replace("｜条件：静室", ""),
            TEST.replace("220 毫秒", "220 毫秒待核实"),
        ],
    )
    assert not read(store)
    with snapshot(store) as db:
        assert news.page(db, "a").total > 0


def test_old_article_and_future_issue_are_not_current_even_if_newly_received(store):
    seed(store, [NOTICE.replace("｜范围", "｜发布日期：2025-12-31｜范围"), TEST])
    seed(store, [METHOD], at=NOW + DAY)
    assert [r["kind"] for r in read(store)] == ["benchmark"]
    assert [r["kind"] for r in read(store, at=NOW + DAY)] == ["practice"]
    assert not read(store, at=NOW + 9 * DAY)


@pytest.mark.parametrize(
    "change",
    [
        update(ArticleOrigin).values(current=False),
        update(ArticleOrigin).values(owner_id="b"),
        update(Entry).values(owner_id="b"),
        update(Article).values(owner_id="b"),
        update(Origin).values(digest="invalid"),
        delete(Origin),
        update(Entry).values(edits={"body": "个人修订"}),
        update(Entry).values(body="已替换且不再含原文"),
        update(Article).values(excerpt="陌生的摘录"),
        update(Article).values(updated_at=NOW + 1),
    ],
)
def test_stale_or_unsupported_projection_cannot_supply_a_link(store, change):
    seed(store, [NOTICE])
    assert len(read(store)) == 1
    with writing(store) as db:
        db.execute(change)
    assert not read(store)


def test_explicit_preferences_can_be_paused_without_losing_messages(store):
    seed(store, [TEST, METHOD])
    with writing(store) as db:
        db.add(Preference(owner_id="a", reduce=["转写"], confirmed_at=NOW, updated_at=NOW))
    assert [r["kind"] for r in read(store)] == ["practice"]
    with writing(store) as db:
        db.execute(update(Preference).values(paused=True))
    assert [r["kind"] for r in read(store)] == ["benchmark", "practice"]


def test_changed_revision_and_withdrawal_recomputed_in_next_snapshot(store):
    seed(store, [NOTICE])
    with snapshot(store) as first:
        (original,) = frontier(first, "a", NOW)
        with writing(store) as db:
            news.review(
                db,
                "a",
                original["id"],
                Review(
                    confirm=True,
                    version=original["version"],
                    kind="announcement",
                    topic="弦音-2.0",
                    facts=Facts(result="先开放少量用户"),
                ),
                NOW,
            )
        assert frontier(first, "a", NOW) == [original]
    (current,) = read(store)
    assert current == {**original, "title": "弦音-2.0", "version": original["version"] + 1}
    with writing(store) as db:
        news.remove(db, "a", current["id"], Decision(version=current["version"], confirm=True))
    assert not read(store)
