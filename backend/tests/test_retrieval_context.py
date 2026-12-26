"""Boundaries of natural Chinese questions. The fixture names are deliberately fictitious."""

import pytest

from app.services.retrieval_intent import analyze
from app.services.retrieval_match import matcher


@pytest.mark.parametrize("which", ["第一版", "第十二版", "第几版", "第2版", "第 12 版", "第 N 版"])
def test_explicit_edition_navigation_preserves_other_constraints(which):
    q = f"回看青豆{which}的采购价 QX-5"
    plan = analyze(q)
    assert plan.intent == "history"
    assert plan.must == ("QX-5",)
    assert matcher(plan)(title="青豆 QX-5", body="采购价 265 元")
    assert not matcher(plan)(title="青豆 QX-6", body="采购价 265 元")


def test_named_edition_as_filename_or_literal_stays_a_lookup():
    for q in ("《第五版》", "「第三版」"):
        plan = analyze(q)
        assert plan.intent == "lookup" and plan.must == (q[1:-1],)
    assert analyze("第三级防水标准").intent != "history"


@pytest.mark.parametrize(
    "q,yes,no",
    [
        ("花桥重新联网后从哪一片接收？", "花桥实测，重新联网后从第九片接收。", "花桥不再接收。"),
        (
            "石芽恢复网络后从第几条收取？",
            "石芽记录，恢复网络后从第三条收取。",
            "石芽的首条记录已收取。",
        ),
        (
            "南竹同一版本导入三次后保留几份？",
            "南竹实测，同一版本导入三次后只保留一份。",
            "南竹同一版本导入十三次后保留一份。",
        ),
        ("青叶这次导出三份后还剩多少份？", "青叶导出三份后剩余七份。", "青叶导出十三份后剩余四份。"),
    ],
)
def test_sequence_and_count_do_not_merge_with_names(q, yes, no):
    p = analyze(q)
    assert p.intent == "fact"
    assert matcher(p)(title="", body=yes)
    assert not matcher(p)(title="", body=no)


def put(user, name, text):
    from library_support import upload

    return upload(user, name + ".md", text)["entry"]


def search(user, question, **kwargs):
    from library_support import call

    return call(user, "library/retrieve", "POST", q=question, **kwargs)


@pytest.mark.parametrize(
    "query,topic,action,broad,precise",
    [
        ("西岚怎样还原先前的设置？", "西岚", "回滚", "切回上一版后校验通过。", "设置回滚后校验通过。"),
        ("东原如何恢复之前的索引？", "东原", "回滚", "经验证，切回上一版。", "实测索引回滚后能读取。"),
        (
            "白露改版后笔记指向哪里？",
            "白露",
            "引用",
            "修改目录后指向新位置。",
            "笔记修改目录后指向第二章原句。",
        ),
        (
            "宽叶推迟后的截止日是哪天？",
            "宽叶",
            "改期",
            "核定日期已改为八月二十日。",
            "截止日已推迟到八月二十日。",
        ),
    ],
)
def test_related_action_cannot_prove_object_or_direction(user, query, topic, action, broad, precise):
    from library_support import call

    generic = put(user, "操作记录", f"# {topic}实测报告\n## {action}\n{broad}")
    page = search(user, query)
    assert page["status"] == "no_evidence" and page["total"] == 1
    item = page["items"][0]
    assert item["id"] == generic["id"] and item["kind"] == "discussion" and item["match"] == "related"
    original = call(user, f"library/{item['id']}/versions/{item['edition_id']}")["body"]
    assert item["quote"] == original[item["start"] : item["end"]] and broad in item["quote"]
    old = search(
        user, query, entry_id=generic["id"], version=generic["version"], edition_id=item["edition_id"]
    )
    assert item["evidence"]["edition_id"] is None
    assert old["status"] == "no_evidence"
    assert old["items"] == [
        {**item, "evidence": {**item["evidence"], "edition_id": item["edition_id"]}}
    ]
    assert call(user, "library", q=query)["items"][0]["id"] == item["id"]
    target = put(user, "核定记录", f"# {topic}实测报告\n## {action}\n{precise}")
    page = search(user, query)
    assert page["status"] == "ok"
    row = page["items"][0]
    assert row["id"] == target["id"] and row["match"] != "related"
    assert precise in row["quote"] and row["kind"] == "result"


