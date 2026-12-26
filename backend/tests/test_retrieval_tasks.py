"""Multi-question tests use the same public route, proof reader and local database."""

import pytest
from test_library_retrieval import add, find, quote, scope

from app.services.retrieval_intent import analyze
from app.services.retrieval_tasks import separate


def test_partial_and_paging_are_independent_of_rank(user):
    q = "涟舟会员何时到期？黄钟年费是多少？"
    add(user, "申请", "涟舟会员申请期限为三个工作日。")
    other = add(user, "费用", "黄钟年费为 288 元。")
    before = find(user, q)
    assert before["status"] == "no_evidence" and "第 1 问" in before["clarify"]
    assert "288" in quote(user, before["items"][0])
    one = add(user, "会员", "涟舟会员到期日为 2027 年 3 月 10 日。")
    for offset, row in enumerate((one, other)):
        got = find(user, q, limit=1, offset=offset)
        assert got["status"] == "ok" and got["items"][0]["id"] == row["id"]
        quote(user, got["items"][0])
    for row in (one, other):
        limited = find(user, q, **scope(row))
        assert limited["status"] == "no_evidence"
        assert all(x["id"] == row["id"] for x in limited["items"])
    assert find(user, q, favorite=True)["status"] == "empty"


def test_distant_facts_keep_real_offsets(user):
    text = "木舟年费为 98 元。" + "远方山林。" * 120 + "白屿票价为 60 元。"
    add(user, "行程", text)
    got = find(user, "木舟年费是多少？白屿票价是多少？")
    assert got["status"] == "ok" and got["total"] == 2
    assert got["items"][0]["end"] < got["items"][1]["start"]
    for value, hit in zip(["98 元", "60 元"], got["items"], strict=True):
        assert value in quote(user, hit)


def test_follow_up_keeps_generation_and_does_not_invent_a_winner(user):
    add(user, "白榆", "白榆二代实测功耗为 10 W。")
    add(user, "另一代", "白榆三代实测首字延迟为 60 毫秒。")
    q = "白榆二代的功耗是多少？它的首字延迟呢？"
    page = find(user, q)
    assert page["status"] == "no_evidence" and "第 2 问" in page["clarify"]
    assert "10 W" in quote(user, page["items"][0])
    add(user, "同一代", "白榆二代实测首字延迟为 95 毫秒。")
    page = find(user, q)
    assert page["status"] == "ok"
    assert "95 毫秒" in quote(user, page["items"][1])
    assert find(user, "白榆和飞星哪个更快？它的首字延迟是多少？")["status"] == "clarify"


def test_no_partial_success_on_six_tasks(user):
    add(user, "标价", "九柳年费为 58 元。")
    first = "九柳年费是多少？"
    assert find(user, first * 6)["status"] == "clarify"
    repeat = find(user, first * 5)
    assert repeat["status"] == "ok" and repeat["total"] == 1


@pytest.mark.parametrize(
    "q",
    [
        "《梅林？答疑》年费是多少？",
        "宁海的年费和功耗各是多少？",
        "青青？",
        "年费是 100 元吗？？",
        "哪一个更大？",
    ],
)
def test_question_punctuation_does_not_imply_two_tasks(q):
    assert not separate(analyze(q)).questions


def test_two_measures_two_names_no_borrowing(user):
    q = "兰草的年费比青松高多少？月费呢？"
    for i, fact in enumerate(["兰草年费为 100 元。", "青松年费为 50 元。", "兰草月费为 10 元。"]):
        add(user, f"项目{i}", fact)
    page = find(user, q)
    assert page["status"] == "no_evidence" and page["total"] == 3
    add(user, "第四项", "青松月费为 6 元。")
    page = find(user, q)
    assert page["status"] == "ok" and page["total"] == 4
    for hit in page["items"]:
        quote(user, hit)


def test_one_follow_up_can_refer_to_two_facts_but_not_a_comparison():
    plans = separate(analyze("棠溪二代的功耗是多少？它的噪声呢？那棠溪三代的这两项又是多少？"))
    assert plans.questions == (
        "棠溪二代的功耗是多少？",
        "棠溪二代的噪声是多少？",
        "棠溪三代的功耗是多少？",
        "棠溪三代的噪声是多少？",
    )
    assert not separate(analyze("清河和红枫哪个更快？它的噪声呢？")).questions


def test_a_changed_second_page_invalidates_completeness(user, monkeypatch):
    from app.core.config import OWNER
    from app.repositories.owned import writing
    from app.services import library, retrieval

    add(user, "纸鸢", "纸鸢年费为 50 元。")
    other = add(user, "流云", "流云月费为 7 元。")
    q = "纸鸢年费是多少？流云月费是多少？"
    page = find(user, q, limit=1)
    assert page["status"] == "ok" and other["id"] not in str(page)
    versions = retrieval.selected_versions

    def update_second(db, owner, request, response):
        bound = versions(db, owner, request, response)
        assert other["id"] in bound
        with writing(user.state.db) as writer:
            library.remove(writer, OWNER, other["id"], other["version"])
        return bound

    monkeypatch.setattr(retrieval, "selected_versions", update_second)
    assert find(user, q, limit=1, status=404)["error"]["code"] == "not_found"
