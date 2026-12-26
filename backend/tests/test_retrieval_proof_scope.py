"""A true quotation is not necessarily an answer about this edition or measurement."""

import pytest
from library_support import call, consent, upload

from app.services.retrieval_intent import analyze
from app.services.retrieval_rank import rank

ROUTE = "library/retrieve"


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "question,explicit,base,variant",
    [
        (
            "竹泉的功耗是多少？",
            "竹泉二代的功耗是多少？",
            "竹泉实测功耗为 14 W。",
            "竹泉二代实测功耗为 46 W。",
        ),
        (
            "海雾支持批量下载吗？",
            "海雾国际版支持批量下载吗？",
            "海雾不支持批量下载。",
            "海雾国际版支持批量下载。",
        ),
        (
            "青梅首字延迟是多少？",
            "青梅首字延迟记录表填写了吗？",
            "青梅首字延迟为 200 毫秒。",
            "青梅首字延迟记录表尚未填写。",
        ),
    ],
)
def test_scope_before_pagination_and_after_withdrawal(user, reverse, question, explicit, base, variant):
    docs = (variant, base) if reverse else (base, variant)
    rows = {text: upload(user, f"资料{i}.md", text)["entry"] for i, text in enumerate(docs)}
    for q, outcome in ((question, base), (explicit, variant)):
        page = call(user, ROUTE, "POST", q=q, limit=1)
        assert page["status"] == "ok"
        (hit,) = page["items"]
        assert hit["kind"] == "result" and hit["match"] != "related"
        assert hit["id"] == rows[outcome]["id"]
        assert hit["quote"] == outcome == outcome[hit["start"] : hit["end"]]
        assert hit["evidence"]["sources"]
    row = rows[base]
    call(user, "library/" + row["id"], "DELETE", **consent(row))
    page = call(user, ROUTE, "POST", q=question)
    assert page["status"] == "no_evidence"
    assert all(hit["kind"] != "result" and hit["match"] == "related" for hit in page["items"])


@pytest.mark.parametrize(
    "body",
    [
        "松湖支持批量下载，但松湖的批量下载仅限海外版。",
        "松湖支持批量下载。仅限海外版。",
        "# 松湖\n## 海外版\n支持批量下载。",
        "海外版松湖支持批量下载。",
    ],
)
def test_qualifier_is_not_lost(body):
    hit = rank(analyze("松湖支持批量下载吗？"), title="资料", body=body)
    assert hit.kind != "result"


@pytest.mark.parametrize(
    "body",
    [
        "松湖海外版支持批量下载，松湖不支持批量下载。",
        "松湖不支持批量下载，松湖海外版支持批量下载。",
        "松湖海外版支持批量下载。松湖不支持批量下载。",
    ],
)
def test_two_complete_clauses_preserve_the_original_negative(body):
    hit = rank(analyze("松湖支持批量下载吗？"), title="资料", body=body)
    assert hit.kind == "result" and not hit.related
    assert body[hit.start : hit.end].rstrip("。") == "松湖不支持批量下载"


@pytest.mark.parametrize(
    "body,valid",
    [
        ("青梅登记表填写完后才能提交。", False),
        ("青梅登记表未填写时不可提交。", False),
        ("青梅登记表已填写方可提交。", False),
        ("如果青梅登记表未填写，请联系工作人员。", False),
        ("青梅登记表可查看，其他登记表已填写。", False),
        ("青梅登记表已经填写完毕。", True),
        ("青梅登记表还未填写。", True),
    ],
)
def test_only_the_requested_forms_actual_state_counts(body, valid):
    hit = rank(analyze("青梅登记表填了吗？"), title="资料", body=body)
    assert (hit.kind == "result" and not hit.related) == valid


@pytest.mark.parametrize(
    "body,valid",
    [
        ("青梅首字延迟记录表尚未填写，功耗为 6 W。", False),
        ("青梅首字延迟记录表第 17 行尚未填写。", False),
        ("青梅首字延迟记录表未填写，后续实测为 70 W。", False),
        ("青梅首字延迟记录表未填写，后续实测为 70 毫秒。", True),
        ("青梅首字延迟为 0 毫秒，备注栏尚未填写。", True),
    ],
)
def test_a_distinct_number_is_not_a_reading(body, valid):
    hit = rank(analyze("青梅首字延迟是多少？"), title="资料", body=body)
    assert (hit.kind == "result" and not hit.related) == valid
