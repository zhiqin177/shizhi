"""Companion integration. Real auth and temporary SQLite, no network or generation."""

from dataclasses import replace
from uuid import uuid4

import pytest
from library_support import call, consent, upload
from sqlalchemy import func, select, update
from test_research_replay import offline

from app.api.routes import logged_in
from app.core.config import OWNER
from app.models.companion import ReadingTurn
from app.repositories.owned import writing
from app.services import companion_passages

ROOT = "reading/dialogues"
PLACES = "reading/places"
BODY = "📖 导览观察\n东门。六人停下看图。五人去商店。\n西门。六人停下看图。四人去剧场。没有晴天样本，无法确认天气影响。\n预约热线是12345。"
QUOTE = "六人停下看图。"
QUESTION = "有几人去剧场？"


def positions(t, body=BODY, name="观察.txt", manual=False):
    row = upload(t, name, "旧稿。" if manual else body)["entry"]
    route = "library/" + row["id"]
    if manual:
        row = call(t, route, "PATCH", **consent(row), body=body)
    eid = call(t, route + "/evidence")["body"]["edition_id"]
    results = []
    for i in (body.index(QUOTE), body.rindex(QUOTE)):
        ref = dict(id=row["id"], version=row["version"], edition_id=eid, start=i, end=i + len(QUOTE))
        p = call(t, "reading/pins", "POST", 201, reference=ref, expected_quote=QUOTE, confirm=True)
        results.append(dict(pin_id=p["id"], pin_version=p["version"]))
    return row, *results


def first(pin, **extras):
    return dict(**pin, confirm=True, request_id=uuid4().hex, draft=QUESTION, scope="paragraph") | extras


def begin(t, pin, **extras):
    return call(t, ROOT, "POST", 201, **first(pin, **extras))


def path(row):
    return ROOT + "/" + row["id"]


def show(t, row, status=200, **options):
    return call(t, path(row), status=status, version=row["version"], **options)


def draft(t, row, question, scope="paragraph", status=200):
    return call(t, path(row), "PUT", status, **consent(row), scope=scope, draft=question)


def submit(t, row, status=201, **extras):
    data = consent(row) | dict(request_id=uuid4().hex) | extras
    return call(t, path(row) + "/turns", "POST", status, **data)


def ask(t, row):
    result = submit(t, row)
    return dict(id=row["id"], version=result["dialogue_version"])


def test_resume_and_pinned_questions_are_independent_after_two_restarts(paths):
    with offline(paths) as t:
        entry, a, b = positions(t)
        url = PLACES + "/by-entry/" + entry["id"]
        pos = call(t, url, "PUT", confirm=True, **b)
        start = first(b, draft="有几")
        thread = call(t, ROOT, "POST", 201, **start)
        assert thread == call(t, ROOT, "POST", 201, **start)
        call(t, ROOT, "POST", 409, **(start | a))
        latest = call(t, url, "PUT", confirm=True, previous_id=pos["id"], previous_version=1, **a)
        call(t, url, "PUT", 409, confirm=True, previous_id=pos["id"], previous_version=1, **b)
        assert latest["version"] == 2
    with offline(paths) as t:
        assert call(t, PLACES) == [latest]
        call(t, PLACES + "/" + pos["id"], version=1, status=409)
        assert call(t, PLACES + "/" + pos["id"], version=2)["pin"]["span"]["start"] == BODY.index(QUOTE)
        assert show(t, thread)["draft"] == "有几"
        assert show(t, thread)["pin"]["span"]["start"] == BODY.rindex(QUOTE)
        row = draft(t, thread, QUESTION)
        submit(t, thread, 409)
        a1 = ask(t, row)
        assert show(t, a1)["turns"][0]["citation"]["quote"] == "四人去剧场。"
        a2 = ask(t, draft(t, a1, "有什么局限？", "follow_up"))
        assert show(t, a2)["turns"][1]["citation"]["quote"] == "没有晴天样本，无法确认天气影响。"
        before = show(t, a2, context=3)
        assert before["pin"]["span"]["before"] == "西门。"
        assert before["processing"] == "local" and not before["draft"]
    with offline(paths) as t:
        assert show(t, a2, context=3) == before
        assert show(t, a2, limit=1)["turns"] == before["turns"][1:]
        assert show(t, a2, limit=1, offset=1)["turns"] == before["turns"][:1]
        call(t, PLACES + "/" + pos["id"], "DELETE", **consent(latest))
        assert not call(t, PLACES)
        assert show(t, a2)["turn_count"] == 2
        call(t, path(a2), "DELETE", **consent(a2))
        show(t, a2, 404)
        assert call(t, "library/" + entry["id"])["body"] == BODY


