"""Local portfolio questions must use the identity confirmed in the synthetic snapshot."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_portfolio import OWNER, Fake, ask, choose, finish, update

from app.api.workspace import COOKIE
from app.core.errors import AppError
from app.models.workspace import CaptureBase
from app.repositories import sessions
from app.repositories.database import database
from app.schemas.portfolio import Resume
from app.services.portfolio import Catalog
from workspace_trial.web import application

NAME = "松林工具"
NOTE = "甲区专属记录"
VERSION = "V8.6"


@pytest.fixture
def catalog(tmp_path):
    with database(tmp_path.resolve()) as factory:
        CaptureBase.metadata.create_all(factory.kw["bind"])
        yield Catalog(factory, None, Fake())


def setup_pair(c, first=NAME, second=NAME, *, wide=False):
    rows = c.reader.data[2]["records"]
    rows[1]["displayName"] = first
    rows[4]["displayName"] = second
    view = update(c)
    a, b = (view.snapshot.areas[i] for i in (1, 4))
    assert a.group != b.group
    view = choose(c, view, a, b)
    view = finish(
        c, view, a, project_wide=wide, status="finished", release=VERSION, released=True, note=NOTE
    )
    return view, a, b


def assert_first(message):
    assert VERSION in message and NOTE in message and "已上线" in message


def assert_isolated(message):
    assert VERSION not in message and NOTE not in message and "已上线" not in message


def assert_working(message):
    assert_isolated(message)
    assert "已由你标为在做" in message


@pytest.mark.parametrize(
    "case", ["same", "prefix", "suffix", "project", "renamed", "replaced", "distinct"]
)
def test_ask_across_identities_and_restart(tmp_path, case):
    fake = Fake()
    with database(tmp_path.resolve()) as factory:
        CaptureBase.metadata.create_all(factory.kw["bind"])
        c = Catalog(factory, None, fake)
        first = {"prefix": "松林", "suffix": "工具", "project": "小雨", "distinct": "雪山"}.get(
            case, NAME
        )
        second = "工具箱" if case == "project" else "彩页" if case in {"renamed", "replaced"} else NAME
        v, a, b = setup_pair(c, first, second, wide=case == "project")
        rows = fake.data[2]["records"]
        if case == "renamed":
            rows[1]["displayName"] = "森林记录"
            rows[4]["displayName"] = NAME
            v = update(c)
            a, b = v.snapshot.areas[1], v.snapshot.areas[4]
        if case == "replaced":
            choose(c, v, b, remove=True)
            rows[1]["instanceId"] = "different-instance"
            v = update(c)
            b = v.snapshot.areas[1]
            assert a.id != b.id
            v = choose(c, v, b)
        assert v.selected == [b]

        def verify(c):
            before = c.reader.calls
            q = b.name + "上线了吗？"
            for question in ("上线了吗？", q, b.parent + "的" + q, b.title + "已上线的版本是什么？"):
                assert_working(ask(c, v, question, b))
            assert_working(ask(c, v, b.parent + "的" + q))
            bare = ask(c, v, q)
            if case in {"same", "project"}:
                assert_isolated(bare)
                assert "选" in bare
            else:
                assert_working(bare)
            if case != "replaced":
                assert_first(ask(c, v, "上线了吗？", a))
                assert_first(ask(c, v, a.name + "上线了吗？", a))
                answer = ask(c, v, a.parent + "的" + a.name + "上线了吗？")
                assert_first(answer)
                if case == "renamed":
                    assert a.name in answer and NAME not in answer
            else:
                with pytest.raises(AppError) as missing:
                    ask(c, v, q, a)
                assert missing.value.code == "not_found"
            assert_first(ask(c, v, "哪些项目已上线？"))
            assert c.index(OWNER) == v and c.reader.calls == before

        verify(c)
    with database(tmp_path.resolve()) as factory:
        verify(Catalog(factory, None, fake))


@pytest.mark.parametrize("reverse", [False, True])
def test_conflicts_never_switch_context_or_compare_by_name_length(catalog, reverse):
    c = catalog
    v, a, b = setup_pair(c, "松林", NAME)
    if reverse:
        c.reader.data[2]["records"].reverse()
        v = update(c)
    for q, context in (
        ("松林上线了吗？", b),
        ("工具箱的松林上线了吗？", b),
        ("松林工具上线了吗？", a),
        ("松林和松林工具都上线了吗？", None),
        ("松林工具和松林都上线了吗？", None),
        ("松林工具加强版上线了吗？", None),
    ):
        answer = ask(c, v, q, context)
        assert_isolated(answer)
        assert "选" in answer
    assert_first(ask(c, v, "松林上线了吗？"))
    assert_working(ask(c, v, "松林工具上线了吗？"))
    assert_working(ask(c, v, "上线了吗？", b))


def resume(c, v, item):
    return c.resume(
        OWNER,
        Resume(
            area=item.id, revision=v.revision, confirm=True, confirmed_at=v.milestones[-1].confirmed_at
        ),
    )


def test_same_name_history_is_scoped_after_resuming_and_finishing_again(catalog):
    c = catalog
    v, a, b = setup_pair(c)
    v = resume(c, v, a)
    assert_first(ask(c, v, NAME + "上次版本是多少？", a))
    assert_working(ask(c, v, NAME + "上次版本是多少？", b))
    assert_isolated(ask(c, v, NAME + "上次版本是多少？"))
    v = finish(c, v, a, release="V9", released=False)
    assert_first(ask(c, v, "上次版本是多少？", a))
    current = ask(c, v, "上线了吗？", a)
    assert "V9" in current and "是否上线还没有确认" in current
    assert_isolated(current)
    assert_working(ask(c, v, NAME + "的历史版本？", b))


def test_whole_project_only_applies_to_its_own_group(catalog):
    c = catalog
    v, a, b = setup_pair(c, "小雨", "工具箱", wide=True)
    sibling = v.snapshot.areas[2]
    assert_first(ask(c, v, "工具箱上线了吗？", a))
    assert_first(ask(c, v, "版本？", sibling))
    assert_working(ask(c, v, "工具箱上线了吗？", b))
    c.reader.data[0][0]["displayName"] = "积木盒"
    v = update(c)
    assert_first(ask(c, v, "积木盒上线了吗？"))
    assert_working(ask(c, v, "工具箱上线了吗？"))
    v = resume(c, v, sibling)
    assert_first(ask(c, v, "上次版本？", a))
    assert_first(ask(c, v, "积木盒上次版本？"))
    assert_working(ask(c, v, "工具箱上次版本？", b))
    assert_isolated(ask(c, v, "哪些项目已上线？"))


@pytest.mark.parametrize(
    "question",
    [
        "这是已上线的项目吗？",
        "这是已完成的项目吗？",
        "已上线的版本？",
        "有哪些已上线的版本？",
        "有哪些已完成的工作？",
    ],
)
def test_singular_question_never_dumps_the_catalog(catalog, question):
    v, _, b = setup_pair(catalog)
    assert_working(ask(catalog, v, question, b))
    assert_first(ask(catalog, v, "哪些项目已上线？", b))
    assert_first(ask(catalog, v, "已完成的项目有哪些？"))


@pytest.mark.parametrize("other", ["松林发票", "松林上海", "雪松林"])
def test_unknown_name_containing_a_registered_name(catalog, other):
    v, _, _ = setup_pair(catalog, "松林", "文档")
    assert_isolated(ask(catalog, v, other + "上线了吗？"))
    assert_first(ask(catalog, v, "请问松林发布了吗？"))


def test_unknown_child_cannot_borrow_a_parent_release(catalog):
    v, _, _ = setup_pair(catalog, "小雨", "文档", wide=True)
    assert_isolated(ask(catalog, v, "工具箱的松林工具上线了吗？"))
    assert_first(ask(catalog, v, "工具箱的版本？"))


def test_short_name_cannot_redirect_or_fall_back_to_another_workspace(catalog):
    v, a, b = setup_pair(catalog, "甲", "乙")
    assert_isolated(ask(catalog, v, "乙上线了吗？", a))
    assert_working(ask(catalog, v, "乙上线了吗？", b))
    assert_first(ask(catalog, v, "甲上线了吗？", a))


def test_two_current_marks_in_the_same_group_need_the_workspace_id(catalog):
    rows = catalog.reader.data[2]["records"]
    rows[1]["displayName"] = rows[2]["displayName"] = NAME
    v = update(catalog)
    a, b = v.snapshot.areas[1:3]
    v = finish(catalog, v, a, release=VERSION, released=True, note=NOTE)
    v = finish(catalog, v, b, release="V2", note="乙区说明")
    question = "工具箱的松林工具上线了吗？"
    ambiguous = ask(catalog, v, question)
    assert "选" in ambiguous and NOTE not in ambiguous and "乙区说明" not in ambiguous
    assert_first(ask(catalog, v, question, a))
    second = ask(catalog, v, question, b)
    assert_isolated(second)
    assert "乙区说明" in second and "是否上线还没有确认" in second
    assert catalog.index(OWNER) == v


def test_history_in_the_name_is_not_a_request_for_previous_release(catalog):
    v, a, _ = setup_pair(catalog, "历史记录", "文档")
    v = resume(catalog, v, a)
    v = finish(catalog, v, a, release="V9")
    current = ask(catalog, v, "历史记录上线了吗？", a)
    assert "V9" in current and "是否上线还没有确认" in current
    assert_isolated(current)
    assert_first(ask(catalog, v, "历史记录上次版本？", a))


def test_historical_label_without_a_current_owner(catalog):
    v, a, b = setup_pair(catalog, NAME, "文档")
    catalog.reader.data[2]["records"][1]["displayName"] = "森林记录"
    v = update(catalog)
    assert_first(ask(catalog, v, NAME + "历史版本？"))
    assert_isolated(ask(catalog, v, NAME + "历史版本？", b))
    assert_isolated(ask(catalog, v, NAME + "上线了吗？"))
    assert_first(ask(catalog, v, "森林记录上线了吗？", a))
    catalog.reader.data[2]["records"][4]["displayName"] = NAME
    v = update(catalog)
    assert_working(ask(catalog, v, NAME + "上线了吗？"))
    assert_isolated(ask(catalog, v, NAME + "历史版本？"))
    assert_working(ask(catalog, v, NAME + "历史版本？", b))


@pytest.mark.parametrize(
    "question",
    [
        "这个工作区正在做什么？",
        "当前选中的项目在做什么？",
        "这个工作区今天有活动吗？",
        "这个项目今天有更新吗？",
        "现在正在做什么？",
        "枫叶正在做什么？",
        "这个项目完成了哪些工作？",
        "现在在做哪些功能？",
    ],
)
def test_single_workspace_does_not_expand_to_an_inventory(catalog, question):
    v, a, b = setup_pair(catalog, "杏树", "枫叶")
    sibling = v.snapshot.areas[2]
    v = choose(catalog, v, sibling)
    reply = ask(catalog, v, question, b)
    assert_working(reply)
    assert b.name in reply and a.name not in reply and sibling.name not in reply
    assert "无法" in reply
    if "今天" in question:
        assert "最近活动为" in reply
    if question.startswith("这个"):
        missing = ask(catalog, v, question)
        assert "选" in missing and sibling.name not in missing
        assert_isolated(missing)
    assert catalog.index(OWNER) == v and catalog.reader.calls == 1


@pytest.mark.parametrize("selected", [False, True])
def test_inventory_shortcuts_with_and_without_a_detail_context(catalog, selected):
    v, a, b = setup_pair(catalog, "杏树", "枫叶")
    sibling = v.snapshot.areas[2]
    v = choose(catalog, v, sibling)
    context = b if selected else None
    working = ask(catalog, v, "在做哪些？", context)
    assert b.name in working and sibling.name in working and a.name not in working
    done = ask(catalog, v, "哪些已完成？", context)
    assert_first(done)
    assert b.name not in done and sibling.name not in done
    today = ask(catalog, v, "今天有更新吗？", context)
    assert all(x.name in today for x in (a, b, sibling))
    assert "活动不代表" in today
    assert catalog.index(OWNER) == v and catalog.reader.calls == 1


def test_shortcuts_from_workspace_page_and_scoped_questions_through_api(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "static/workspace/workspace.js"
    hints = re.search(r"const hints=wide\?(\[.*?\]):", script.read_text())
    assert hints
    working, finished, today = json.loads(hints[1])
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    fake = Fake()
    for i in (1, 4):
        fake.data[2]["records"][i]["displayName"] = NAME
    prefix = "/api/v1/workspace/portfolio"
    with TestClient(
        application(None, tmp_path.resolve() / "trial"),
        base_url="http://127.0.0.1:8477",
        client=("127.0.0.1", 41333),
        headers={"X-Shizhi-Action": "1"},
    ) as client:
        state = client.app.state
        state.catalog.reader = fake
        cfg = state.config.read()
        client.cookies.set(COOKIE, sessions.login(state.db, cfg.invite, cfg.invite))

        def post(route, **data):
            response = client.post(prefix + route, json=data)
            assert response.status_code == 200
            return response.json()

        v = post("/update", revision=0, confirm=True)
        a, b, sibling = (v["snapshot"]["areas"][i]["id"] for i in (1, 4, 2))
        v = post(
            "/select", revision=v["revision"], confirm=True, action="include", areas=[a, b, sibling]
        )
        v = post(
            "/finish",
            revision=v["revision"],
            confirm=True,
            area=a,
            status="finished",
            release=VERSION,
            released=True,
            note=NOTE,
        )

        def query(question):
            return post("/ask", revision=v["revision"], area=b, question=question)["answer"]

        for question in (
            NAME + "上线了吗？",
            "文集的" + NAME + "上线了吗？",
            "这个工作区正在做什么？",
            "当前选中的项目在做什么？",
            "这个工作区今天有活动吗？",
        ):
            message = query(question)
            assert_working(message)
            assert "文集" in message and "叶片" not in message and "工具箱" not in message
        assert "叶片" in query(working)
        assert_first(query(finished))
        assert "叶片" in query(today)
        assert client.get(prefix).json() == v and fake.calls == 1


def test_summary_does_not_steal_detail_or_get_stolen_by_a_name(catalog):
    v, _, b = setup_pair(catalog, "今天", "明天")
    assert "活动不代表" in ask(catalog, v, "今天有更新吗？", b)
    assert "1 项" in ask(catalog, v, "当前在做哪些项目？", b)
    assert_working(ask(catalog, v, "当前工作区在做什么？", b))
