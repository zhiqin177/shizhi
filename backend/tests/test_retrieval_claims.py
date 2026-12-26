"""Never move a property onto a different subject in the same document."""

import pytest
from test_library_retrieval import add, find, quote


@pytest.mark.parametrize("separator", ["。", "，", "；"])
@pytest.mark.parametrize(
    "subject,rest,question",
    [
        ("苍山的温度为 35 °C", "的噪声为 18 dB。", "苍山的噪声是多少？"),
        ("苍山支持拍照", "支持打印。", "苍山支持打印吗？"),
    ],
)
def test_new_subject_between_claims(user, separator, subject, rest, question):
    add(user, "异项", subject + separator + "远洲" + rest)
    assert find(user, question)["status"] != "ok"
    assert find(user, "苍山的年费是多少？" + question)["status"] != "ok"
    add(user, "对应项", subject + separator + "苍山" + rest)
    page = find(user, question)
    assert page["status"] == "ok" and "苍山" + rest in quote(user, page["items"][0])


def test_adjacent_opposite_claims_are_both_visible(user):
    text = "近水支持打印。近水不支持打印。"
    add(user, "两种说法", text)
    page = find(user, "近水支持打印吗？")
    assert quote(user, page["items"][0]) == text


def test_day_price_does_not_become_a_general_price(user):
    add(user, "价目", "兰湾的票价为 70 元。")
    add(user, "附表", "兰湾在工作日的票价为 40 元。")
    page = find(user, "兰湾的票价是多少？兰湾在节假日的票价是多少？")
    assert page["status"] == "no_evidence"
    assert "70 元" in quote(user, page["items"][0])
    assert all(x["kind"] != "result" for x in page["items"] if "工作日" in x["quote"])
    assert find(user, "兰湾在工作日的票价是多少？")["status"] == "ok"


@pytest.mark.parametrize(
    "q,text",
    [
        ("漠秋支持打印吗？", "漠秋支持上传，但松柏支持打印。"),
        ("漠秋能打印吗？", "漠秋支持上传，松柏支持打印。"),
        ("漠秋的噪声是多少？", "漠秋的功耗为 30 W。实测松柏的噪声为 39 dB。"),
    ],
)
def test_conjunction_does_not_hide_a_change_of_actor(user, q, text):
    add(user, "双主体", text)
    assert find(user, q)["status"] != "ok"


def test_qualified_negation_retains_the_same_actor(user):
    add(user, "单主体", "漠秋支持上传，但暂不支持打印。")
    got = find(user, "漠秋支持打印吗？")
    assert got["status"] == "ok"
    assert "暂不支持打印" in quote(user, got["items"][0])


@pytest.mark.parametrize("left,right", [(True, True), (False, True), (True, False)])
@pytest.mark.parametrize("reverse", [True, False])
def test_an_invalid_high_score_in_the_middle_does_not_hide_endpoints(user, left, right, reverse):
    start = "碧波的功耗为 19 W。" if left else "碧波的容量为 16 L。"
    end = "朝露的噪声为 27 dB。" if right else "朝露的电压为 9 V。"
    middle = "碧波的温度为 32 ℃，实测卷柏的功耗为 93 W。\n朝露的重量为 3 kg，实测卷柏的噪声为 39 dB。"
    pad = "按时间登记本轮的测试过程。" * 450
    add(user, "报告", "\n".join([start, pad, middle, pad, end]))
    clauses = ["碧波的功耗是多少？", "朝露的噪声是多少？"]
    page = find(user, "".join(reversed(clauses) if reverse else clauses))
    assert page["status"] == ("ok" if left and right else "no_evidence")
    evidence = [quote(user, item) for item in page["items"] if item["kind"] == "result"]
    assert len(page["items"]) == len(evidence) == left + right
    assert all("卷柏" not in text for text in evidence)
    assert any(start in text for text in evidence) == left
    assert any(end in text for text in evidence) == right


def test_title_only_question_remains_searchable_as_a_gap(user, tmp_path):
    from library_support import call, grant, sync, user_message, write_export

    file = write_export(tmp_path / "test.json", [user_message("哪种桃砂耐热？")])
    source = grant(user, "orca_export", file)
    assert sync(user, source)["missing"] == 1
    assert call(user, "library", q="桃砂证据")["total"] == 0
    assert call(user, "library", q="桃砂", missing=True)["total"] == 1
    assert find(user, "桃砂原句")["status"] == "empty"