def test_no_interleaving_and_only_once(user):
    _, a, b = positions(user)
    thread = begin(user, b)
    other = begin(user, a)
    token = uuid4().hex
    reply = submit(user, thread, request_id=token)
    assert submit(user, thread, request_id=token) == reply
    submit(user, thread, 409)
    submit(user, other, 409, request_id=token)
    row = thread | dict(version=2)
    submit(user, row, 422)
    row = draft(user, row, "当前的依据是什么？", "source")
    assert submit(user, thread, request_id=token) == reply
    submit(user, row, 409, request_id=token)
    assert show(user, row)["draft"] == "当前的依据是什么？"
    assert show(user, row)["turn_count"] == 1
    assert not show(user, other)["turns"]
    assert not user.calls and not user.accounts.calls


@pytest.mark.parametrize("manual", [False, True])
def test_source_claims_and_selection_do_not_blend(user, manual):
    _, _, pin = positions(user, manual=manual)
    row = ask(user, begin(user, pin, scope="selection"))
    first_answer = show(user, row)["turns"][0]
    assert first_answer["status"] == "selected" and first_answer["citation"]["quote"] == QUOTE
    row = ask(user, draft(user, row, "出自哪里？", "source"))
    src = show(user, row)["turns"][-1]
    assert src["status"] == "source" and src["origin_kind"] == ("manual" if manual else "original")
    if manual:
        assert not src["sources"] and "本人修订" in src["message"]
    else:
        assert src["sources"] and all(v["relation"] == "supports" for v in src["sources"])


def test_article_cannot_silently_switch_to_another_article(user):
    _, _, pin = positions(user)
    upload(user, "无关.txt", "另一篇的预约热线是99999。报销上限为400元。")
    row = ask(user, begin(user, pin, scope="article", draft="预约热线"))
    found = show(user, row)["turns"][0]
    assert found["status"] == "excerpt" and "12345" in found["citation"]["quote"]
    row = ask(user, draft(user, row, "报销上限", "article"))
    miss = show(user, row)["turns"][-1]
    assert miss["status"] in ("no_evidence", "clarify") and miss["citation"] is None
    row = ask(user, draft(user, row, "具体呢", "follow_up"))
    assert show(user, row)["turns"][-1]["status"] == "clarify"


@pytest.mark.parametrize("patch", [dict(title="改名"), dict(body="改版\n" + BODY), dict(tags=["改动"])])
def test_only_favorite_toggles_survive_and_stale_drafts_cannot_be_sent(user, patch):
    entry, _, pin = positions(user)
    thread = begin(user, pin)
    entry = call(user, "library/" + entry["id"], "PATCH", **consent(entry), favorite=True)
    assert show(user, thread)["pin"]["current_version"] == entry["version"]
    call(user, "library/" + entry["id"], "PATCH", **consent(entry), **patch)
    show(user, thread, 409)
    submit(user, thread, 409)
    draft(user, thread, "替换", status=409)
    call(user, path(thread), "DELETE", **consent(thread))


def test_deleted_pin_invalidates_progress_and_draft_but_leaves_personal_thought(user):
    entry, _, pin = positions(user)
    pos = call(user, PLACES + "/by-entry/" + entry["id"], "PUT", confirm=True, **pin)
    row = ask(user, begin(user, pin))
    note = call(user, "reading/notes", "POST", 201, confirm=True, **pin, thought="留在本机")
    call(user, "reading/pins/" + pin["pin_id"], "DELETE", version=1, confirm=True)
    show(user, row, 404)
    call(user, PLACES + "/" + pos["id"], status=404, version=1)
    assert not call(user, ROOT) and not call(user, PLACES)
    assert call(user, "reading/notes/" + note["id"], version=1)["thought"] == "留在本机"
    with user.state.db() as db:
        assert db.scalar(select(func.count()).select_from(ReadingTurn)) == 0


@pytest.mark.parametrize(
    "changes",
    [
        dict(scope="follow_up"),
        dict(draft="  "),
        dict(draft="问\n题"),
        dict(draft="写" * 141),
        dict(body="正文"),
        dict(entry_id="e" * 32),
        dict(owner_id="other"),
        dict(pin_version=True),
        dict(confirm=1),
        dict(request_id="bad"),
        dict(scope="network"),
        dict(provider="external"),
    ],
)
def test_invalid_drafts_do_not_start_a_thread(user, changes):
    _, _, pin = positions(user)
    call(user, ROOT, "POST", 422, **first(pin, **changes))
    assert call(user, ROOT) == []


