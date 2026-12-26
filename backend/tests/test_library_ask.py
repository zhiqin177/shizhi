"""Cross-document read API. Do not send free questions to providers."""

import pytest
from library_support import call, consent, project, upload
from sqlalchemy import delete, event, update
from test_project_topics import link
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Edition, Entry, Origin, ProjectLink
from app.models.tables import BrowserSession
from app.repositories.owned import writing
from app.services import library_ask

ASK = "library/ask"
REF = ASK + "/reference"
QUESTION = "橙杉社第一天和第二天各剪了几张？"
A = "橙杉社第一天剪好了八张窗花。"
B = "橙杉社第二天剪好了五张窗花。"


def ask(user, q=QUESTION, **data):
    return call(user, ASK, "POST", q=q, **data)


def add(user, *bodies):
    for n, b in enumerate(bodies):
        upload(user, f"观测{n}.md", b)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"q": " "},
        {"q": 7},
        {"q": "段落\n外发"},
        {"q": "题" * 141},
        {"q": "书", "owner_id": "other"},
        {"q": "书", "send": True},
        {"q": "书", "limit": 10},
        {"q": "书", "project_id": "bad"},
        {"q": "书", "body": "任意原文"},
    ],
)
def test_invalid_questions(user, payload):
    call(user, ASK, "POST", 422, **payload)
    assert not user.accounts.calls


def test_two_days_newest_not_final_and_missing_answer(user):
    add(user, B)
    part = ask(user)
    assert part["status"] == "partial"
    assert [i["quote"] for i in part["items"]] == [B]
    upload(user, "第一天.md", A)
    full = ask(user)
    assert full["status"] == "evidence"
    assert full["schema_version"] == "library.ask.v1"
    assert full["queries"][0] == QUESTION and 1 < len(full["queries"]) <= 5
    assert {i["quote"] for i in full["items"]} == {A, B}
    for item in full["items"]:
        result = call(user, REF, "POST", **item)
        assert result.pop("body") == item["quote"] and result == item
    assert not user.accounts.calls


def test_one_question_two_entries_no_implicit_rollup(user):
    add(user, "记录甲写道昨晚报时钟响了五声。", "记录乙写道昨晚报时钟响了七声。")
    result = ask(user, "昨晚报时钟响了五声还是七声？")
    assert result["status"] == "conflict" and len(result["items"]) == 2
    assert all(c not in result["message"] for c in "五七57")


def test_new_and_old_do_not_merge(user):
    add(user, "湖畔初稿记下12株发芽。\n复核后湖畔发芽数更正为11株。")
    result = ask(user, "更正后，湖畔有几株发芽？")
    assert len(result["items"]) == 1
    assert "11株" in result["items"][0]["quote"]


def test_unsupported_fact_cannot_become_a_price(user):
    add(user, "东棚的幼苗比往年早发芽，是否由补光引起尚未证实。")
    result = ask(user, "东棚补光花了多少钱？")
    assert result["status"] == "partial" and len(result["items"]) == 1
    assert "金额" not in result["items"][0]["quote"]


def test_project_and_link_recheck_without_bumping_version(user):
    target, other = project(user), project(user, "另一个项目")
    link(user, target, A)
    link(user, other, B, "另一份.md")
    result = ask(user, project_id=target["id"])
    (hit,) = result["items"]
    assert hit["quote"] == A and hit["project_id"] == target["id"]
    call(user, REF, "POST", 409, **{**hit, "project_id": other["id"]})
    with writing(user.state.db) as db:
        db.execute(delete(ProjectLink).where(ProjectLink.entry_id == hit["id"]))
    call(user, REF, "POST", 409, **hit)
    assert not ask(user, project_id=target["id"])["items"]


@pytest.mark.parametrize(
    ("patch", "code"),
    [
        ({"owner_id": "other"}, 422),
        ({"quote": "原件中不存在的句子"}, 409),
        ({"title": "误配标题"}, 409),
        ({"version": True}, 422),
        ({"start": False}, 422),
        ({"end": 0}, 422),
        ({"start": -1}, 422),
        ({"end": 500}, 422),
        ({"end": 301}, 409),
        ({"edition_id": "1" * 32}, 409),
        ({"id": "1" * 32}, 404),
        ({"version": 3333}, 409),
    ],
)
def test_client_metadata_is_never_proof(user, patch, code):
    add(user, A)
    (item,) = ask(user)["items"]
    call(user, REF, "POST", code, **{**item, **patch})


def test_emoji_offsets_reopen_restart_and_edited_body(paths):
    body = "🍁观察者。" * 300 + A
    with offline(paths) as user:
        row = upload(user, "手册.md", body)["entry"]
        (hit,) = ask(user)["items"]
        assert hit["start"] > 1000
        assert body[hit["start"] : hit["end"]] == hit["quote"] == A
    with offline(paths) as user:
        assert call(user, REF, "POST", **hit)["body"] == body
        call(user, "library/" + row["id"], "PATCH", **consent(row), body=B)
        call(user, REF, "POST", 409, **hit)
        assert not ask(user)["items"]