def test_related_action_does_not_ignore_other_objects_or_constraints(user):
    from library_support import call, consent

    wrong = put(user, "异项", "# 西岚\n## 回滚\n设置回滚后实测正常。")
    another = put(user, "兄弟稿件", "# 北岸\n## 回滚\n经验证，切回上一版。")
    generic = put(user, "操作记录", "# 西岚\n## 回滚\n经验证，切回上一版。")
    query = "西岚怎样恢复以前的索引？"
    result = search(user, query)
    assert [item["id"] for item in result["items"]] == [generic["id"]]
    for opt in (
        {"favorite": True},
        {"source": "reports"},
        {"tag": "参考"},
        {"entry_id": wrong["id"], "version": wrong["version"]},
        {"entry_id": another["id"], "version": another["version"]},
    ):
        assert not search(user, query, **opt)["items"]
    for q in (
        "西岚怎样恢复以前的「索引」？",
        "西岚 v5.0 怎样恢复以前的索引？",
        "西岚怎样恢复以前的信箱？",
        "西岚怎样恢复以前的索引 12 MB？",
        "西岚 旧版 索引",
        "西岚 回滚 索引",
    ):
        assert not search(user, q)["items"]
    call(user, "library/" + generic["id"], "DELETE", **consent(generic))
    assert not search(user, query)["items"]


@pytest.mark.parametrize(
    "question,base,plus",
    [
        ("保留期限是多少天？", "保留期限为 7 天。", "保留期限为 30 天。"),
        ("能保留多久？", "最多保留7天。", "最多保留30天。"),
        ("的导出上限是多少？", "导出上限为5 MB。", "导出上限为50 MB。"),
        ("月费是多少？", "月费为 29 元。", "月费为 49 元。"),
        ("功率是多少？", "功率实测为 5 MW。", "功率实测为 5 mW。"),
        ("联网后可以导出吗？", "联网后可以导出。", "联网后不可以导出。"),
        ("需要联网吗？", "必须联网。", "无需联网。"),
        ("允许离线导出吗？", "允许离线导出。", "不允许离线导出。"),
    ],
)
def test_ask_only_when_the_selected_variant_changes_the_outcome(user, question, base, plus):
    from library_support import call, consent, upload

    rows = [
        upload(user, "松树" + name + ".txt", "松树" + name + answer)["entry"]
        for name, answer in (("基础版", base), ("专业版", plus))
    ]
    query = "松树" + question
    page = search(user, query, limit=1)
    assert page["status"] == "clarify" and not page["items"] and page["total"] == 0
    assert {c["entry_id"] for c in page["choices"]} == {r["id"] for r in rows}
    for row in rows:
        one = search(user, query, entry_id=row["id"], version=row["version"])
        assert one["status"] == "ok" and not one["choices"]
        assert [r["quote"] for r in one["items"]] == [row["body"]]
    call(user, "library/" + rows[0]["id"], "DELETE", **consent(rows[0]))
    assert search(user, query)["status"] == "ok"


def test_same_measurement_does_not_provoke_a_choice_and_explicit_comparison_is_preserved(user):
    from library_support import upload

    for name, value in (("基础版", "5 MB"), ("专业版", "5.0MB")):
        upload(user, "石岸" + name + ".txt", f"石岸{name}导出上限为 {value}。")
    assert search(user, "石岸的导出上限是多少？")["status"] == "ok"
    upload(user, "石岸专业版.txt", "石岸专业版导出上限为 50 MB。")
    for question in ("石岸专业版导出上限是多少？", "石岸导出上限分别是多少？"):
        p = search(user, question)
        assert p["status"] == "ok" and not p["choices"]
        assert p["total"] == (2 if "分别" in question else 1)


@pytest.mark.parametrize("v1,v2", [("1.0", "1"), ("0", "0.0"), ("1,000", "1000")])
def test_different_spelling_of_equivalent_number_is_not_a_disagreement(v1, v2):
    from app.services.retrieval_choice import _outcome

    assert _outcome("容量多少？", f"上限为 {v1} MB") == _outcome("容量多少？", f"上限为 {v2}MB")


def test_question_with_more_than_one_value_cannot_choose_a_single_measurement():
    from app.services.retrieval_choice import _outcome

    assert _outcome("容量上限是多少？", "上传 10 MB，下载 20 MB。") is None
    assert _outcome("功率是多少？", "功率 5 MW。") != _outcome("功率是多少？", "功率 5 mW。")
