"""End-to-end checks for independent requests with an explicit common scope."""

import pytest
from library_support import call, upload

PAIRS = (
    (
        "云叶班车在哪上车，终点在哪？",
        "云叶班车在小河上车。",
        "云叶班车终点是杉林。",
        "云叶班车起点是西关。",
    ),
    (
        "松林夜跑里程多少，爬升多少？",
        "松林夜跑里程为15公里。",
        "松林夜跑爬升为91米。",
        "松林晨跑爬升为64米。",
    ),
    (
        "岭岫收费站的温度和湿度分别是多少？",
        "岭岫收费站温度是26度。",
        "岭岫收费站湿度为42%。",
        "岭岫收费站能见度为50米。",
    ),
    (
        "青棠展会的报名人数和到场人数分别是多少？",
        "青棠展会报名人数是43人。",
        "青棠展会到场人数为39人。",
        "青棠展会获奖人数为9人。",
    ),
    (
        "灰蓝设备的上传速度和下载速度各是多少？",
        "灰蓝设备上传速度为8 MB/s。",
        "灰蓝设备下载速度为70 MB/s。",
        "灰蓝设备数据回传速度为32 MB/s。",
    ),
)


def ask(user, q, **options):
    return call(user, "library/retrieve", "POST", q=q, **options)


@pytest.mark.parametrize("q,left,right,wrong", PAIRS)
def test_separate_primary_evidence(user, q, left, right, wrong):
    upload(user, "甲.md", right)
    upload(user, "乙.md", left)
    upload(user, "丙.md", wrong)
    response = ask(user, q, limit=2)
    assert response["status"] == "ok", response
    first = response["items"]
    assert {hit["quote"] for hit in first} == {left, right}
    assert all(hit["kind"] == "result" and hit["match"] != "related" for hit in first)
    for i, hit in enumerate(first):
        original = call(user, f"library/{hit['id']}/versions/{hit['edition_id']}")
        assert original["body"][hit["start"] : hit["end"]] == hit["quote"]
        page = ask(user, q, offset=i, limit=1)
        assert page["items"] == [hit] and page["total"] == response["total"]
    old = call(user, "library", q=q, limit=2)
    assert [item["id"] for item in old["items"]] == [item["id"] for item in first]


@pytest.mark.parametrize("q,left,right,wrong", PAIRS)
def test_only_one_fact_is_insufficient(user, q, left, right, wrong):
    one = upload(user, "值班.md", left)["entry"]
    upload(user, "另一条.md", wrong)
    partial = ask(user, q)
    assert partial["status"] == "no_evidence", partial
    assert partial["items"][0]["quote"] == left
    upload(user, "值班.md", right)
    old = call(user, f"library/{one['id']}")
    current = ask(user, q)
    assert current["status"] == "no_evidence"
    assert current["items"][0]["quote"] == right
    assert old["body"] == right

    edition = old["versions"][-1]["id"]
    history = ask(user, q, entry_id=one["id"], version=old["version"], edition_id=edition)
    assert history["status"] == "no_evidence"
    assert history["items"][0]["quote"] == left


@pytest.mark.parametrize("q,left,right,wrong", PAIRS)
def test_same_edition_returns_one_real_slice(user, q, left, right, wrong):
    original = left + "\n\n" + right
    upload(user, "汇编.txt", original)
    result = ask(user, q)
    assert result["status"] == "ok"
    assert len(result["items"]) == 1
    item = result["items"][0]
    stored = call(user, f"library/{item['id']}/versions/{item['edition_id']}")["body"]
    assert stored == left + "\n" + right
    assert item["quote"] == stored[item["start"] : item["end"]] == stored


def test_distant_sections_cannot_be_joined(user):
    q, left, right, _ = PAIRS[0]
    text = left + "\n" + "通行提示请阅读现行手册。\n" * 50 + right
    upload(user, "说明.txt", text)
    page = ask(user, q)
    assert page["status"] == "no_evidence" and len(page["items"]) == 1
    item = page["items"][0]
    assert item["quote"] in text and len(item["quote"]) <= 320


def test_two_answers_before_a_repeated_fact_and_scope_preserved(user):
    q, left, right, _ = PAIRS[3]
    sole = upload(user, "清点.md", right)["entry"]
    for i in range(6):
        upload(user, f"分会场{i}.md", left + f"附件编号为{i}。")
    found = ask(user, q, limit=2)
    assert found["status"] == "ok" and found["total"] == 7
    one, two = [it["quote"] for it in found["items"]]
    assert (left in one and right in two) or (right in one and left in two)
    subset = ask(user, q, entry_id=sole["id"], version=sole["version"])
    assert subset["status"] == "no_evidence" and subset["total"] == 1
    assert subset["items"][0]["quote"] == right
    assert ask(user, q, source="reports")["status"] == "empty"