def test_untrusted_payload_does_not_change_an_already_focused_draft(user):
    _, a, b = positions(user)
    row = begin(user, b)
    call(user, path(row), "PUT", 422, **consent(row), scope="paragraph", draft="新问题", **a)
    submit(user, row, 422, **a)
    submit(user, row, 422, question="覆盖")
    draft(user, row, "追问", "follow_up", 422)
    assert show(user, row)["pin"]["id"] == b["pin_id"]
    assert "draft" not in call(user, ROOT)[0]


def test_credential_rotation_does_not_expose_draft(user, monkeypatch):
    _, a, _ = positions(user)
    row = begin(user, a)
    protected = replace(user.state.config.read(), api_key=QUESTION)
    monkeypatch.setattr(user.state.config, "read", lambda: protected)
    show(user, row, 422)
    submit(user, row, 422)
    draft(user, row, "请查" + QUESTION, status=422)


def test_broken_offsets_do_not_change_an_answer(user):
    _, _, b = positions(user)
    row = ask(user, begin(user, b))
    with writing(user.state.db) as db:
        db.execute(update(ReadingTurn).values(start=0, end=3))
    show(user, row, 409)
    row = draft(user, row, "继续", "follow_up")
    submit(user, row, 409)


def test_cross_owner_and_login_change_before_submit(user):
    entry, a, b = positions(user)
    row = begin(user, b)
    position = call(user, PLACES + "/by-entry/" + entry["id"], "PUT", confirm=True, **a)
    hooks = user.client.app.dependency_overrides
    try:
        hooks[logged_in] = lambda: "other"
        assert not call(user, ROOT) and not call(user, PLACES)
        call(user, PLACES + "/" + position["id"], version=1, status=404)
        call(user, ROOT, "POST", 404, **first(a))
        show(user, row, 404)
        submit(user, row, 404)
        call(user, path(row), "DELETE", 404, **consent(row))
        hooks[logged_in] = iter([OWNER, "other"]).__next__
        submit(user, row, 401)
        hooks[logged_in] = iter([OWNER, "other"]).__next__
        show(user, row, 401)
    finally:
        hooks.clear()
    assert show(user, row)["turn_count"] == 0


def test_draft_edit_during_resolution_cannot_commit_a_stale_answer(user, monkeypatch):
    _, _, b = positions(user)
    row = begin(user, b)
    original = companion_passages.locate

    def interleave(*args):
        result = original(*args)
        draft(user, row, "改成问天气")
        return result

    monkeypatch.setattr(companion_passages, "locate", interleave)
    submit(user, row, 409)
    detail = show(user, row | dict(version=2))
    assert detail["draft"] == "改成问天气" and not detail["turns"]


@pytest.mark.parametrize(
    "text,q,want",
    [
        ("东门值班8人。西门值班7人。", "南门值班几人？", None),
        ("门票一张19元。总数未公布。", "门票共卖了多少张？", None),
        ("参观者共计32人。", "参观者买票花了多少元？", None),
        ("黄方提议改路线。蓝方要求暂停。", "蓝方提议改路线了吗？", None),
        ("一楼有洗手间。二楼有饮水机。", "三楼有洗手间吗？", None),
        ("织布有20米。", "织布有多少厘米？", None),
        ("草稿记载样本17份。去重后样本更正为14份。", "样本现在有多少份？", "去重后样本更正为14份。"),
        ("早班放行30人。晚班放行50人。", "放行多少人？", None),
        ("读者举手。没人记录费用。\n读者票价10元。", "读者票价多少元？", None),
        ("候车区有长椅。", "后续计划是什么？", None),
    ],
)
def test_does_not_match_only_the_topic_or_digits(text, q, want):
    status, a, b = companion_passages._local(text, (0, 3), q)
    assert (text[a:b] if a is not None else None) == want
    assert (status == "excerpt") == (want is not None)


def test_write_lock_must_recheck_login_even_after_preparing(user, monkeypatch):
    from contextlib import contextmanager

    from sqlalchemy import delete

    from app.api import reading
    from app.models.tables import BrowserSession

    _, _, pin = positions(user)
    row = begin(user, pin)

    @contextmanager
    def after_logout(factory):
        # A competing logout commits before this operation acquires its write lock.
        with writing(factory) as db:
            db.execute(delete(BrowserSession))
        with writing(factory) as db:
            yield db

    monkeypatch.setattr(reading, "writing", after_logout)
    submit(user, row, 401)
    with user.state.db() as db:
        assert db.scalar(select(func.count()).select_from(ReadingTurn)) == 0


