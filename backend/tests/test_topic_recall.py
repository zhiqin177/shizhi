"""Full-library discovery, independent from the egress path."""

import pytest
from library_support import call, consent, upload
from sqlalchemy import update
from test_project_topics import active, link
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Entry
from app.repositories.owned import writing
from app.services import library, topic_recall
from app.services.recall_rank import score

ROUTE = "projects/topics/recall"


def query(t, p, status=200, **kw):
    return call(t, ROUTE, "POST", status, project_id=p["id"], project_version=p["version"], **kw)


@pytest.mark.parametrize(
    "patch",
    [
        {"limit": False},
        {"limit": 21},
        {"limit": 0},
        {"owner_id": "another"},
        {"query": "发出去"},
        {"cursor": {"id": "0" * 32}},
        {"send": True},
        {"confirm": True},
    ],
)
def test_strict_contract_and_unknown_inputs(user, patch):
    query(user, active(user), 422, **patch)
    assert not user.accounts.calls


def test_empty_and_updated_version(user):
    p = active(user)
    empty = query(user, p)
    assert empty["schema_version"] == "topics.recall.v1"
    assert not empty["items"] and not empty["more_possible"] and empty["next_cursor"] is None
    row = upload(user, "只有安排.md", "下周去河畔漫步。")["entry"]
    assert not query(user, p)["items"]
    call(user, "library/" + row["id"], "PATCH", **consent(row), body="检索实测，前两条有重复。")
    assert not query(user, p)["items"]


def test_paging_all_candidates_over_trace_limit_with_equal_timestamps(user):
    p = active(user)
    keys = []
    with writing(user.state.db) as db:
        for n in range(107):
            body = f"用全称找到了图鉴。实测记录 {n}。"
            _, row = library.put_report(db, OWNER, f"条目{n}.md", body, len(body.encode()))
            keys.append(row.id)
        db.execute(update(Entry).values(updated_at=10))
    seen = []
    cursor = None
    for _ in range(10):
        page = query(user, p, limit=17, cursor=cursor)
        assert page["scanned"] == len(keys)
        assert len(page["items"]) <= 17
        seen.extend(hit["id"] for hit in page["items"])
        cursor = page["next_cursor"]
        assert bool(cursor) == page["more_possible"]
        if not cursor:
            break
    assert seen == sorted(keys, reverse=True)
    assert not user.accounts.calls


def test_resume_after_invalid_sources_without_claiming_no_match(user, monkeypatch):
    monkeypatch.setattr(topic_recall, "TRACE_LIMIT", 2)
    p = active(user)
    actual = link(user, p, "检索效果待验。")
    with writing(user.state.db) as db:
        from app.models.library import Edition

        for n in range(2):
            text = f"搜了简称，返回的第一条是副本，编号 {n}。"
            _, doc = library.put_report(db, OWNER, f"候选{n}.md", text, len(text.encode()))
            db.execute(update(Edition).where(Edition.entry_id == doc.id).values(body="不同原件"))
    page = query(user, p)
    assert not page["items"] and page["more_possible"]
    final = query(user, p, cursor=page["next_cursor"])
    assert [r["id"] for r in final["items"]] == [actual["id"]] and not final["more_possible"]


def test_local_only_for_question_and_long_report_no_send(user):
    p = active(user)
    observation = "检索站点时，前五条里列了三个旧地址。"
    with writing(user.state.db) as db:
        _, answer = library.put(
            db,
            OWNER,
            source_id=None,
            kind="orca",
            identity="b" * 64,
            locator="虚构问答",
            category="question",
            title="效果如何",
            body=observation,
            observed=120,
            answer_at=120,
        )
        key = answer.id
    report = "园中石榴树。" * 379 + observation
    e = link(user, p, report)
    rows = {i["id"]: i for i in query(user, p)["items"]}
    assert set(rows) == {key, e["id"]}
    assert all(r["state"] == "local_only" for r in rows.values())
    hit = rows[e["id"]]
    assert observation in hit["quote"] == report[hit["start"] : hit["end"]]
    assert not user.accounts.calls


def test_ranking_does_not_lose_old_report_or_manual_link_after_restart(paths):
    with offline(paths) as t:
        p = active(t)
        early = upload(t, "旧观察.md", "拿别名试了，第一条返回市里的旧地图。")["entry"]
        for k in range(10):
            link(t, p, f"评审稿 {k}。需求文档写着输入别名后第一条应该是目标文件。", f"{k}.md")
        result = query(t, p, limit=1)
        assert result["items"][0]["id"] == early["id"]
        assert result["items"][0]["state"] == "unlinked" and result["more_possible"]
    with offline(paths) as t:
        assert query(t, p, limit=1) == result


@pytest.mark.parametrize(
    "text",
    [
        "勾上西区再查，名单只剩西区的人。",
        "问哪里可以寄件，给了我三家驿站。",
        "两段顺序对调再找，原来的表格排第二。",
        "盘点系统里搜物料，查到了旧编号。",
        "原型图并未真正查过，但实测返回了三条记录。",
    ],
)
def test_actions_and_mixed_reports(text):
    assert score(text) > 0


@pytest.mark.parametrize(
    "text",
    [
        "现场清点时找到了两把剪刀。",
        "演示图里的首条是目录，并没有实际检索。",
    ],
)
def test_without_an_information_lookup(text):
    assert score(text) == 0


def test_intent_is_distinct_from_a_noun_in_a_query():
    actual = "用短码查采购清单，第一条却是上季度的报价。"
    assert score(actual) == score(actual.replace("清单", "记录"))
    assert score(actual) > score("验收目标是用短码查采购清单，第一条应当是这周的报价。")


def test_low_priority_narrative_is_a_suggestion_not_a_decision(user):
    p = active(user)
    observation = "我选了靠窗座位，给我的两张票却都在过道边。"
    direct = "输入车次实测，前两条返回的终点都是外省。"
    assert 0 < score(observation) < score(direct)
    candidate = upload(user, "车窗.md", observation)["entry"]
    linked = link(user, p, direct)
    page = query(user, p)
    assert [r["id"] for r in page["items"]] == [linked["id"], candidate["id"]]
    assert page["items"][1]["state"] == "unlinked"
    assert not user.accounts.calls


@pytest.mark.parametrize(
    "text",
    [
        "月台铺设完毕，楼梯还有些潮。",
        "管道敷设完成，场地还没清理。",
        "设备保养结束，车间仍在通风。",
    ],
)
def test_compound_nouns_and_construction_are_not_actions(text):
    assert score(text) == 0