@pytest.mark.parametrize("mutation", ["edited", "erased_source", "forged_edition"])
def test_new_snapshot_vetoes_stale_result(user, monkeypatch, mutation):
    add(user, A)
    original = library_ask._answer

    def race(*args):
        result = original(*args)
        with writing(user.state.db) as db:
            if mutation == "edited":
                db.execute(update(Entry).values(version=99))
            if mutation == "erased_source":
                db.execute(delete(Origin))
            if mutation == "forged_edition":
                db.execute(update(Edition).values(body="另一个版本"))
        return result

    monkeypatch.setattr(library_ask, "_answer", race)
    call(user, ASK, "POST", 409, q=QUESTION)


@pytest.mark.parametrize("route", [ASK, REF])
def test_revoked_session_before_return(user, route):
    add(user, A)
    data = {"q": QUESTION} if route == ASK else ask(user)["items"][0]
    factory = user.state.db
    engine = factory.kw["bind"]
    closed = []

    def logout(_conn, _cursor, sql, *unused):
        if closed or "from library_entries" not in sql.lower():
            return
        closed.append(True)
        with writing(factory) as db:
            db.execute(delete(BrowserSession).where(BrowserSession.owner_id == OWNER))

    event.listen(engine, "before_cursor_execute", logout)
    try:
        call(user, route, "POST", 401, **data)
        assert closed
    finally:
        event.remove(engine, "before_cursor_execute", logout)


@pytest.mark.parametrize(
    "q,bodies,status,selected",
    [
        ("松影的湿度是多少？", ["松影温度为18度。", "松影湿度为65%。"], "evidence", [1]),
        ("平岚的收入是多少？", ["平岚的利润为39万元。"], "empty", []),
        ("雨露社的社长是谁？", ["秋叶社的社长是阿青。", "雨露社的副社长是小花。"], "empty", []),
        ("绿枝的实测长度是多少？", ["绿枝的实测长度由7名成员完成测量。"], "empty", []),
        (
            "星辉三代的实测功耗是多少？它的实测续航呢？",
            ["星辉二代的实测续航为2小时。", "星辉三代实测功耗为7瓦。"],
            "partial",
            [1],
        ),
        ("一号营地和二号营地各有什么？", ["一号营地有食堂。", "二号营地有球场。"], "evidence", [0, 1]),
        (
            "blue house 和 green ferry 各有什么？",
            ["The blue house has a pool.", "The green ferry has 5 seats.", "The blue ferry is bigger."],
            "evidence",
            [0, 1],
        ),
        (
            "谁是栖林大会的主持人？",
            ["栖林大会的主持人是阿庆。", "栖林大会的主持人是小杜。"],
            "conflict",
            [0, 1],
        ),
        (
            "银叶剧院的集合地点在哪里？",
            ["银叶剧院的集合地点在南门。", "银叶剧院的集合地点在北门。"],
            "conflict",
            [0, 1],
        ),
        (
            "荷塘室的押金是多少？南湖室的押金是多少？",
            ["荷塘室押金为32元。", "南湖室押金为40元。"],
            "evidence",
            [0, 1],
        ),
        (
            "水杉湖3月12日的成交量是多少？",
            ["水杉湖3月12日的成交额为230元。", "水杉湖3月11日成交量为6吨。"],
            "empty",
            [],
        ),
    ],
)
def test_each_part_needs_its_own_evidence(user, q, bodies, status, selected):
    add(user, *bodies)
    result = ask(user, q)
    assert result["status"] == status
    assert sorted(i["quote"] for i in result["items"]) == sorted(bodies[i] for i in selected)
    assert not user.accounts.calls


def test_restrict_evidence_count_and_queries(user):
    add(user, *[f"白铜厂裁纸班的班组{n}正待交接。" for n in range(12)])
    result = ask(user, "白铜厂裁纸班")
    assert len(result["items"]) == 6 and len(result["queries"]) <= 5 and result["truncated"]
    assert result["status"] == "partial"


@pytest.mark.parametrize(
    ("question", "observations", "state"),
    [
        ("清河馆的展演日期是哪天？", ["清河馆的展演日期尚未确定。"], "partial"),
        ("冬泉馆的门票多少钱？", ["冬泉馆的门票已经开售。"], "partial"),
        (
            "梧桐站三月五日和三月六日的雨量各是多少？",
            ["梧桐站三月五日的雨量为九毫米。", "梧桐站三月六日的雨量为五毫米。"],
            "evidence",
        ),
        ("玉湖社和春草社各买了几把扇子？", ["玉湖社买了两把扇子。"], "partial"),
        (
            "烟溪厅的布展负责人是谁，开放日期是哪天？",
            ["烟溪厅的布展负责人是木舟。", "烟溪厅的开放日期是五月十日。"],
            "evidence",
        ),
    ],
)
def test_undetermined_dates_and_related_clues(user, question, observations, state):
    add(user, *observations)
    result = ask(user, question)
    assert result["status"] == state
    assert {i["quote"] for i in result["items"]} == set(observations)