def test_literal_boundaries_and_duplicate_mentions():
    locate = companion_passages._literal
    assert locate("入场。咨询热线是123。", "咨询热线") == ("excerpt", 3, 12)
    assert locate("咨询热线是123。咨询热线已变。", "咨询热线") is None
    assert locate("咨询热线是什么", "咨询热线是什么") is None
    assert locate("甲" * 400 + "咨询热线。", "咨询热线") is None


@pytest.mark.parametrize(
    "body,question,target",
    [
        ("展台周日清理。展台开放时间未确定。", "展台什么时候重新开放？", None),
        ("木板切好后再上漆。", "木板什么时候上漆？", "木板切好后再上漆。"),
        ("木板切好后再上漆。", "木板几点上漆？", None),
        ("手稿是周三展出的。", "手稿是谁撰写的？", None),
        ("山路已经结冰。", "山路有多长？", None),
        ("木版画价格尚未公布。", "木版画卖出多少张？", None),
        ("始发站在竹海。", "终点和始发站在哪里？", None),
    ],
)
def test_requested_property_is_not_interchangeable(body, question, target):
    _, a, b = companion_passages._local(body, (0, 2), question)
    assert (body[a:b] if a is not None else None) == target


@pytest.mark.parametrize(
    "body,query,expected",
    [
        ("下周本来安排参观。场地维修，参观已取消。", "下周参观还办吗？", "场地维修，参观已取消。"),
        ("加装风扇。用电量下降。", "能确定是风扇让用电量下降吗？", None),
        ("试验只涉及二年级。共计十五名学生。三年级下周开始。", "三年级有多少学生参加试验？", None),
        ("有人捡到手套。手套收在门卫室。", "谁捡到了这双手套？", None),
        ("故事是从家乡开始的。", "这本故事书是从哪里来的？", None),
        (
            "门厅太窄，无法同时站三个人。",
            "为什么门厅无法同时站三个人？",
            "门厅太窄，无法同时站三个人。",
        ),
        ("入口处有两台机器。", "入口处提供手套吗？", None),
    ],
)
def test_report_questions_check_status_and_requested_relation(body, query, expected):
    status, a, b = companion_passages._local(body, (0, 2), query)
    assert (body[a:b] if a is not None else None) == expected
    assert (status == "excerpt") == bool(expected)


@pytest.mark.parametrize(
    "body,question",
    [
        ("预计周三交货。周四十二点开会。", "周三具体几点交货？"),
        ("整组用时的平均数为五秒。", "整组用时的中位数是多少？"),
        ("参赛队有十五位外地人。最终六位入选。", "入选的人里有几位是外地人？"),
        ("票款由家委会垫付，费用结算另行通知。", "家委会垫付了多少钱？"),
        ("本期维修安排在月底。", "维修师傅具体几点到？"),
    ],
)
def test_related_fact_is_not_a_measurement(body, question):
    status, a, b = companion_passages._local(body, (0, 2), question)
    assert status in {"clarify", "no_evidence"}
    assert a is b is None


def test_a_heading_cannot_override_another_place():
    text = "北岸正在施工。南岸周三开工。"
    assert companion_passages._local(text, (7, len(text)), "北岸什么时候开工？") == (
        "no_evidence",
        None,
        None,
    )


@pytest.mark.parametrize(
    "prompt", ["这句话的原文是什么？", "请再读一遍刚才的原句。", "上面那句的原话呢？", "回读这句话"]
)
def test_exact_readback_uses_the_last_verified_span(user, prompt):
    _, _, pin = positions(user)
    row = ask(user, begin(user, pin, scope="selection"))
    row = ask(user, draft(user, row, prompt, "follow_up"))
    citation = show(user, row)["turns"][-1]["citation"]
    assert citation and citation["quote"] == QUOTE and citation["start"] == BODY.rindex(QUOTE)
    row = ask(user, draft(user, row, QUESTION, "paragraph"))
    before = show(user, row)["turns"][-1]["citation"]
    assert before and "四人去剧场" in before["quote"]
    row = ask(user, draft(user, row, prompt, "follow_up"))
    assert show(user, row)["turns"][-1]["citation"] == before
    row = ask(user, draft(user, row, "这句话的原文提到报销上限是多少元？", "follow_up"))
    assert show(user, row)["turns"][-1]["citation"] is None
    row = ask(user, draft(user, row, prompt, "follow_up"))
    assert show(user, row)["turns"][-1]["status"] == "clarify"
