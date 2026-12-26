"""A question about a capability can depend on the edition, not on report order."""

from types import SimpleNamespace

import pytest
from library_support import call, consent, grant, sync, upload

from app.services import retrieval_choice as choice
from app.services.retrieval_types import Passage, Plan

QUESTION = "这个版本是否允许转移余额？"


def find(user, query=QUESTION, **params):
    return call(user, "library/retrieve", "POST", q=query, **params)


def add(user, edition, verb):
    title = "银铃钱包" + edition
    return upload(user, title + ".txt", title + verb + "转移余额。")["entry"]


@pytest.mark.parametrize(
    "yes,no",
    [("允许", "无法"), ("可", "不允许"), ("支持", "不支持"), ("可", "不可"), ("允许", "未开放")],
)
def test_choice_precedes_paging_and_keeps_the_selected_original(user, yes, no):
    rows = [add(user, "零售版", yes), add(user, "团购版", no)]
    page = find(user, limit=1)
    direct = find(user, "这个版本能转移余额吗？")
    assert direct["status"] == "clarify" and direct["choices"] == page["choices"]
    assert page["status"] == "clarify" and page["clarify"] and not page["items"]
    assert {c["entry_id"] for c in page["choices"]} == {row["id"] for row in rows}
    for row in rows:
        selected = next(c for c in page["choices"] if c["entry_id"] == row["id"])
        assert selected["version"] == row["version"]
        one = find(user, entry_id=selected["entry_id"], version=selected["version"])
        assert not one["choices"]
        (hit,) = one["items"]
        assert hit["id"] == row["id"] and hit["quote"] == row["body"]
    for row in rows:
        one = find(user, row["title"] + "是否允许转移余额？")
        assert not one["choices"] and [item["id"] for item in one["items"]] == [row["id"]]
    both = find(user, "各版本是否允许转移余额？")
    assert not both["choices"] and {h["id"] for h in both["items"]} == {r["id"] for r in rows}


def test_choice_respects_source_owner_and_revoked_versions(user, tmp_path):
    from app.api.routes import logged_in

    mine = add(user, "零售版", "允许")
    folder = tmp_path / "inbox"
    folder.mkdir()
    source = grant(user, "reports", folder)
    (folder / "银铃钱包团购版.txt").write_text("银铃钱包团购版无法转移余额。", encoding="utf-8")
    assert sync(user, source)["added"] == 1
    assert find(user)["status"] == "clarify"
    for kind in ("manual", "reports"):
        one = find(user, source=kind)
        assert one["status"] == "ok" and not one["choices"]
        (hit,) = one["items"]
        assert (hit["id"] == mine["id"]) == (kind == "manual")
    call(user, "library/" + mine["id"], "DELETE", **consent(mine))
    app = user.client.app
    app.dependency_overrides[logged_in] = lambda: "other-reader"
    try:
        other = add(user, "零售版", "允许")
        assert [h["id"] for h in find(user)["items"]] == [other["id"]]
    finally:
        app.dependency_overrides.pop(logged_in)
    left = find(user)
    assert not left["choices"] and len(left["items"]) == 1
    assert left["items"][0]["id"] not in {mine["id"], other["id"]}


def candidate(
    title,
    text,
    *,
    query="这个版本能转移余额吗？",
    action="转移余额",
    kind="result",
    related=False,
    key="a",
):
    plan = Plan(query, intent="fact", groups=((action,),))
    passage = Passage(0, len(text), 65, kind, related=related)
    return SimpleNamespace(id=key, variant=choice.variant(plan, title, text, passage))


@pytest.mark.parametrize(
    "left,right,positive,negative,action",
    [
        ("零售版", "团购版", "允许", "无法", "转移余额"),
        ("团购版", "零售版", "可", "不允许", "转移余额"),
        ("零售渠道", "团购渠道", "可", "不能", "开具发票"),
        ("基础版", "专业版", "能", "禁止", "合并订单"),
        ("甲型", "乙型", "支持", "不支持", "传输照片"),
    ],
)
def test_same_family_and_same_operation(left, right, positive, negative, action):
    def item(label, verb):
        title = "苔石卡" + label
        return candidate(
            title,
            title + verb + action + "。",
            query="这个版本能" + action + "吗？",
            action=action,
            key=title,
        )

    a, b = item(left, positive), item(right, negative)
    for pair in ([a, b], [b, a]):
        assert set(choice.alternatives(pair)) == {a.id, b.id}
    assert not choice.alternatives([a, item(right, positive)])


@pytest.mark.parametrize(
    "first,second",
    [
        ("长岛零售版", "海崖团购版"),
        ("长岛线上报告", "长岛线下报告"),
        ("长岛实验室甲", "长岛实验室乙"),
        ("长岛第一版", "长岛第二版"),
        ("长岛上一版", "长岛专业版"),
        ("长岛甲型", "长岛专业版"),
        ("长岛团购版", "长岛团购版"),
        ("长岛重排版", "长岛修订版"),
        ("长岛零售版及团购版", "长岛团购版及零售版"),
        ("零售版", "团购版"),
        ("零售版说明", "团购版说明"),
    ],
)
def test_report_identity_or_history_is_not_a_product_family(first, second):
    a = candidate(first, "允许转移余额。")
    b = candidate(second, "不允许转移余额。", key="b")
    assert not choice.alternatives([a, b])


@pytest.mark.parametrize(
    "other",
    ["不允许提交申请。", "允许转移余额，不允许补办账户。", "允许转移余额，也不允许转移余额。"],
)
def test_opposite_must_concern_the_requested_action(other):
    a = candidate("春港基础版", "允许转移余额。")
    b = candidate("春港专业版", other, key="b")
    assert not choice.alternatives([a, b])


def test_a_choice_cannot_resolve_conflicting_sources_for_one_edition():
    a = candidate("春港基础版", "允许转移余额。")
    b = candidate("春港专业版", "不允许转移余额。", key="b")
    assert choice.alternatives([a, b])
    c = candidate("春港专业版", "允许转移余额。", key="c")
    assert not choice.alternatives([a, b, c])


@pytest.mark.parametrize(
    "query", ["零售版能转移余额吗？", "各渠道能转移余额吗？", "哪一版能转移余额？"]
)
def test_explicit_edition_or_comparison_stays_direct(query):
    a = candidate("春港零售版", "允许转移余额。", query=query)
    b = candidate("春港团购版", "不允许转移余额。", query=query, key="b")
    assert not choice.alternatives([a, b])


@pytest.mark.parametrize(
    "text,kind,related",
    [
        ("专业版允许转移余额。", "result", False),
        ("可能允许转移余额。", "discussion", False),
        ("可转移余额吗？", "discussion", False),
        ("拟允许转移余额。", "result", False),
        ("未必允许转移余额。", "result", False),
        ("并非允许转移余额。", "result", False),
        ("预计可转移余额。", "plan", False),
        ("允许转移余额。", "result", True),
    ],
)
def test_unproven_or_conflicting_passage_cannot_create_ambiguity(text, kind, related):
    a = candidate("春港基础版", text, kind=kind, related=related)
    b = candidate("春港专业版", "不允许转移余额。", key="b")
    assert not choice.alternatives([a, b])


@pytest.mark.parametrize("subject", ["", "零售版", "银铃钱包零售版", "该版本", "用户"])
def test_a_literal_short_statement_under_its_heading_can_disambiguate(user, subject):
    a = upload(user, "南.md", "# 银铃钱包零售版\n" + subject + "可转移余额。")["entry"]
    b = upload(user, "北.md", "# 银铃钱包团购版\n不允许转移余额。")["entry"]
    r = find(user, "这个版本能转移余额吗？")
    assert r["status"] == "clarify" and {c["entry_id"] for c in r["choices"]} == {a["id"], b["id"]}


def test_actual_reports_in_disagreement_stay_available_without_a_choice(user):
    for name, claim in (("码头", "无法"), ("站台", "允许")):
        upload(user, name + ".md", "# 银铃钱包零售版\n" + claim + "转移余额。")
    add(user, "团购版", "允许")
    page = find(user)
    assert not page["choices"] and len(page["items"]) == 3


@pytest.mark.parametrize("uncertain", ["拟禁止", "将禁止", "或许禁止", "不一定禁止"])
def test_tentative_restriction_is_not_an_opposite_rule(user, uncertain):
    add(user, "零售版", "可")
    add(user, "团购版", uncertain)
    page = find(user, "这个版本能转移余额吗？")
    assert not page["choices"] and len(page["items"]) == 2


@pytest.mark.parametrize(
    "frame,first,second,subject",
    [
        ("栀子支付｜{}说明", "网店版", "实体店版", "{}"),
        ("栀子支付｜{}说明", "网店版", "实体店版", ""),
        ("栀子支付{}", "网店版", "实体店版", "栀子支付{}"),
        ("渡口通行证{}", "渡轮版", "栈道版", "{}"),
        ("远藤券（{}）", "林场版", "果园版", "本版用户"),
        ("栀子支付｜{}说明", "船员版", "旅客版", "栀子支付的{}"),
        ("栀子支付｜{}说明", "船员版", "旅客版", "在{}中，用户"),
        ("岸边石 · {}使用指南", "学徒版", "教练版", "用户"),
        ("青砂包 | {}规则", "柜台渠道", "运营商渠道", "该渠道"),
        ("空谷卡｜{}说明", "远程门店版", "行会版", "{}的用户"),
        ("空谷卡｜{}说明", "团购版", "行会版", "{}"),
        ("{}｜飞轮钱包", "展会版", "旅居版", "{}"),
    ],
)
def test_unlisted_variants_bound_to_one_product(user, frame, first, second, subject):
    rows = []
    for index, (edition, verb) in enumerate(((first, "可以"), (second, "不能"))):
        text = "# " + frame.format(edition) + "\n" + subject.format(edition) + verb + "转移余额。"
        rows.append(upload(user, f"政策{index}.md", text)["entry"])
    page = find(user, "这个版本能转移余额吗？", limit=1)
    assert page["status"] == "clarify" and not page["items"]
    assert {(c["entry_id"], c["version"]) for c in page["choices"]} == {
        (r["id"], r["version"]) for r in rows
    }
    for row in rows:
        selected = find(user, entry_id=row["id"], version=row["version"])
        assert not selected["choices"]
        (hit,) = selected["items"]
        assert hit["id"] == row["id"] and hit["quote"] in row["body"] and "转移余额" in hit["quote"]
    both = find(user, "各版本是否允许转移余额？")
    assert not both["choices"] and {r["id"] for r in rows} == {h["id"] for h in both["items"]}


def test_new_label_still_respects_explicit_scope_and_filter(user):
    rows = []
    for label, verb in (("旅居版", "可"), ("展会版", "不允许")):
        rows.append(
            upload(user, label + ".md", f"# 锦河券｜{label}说明\n{label}{verb}领取优惠券。")["entry"]
        )
    q = "这个版本能领取优惠券吗？"
    assert find(user, q)["status"] == "clarify"
    for row, label in zip(rows, ("旅居版", "展会版"), strict=True):
        selected = find(user, label + "能领取优惠券吗？")
        assert not selected["choices"] and [i["id"] for i in selected["items"]] == [row["id"]]
    call(user, "library/" + rows[0]["id"], "PATCH", **consent(rows[0]), favorite=True)
    selected = find(user, q, favorite=True)
    assert not selected["choices"] and [i["id"] for i in selected["items"]] == [rows[0]["id"]]


@pytest.mark.parametrize(
    "first,second",
    [
        ("星愿｜湖岸版说明", "星愿通｜峰顶版说明"),
        ("雨橙支付｜湖岸版说明", "雨橙钱包｜峰顶版说明"),
        ("清河东站湖岸版", "清河西站峰顶版"),
        ("云支付助手湖岸版", "云支付工坊峰顶版"),
        ("月光钱包组件通行版", "月光钱包管家携带版"),
        ("湖岸版说明", "峰顶版说明"),
        ("通用说明｜湖岸版", "通用说明｜峰顶版"),
        ("产品｜湖岸版说明", "产品｜峰顶版说明"),
        ("｜湖岸版说明", "｜峰顶版说明"),
        ("木屐卡｜上一版", "木屐卡｜最新版"),
        ("木屐卡｜早期版", "木屐卡｜最新版"),
        ("产品说明｜湖岸版", "产品说明｜峰顶版"),
        ("木屐｜湖岸版说明", "木屐｜湖岸版说明"),
        ("木屐｜湖岸版说明", "木屐｜峰顶版结算规则"),
        ("木屐｜湖岸版与峰顶版", "木屐｜峰顶版与湖岸版"),
        ("木屐｜湖岸版报告", "木屐｜峰顶版报告"),
        ("木屐｜北岸实验室版", "木屐｜南湖实验室版"),
        ("木屐｜甲组报告", "木屐｜乙组报告"),
        ("木屐｜修订版说明", "木屐｜校正版说明"),
        ("木屐｜第一版说明", "木屐｜第二版说明"),
        ("木屐｜湖岸版说明", "木屐｜峰顶渠道说明"),
    ],
)
def test_an_incomplete_name_or_independent_report_is_not_a_product(first, second):
    a = candidate(first, "允许转移余额。")
    b = candidate(second, "无法转移余额。", key="b")
    assert not choice.alternatives([a, b])


@pytest.mark.parametrize(
    "other",
    [
        "湖岸版无法转移余额。",
        "云栖卡无法转移余额。",
        "云栖卡支持购票，无法转移余额。",
        "湖岸版，无法转移余额。",
        "另一张卡的峰顶版不能转移余额。",
        "湖岸版允许换卡，不能转移余额。",
        "云栖卡峰顶版不允许转移余额。",
        "峰顶版支持换卡，湖岸版无法转移余额。",
        "峰顶版支持换卡，云栖卡无法转移余额。",
        "峰顶版支持换卡，无法转移积分。",
        "峰顶版预计无法转移余额。",
        "峰顶版无法转移余额吗？",
    ],
)
def test_only_the_selected_passage_can_speak_for_a_channel(other):
    a = candidate("木屐卡｜湖岸版说明", "湖岸版允许转移余额。")
    b = candidate("木屐卡｜峰顶版说明", other, key="b")
    assert not choice.alternatives([a, b])


def test_unknown_channel_and_local_action_are_both_required():
    title = "小风铃｜夜场版说明"
    body = "另一卡允许转移积分。夜场版可转移余额，禁止转移积分。"
    plan = Plan("它能转移余额吗？", intent="fact", groups=(("转移余额",),))
    start = body.index("夜场版")
    a = SimpleNamespace(
        id="a", variant=choice.variant(plan, title, body, Passage(start, len(body), 70, "result"))
    )
    b = candidate("小风铃｜午场版说明", "午场版无法转移余额。", key="b")
    assert set(choice.alternatives([a, b])) == {"a", "b"}
    c = candidate("小风铃｜午场版说明", "午场版允许转移余额。", key="c")
    assert not choice.alternatives([a, b, c])
    assert choice.variant(plan, title, body, Passage(0, start, 70, "result")) is None


@pytest.mark.parametrize("foreign", ["展会版", "另一张卡", "展会版用户"])
def test_old_style_label_with_new_sibling_also_needs_local_binding(foreign):
    a = candidate("冬草卡｜零售版说明", foreign + "允许转移余额。")
    b = candidate("冬草卡｜展会版说明", "展会版不允许转移余额。", key="b")
    assert not choice.alternatives([a, b])


def test_two_partial_action_words_do_not_bind_a_capability():
    a = candidate("瑞光｜展会版说明", "展会版可转移礼物，支持余额。")
    b = candidate("瑞光｜夜场版说明", "夜场版不可转移礼物，不支持余额。", key="b")
    assert not choice.alternatives([a, b])


def test_same_generic_prefix_is_not_a_shared_product():
    a = candidate("紫罗兰｜节日版说明", "节日版可转移余额。")
    b = candidate("紫罗兰钱包｜常客版说明", "常客版不能转移余额。", key="b")
    assert not choice.alternatives([a, b])


def test_other_product_and_independent_disagreement_do_not_supply_an_option(user):
    for name, label, verb in (
        ("绵湖", "星点版", "支持"),
        ("绵湖", "星点版", "不支持"),
        ("绵湖通", "波纹版", "支持"),
    ):
        upload(user, name + verb + ".md", f"# {name}｜{label}说明\n{label}{verb}转移余额。")
    r = find(user)
    assert not r["choices"] and len(r["items"]) == 3


@pytest.mark.parametrize(
    "q",
    [
        "各版本能转移余额吗？",
        "各版本是否允许转移余额？",
        "各个版本能不能转移余额？",
        "所有版本能转移余额吗？",
        "全部版本可以转移余额不？",
        "每个版本转移余额行吗？",
        "每一个版本能不能转移余额？",
        "全部版本都可以转移余额不？",
        "是否所有版本都能转移余额？",
        "每个版本是否允许转移余额？",
        "各渠道能转移余额吗？",
        "所有渠道能转移余额吗？",
        "所有版本都能转移余额吗？",
        "槐岛支付各版本转移余额行吗？",
    ],
)
def test_all_variants_are_a_request_for_both_originals(user, q):
    rows = []
    for edition, verb in (("网店版", "允许"), ("实体店版", "无法")):
        body = f"# 槐岛支付｜{edition}说明\n{edition}{verb}转移余额。"
        rows.append(upload(user, edition + ".md", body)["entry"])
    expected = {r["id"]: r for r in rows}
    assert {r["id"] for r in call(user, "library", q=q)["items"]} == set(expected)
    page = find(user, q)
    assert page["status"] == "ok" and not page["choices"] and not page["clarify"]
    assert {h["id"] for h in page["items"]} == set(expected)
    for hit in page["items"]:
        row = expected[hit["id"]]
        evidence = hit["evidence"]
        assert (evidence["id"], evidence["version"]) == (row["id"], row["version"])
        (src,) = evidence["sources"]
        assert src["relation"] == "supports" and src["locator"] == row["sources"][0]["locator"]
        assert hit["version"] == row["version"]
        assert hit["edition_id"] == hit["evidence"]["body"]["edition_id"]
        original = call(user, "library/" + row["id"] + "/versions/" + hit["edition_id"])
        assert original["body"] == row["body"]
        assert original["body"][hit["start"] : hit["end"]] == hit["quote"]
        assert "转移余额" in hit["quote"]
    one = find(user, q, entry_id=rows[0]["id"], version=rows[0]["version"])
    assert [h["id"] for h in one["items"]] == [rows[0]["id"]]


@pytest.mark.parametrize(
    "q",
    [
        "这个版本能不能转移余额？",
        "这个版本可以转移余额不？",
        "这个版本转移余额行吗？",
        "槐岛支付能转移余额吗？",
        "槐岛支付的某个版本能转移余额吗？",
        "其中一个版本能转移余额吗？",
        "我想查一个版本能转移余额吗？",
    ],
)
def test_one_unspecified_variant_still_requires_a_choice(user, q):
    rows = []
    for label, verb in (("网店版", "允许"), ("实体店版", "无法")):
        rows.append(
            upload(user, label + ".md", f"# 槐岛支付｜{label}说明\n{label}{verb}转移余额。")["entry"]
        )
    page = find(user, q)
    assert page["status"] == "clarify" and not page["items"]
    assert {c["entry_id"] for c in page["choices"]} == {r["id"] for r in rows}


@pytest.mark.parametrize("name", ["所有版本", "各版本", "每个版本"])
def test_all_versions_in_a_title_does_not_explicitly_request_a_comparison(user, name):
    # Known offers make the scope check independent of title segmentation.
    for label, verb in (("专业版", "允许"), ("基础版", "无法")):
        upload(user, label + ".md", f"# {name}｜{label}说明\n{label}{verb}转移余额。")
    r = find(user, f"《{name}》能转移余额吗？")
    assert r["status"] == "clarify" and len(r["choices"]) == 2


def test_all_versions_preserves_the_selected_source_and_its_evidence(user, tmp_path):
    manual = add(user, "零售版", "允许")
    folder = tmp_path / "local"
    folder.mkdir()
    inbox = grant(user, "reports", folder)
    source_text = "银铃钱包团购版无法转移余额。"
    (folder / "银铃钱包团购版.txt").write_text(source_text, encoding="utf-8")
    assert sync(user, inbox)["added"] == 1
    query = "全部版本能转移余额吗？"
    full = find(user, query)
    assert full["status"] == "ok" and len(full["items"]) == 2
    for kind, quote in (("manual", manual["body"]), ("reports", source_text)):
        (card,) = call(user, "library", q=query, source=kind)["items"]
        page = find(user, query, source=kind)
        assert page["status"] == "ok" and not page["choices"]
        (item,) = page["items"]
        assert (item["id"], item["version"]) == (card["id"], card["version"])
        assert item["quote"] == quote
        (src,) = item["evidence"]["sources"]
        assert (src["source"], src["relation"]) == (kind, "supports")


@pytest.mark.parametrize("suffix", ["工具", "版"])
@pytest.mark.parametrize("pointer", ["这版", "那版", "这个版本"])
def test_pointer_can_choose_a_document_without_inventing_a_common_product(user, suffix, pointer):
    rows = []
    for name, verdict in (("岚谷线描", "支持"), ("岚谷喷绘", "不支持")):
        body = f"# {name}{suffix}\n{name}版{verdict}导出图层。"
        rows.append(upload(user, name + ".md", body)["entry"])
    q = pointer + "能导出图层吗？"
    page = find(user, q, limit=1)
    assert page["status"] == "clarify" and not page["items"]
    assert {(c["entry_id"], c["version"], c["title"]) for c in page["choices"]} == {
        (r["id"], r["version"], r["title"]) for r in rows
    }
    for row in rows:
        result = find(user, q, entry_id=row["id"], version=row["version"])
        assert result["status"] == "ok" and not result["choices"]
        (hit,) = result["items"]
        assert hit["id"] == row["id"] and hit["version"] == row["version"]
        assert row["body"][hit["start"] : hit["end"]] == hit["quote"]
        assert row["body"].splitlines()[-1] in hit["quote"]
    for question in ("所有版本能导出图层吗？", "能导出图层吗？"):
        direct = find(user, question)
        assert direct["status"] == "ok" and not direct["choices"]
        assert {h["id"] for h in direct["items"]} == {r["id"] for r in rows}
    one = find(user, "岚谷线描版能导出图层吗？")
    assert not one["choices"] and [h["id"] for h in one["items"]] == [rows[0]["id"]]


@pytest.mark.parametrize(
    "a,b,subject",
    [
        ("版图｜{}说明", "版图｜{}说明", "{}"),
        ("版本管家｜{}说明", "版本管家｜{}说明", "{}"),
        ("流萤｜{}说明", "流萤｜{}指南", "{}"),
        ("澄河｜{}说明", "{}｜澄河", "{}"),
        ("苔｜{}说明", "苔｜{}说明", "苔{}"),
        ("银沙版本说明（{}）", "银沙版本说明（{}）", "银沙{}"),
        ("荧灯操作指南【{}】", "荧灯操作指南【{}】", "荧灯{}"),
        ("初潮｜渠道：{}", "初潮｜渠道：{}", "{}"),
    ],
)
def test_explicit_label_and_actual_operation_disambiguate_across_heading_forms(user, a, b, subject):
    rows = []
    for frame, tag, verb in ((a, "场馆版", "可"), (b, "营地版", "不允许")):
        rows.append(
            upload(
                user,
                tag + ".md",
                "# " + frame.format(tag) + "\n" + subject.format(tag) + verb + "合并订单。",
            )["entry"]
        )
    r = find(user, "这个版本能合并订单吗？")
    assert r["status"] == "clarify" and not r["items"]
    assert {item["entry_id"] for item in r["choices"]} == {row["id"] for row in rows}
    all_versions = find(user, "各版本能合并订单吗？")
    assert not all_versions["choices"] and len(all_versions["items"]) == 2


@pytest.mark.parametrize(
    "frame,left,right",
    [
        ("墨湾对照｜{}", "场馆版支持合并订单。", "营地版不支持合并订单。"),
        (
            "墨湾｜{}",
            "场馆版支持合并订单，营地版不支持合并订单。",
            "营地版不支持合并订单，场馆版支持合并订单。",
        ),
        ("墨湾｜{}", "已实名时，场馆版支持合并订单。", "未实名时，营地版不支持合并订单。"),
        ("墨湾｜{}", "场馆版支持合并订单。", "营地版支持合并订单。"),
        ("墨湾版本说明｜{}", "场馆版仅周日支持合并订单。", "营地版仅周六不支持合并订单。"),
    ],
)
def test_a_comparison_or_condition_is_not_two_unconditional_rules(user, frame, left, right):
    for tag, body in (("场馆版", left), ("营地版", right)):
        upload(user, tag + ".md", "# " + frame.format(tag) + "\n" + body)
    r = find(user, "这版能合并订单吗？")
    assert not r["choices"] and len(r["items"]) == 2


@pytest.mark.parametrize(
    "first,second,positive,negative",
    [
        ("岩松版图｜场馆版", "岩松｜营地版", "场馆版支持", "营地版不支持"),
        ("版本说明｜场馆版", "版本说明｜营地版", "场馆版支持", "营地版不支持"),
        ("岩松｜场馆版与体验版", "岩松｜营地版与体验版", "场馆版支持", "营地版不支持"),
        ("岩松｜体验版｜场馆版", "岩松｜体验版｜营地版", "场馆版支持", "营地版不支持"),
        ("岩松｜场馆版规则", "岩松｜营地版退款规则", "场馆版支持", "营地版不支持"),
        ("岩松｜场馆版", "岩松｜营地版", "松叶场馆版支持", "飞塔营地版不支持"),
        ("岩松渠道报告｜场馆版", "岩松渠道报告｜营地版", "场馆版支持", "营地版不支持"),
        ("松叶场馆工具", "松叶营地工具", "支持", "不支持"),
        ("松叶场馆工具", "松叶营地工具", "松叶场馆版支持", "松叶营地版支持"),
        ("松叶场馆工具", "松叶营地工具", "飞塔场馆版支持", "飞塔营地版不支持"),
        ("松叶场馆工具", "松叶营地工具", "松叶场馆版支持", "松叶营地版预计不支持"),
        ("松叶场馆工具", "松叶营地工具", "松叶场馆版支持", "实名时，松叶营地版不支持"),
        ("松叶场馆报告", "松叶营地报告", "松叶场馆版支持", "松叶营地版不支持"),
        ("松叶场馆工具", "松叶场馆工具", "松叶场馆版支持", "松叶场馆版不支持"),
        ("松叶场馆工具", "松叶营地工具", "松叶场馆版支持", "松叶营地版不支持分期，支持"),
        ("松叶场馆工具", "松叶营地工具", "旧版支持", "新版不支持"),
    ],
)
def test_pointer_requires_a_bound_name_and_unambiguous_opposing_claims(
    first, second, positive, negative
):
    left = candidate(first, positive + "转移余额。")
    right = candidate(second, negative + "转移余额。", key="b")
    assert not choice.alternatives([left, right])


@pytest.mark.parametrize(
    "lhs,rhs",
    [
        ("实名用户允许转移余额。", "未实名用户无法转移余额。"),
        ("会员允许转移余额。", "商户不能转移余额。"),
        ("仅周日，专业版允许转移余额。", "仅周六，基础版无法转移余额。"),
        ("专业版允许转移余额，但仅限实名时。", "基础版无法转移余额，仅限未实名时。"),
        ("专业版可转移余额，基础版不可转移余额。", "基础版不可转移余额，专业版可转移余额。"),
        ("其他钱包允许转移余额。", "无关钱包不允许转移余额。"),
    ],
)
def test_known_edition_cannot_override_a_foreign_subject_or_condition(lhs, rhs):
    left = candidate("月岩卡专业版", lhs)
    right = candidate("月岩卡基础版", rhs, key="b")
    assert not choice.alternatives([left, right])


@pytest.mark.parametrize("labels", [("旧版", "新版"), ("前版", "后版"), ("初版", "修订版")])
def test_pointers_do_not_turn_document_history_into_product_offers(labels):
    items = [
        candidate("斑石" + label, "斑石" + label + verb + "转移余额。", key=label)
        for label, verb in zip(labels, ("允许", "禁止"), strict=True)
    ]
    assert not choice.alternatives(items)


def test_ambiguous_document_choices_respect_source_and_actual_same_verdict(user, tmp_path):
    q = "那版能导出图层吗？"
    main = upload(user, "山峦.md", "# 岭光上色工具\n岭光上色版允许导出图层。")["entry"]
    folder = tmp_path / "paper"
    folder.mkdir()
    inbox = grant(user, "reports", folder)
    (folder / "平地.md").write_text("# 岭光描线工具\n岭光描线版无法导出图层。", encoding="utf-8")
    assert sync(user, inbox)["added"] == 1
    assert find(user, q)["status"] == "clarify"
    for source in ("manual", "reports"):
        page = find(user, q, source=source)
        assert page["status"] == "ok" and not page["choices"]
        (hit,) = page["items"]
        assert (hit["id"] == main["id"]) == (source == "manual")
    call(user, "library/" + main["id"], "DELETE", **consent(main))
    assert len(find(user, q)["items"]) == 1
    upload(user, "沉砂.md", "# 岭光加印工具\n岭光加印版不允许导出图层。")
    page = find(user, q)
    assert not page["choices"] and len(page["items"]) == 2


def test_reference_does_not_use_a_multi_offer_title_as_one_edition():
    first = candidate("晨岛木刻版与陶印版", "晨岛木刻版与陶印版支持转移余额。")
    second = candidate("晨岛油彩版", "晨岛油彩版无法转移余额。", key="b")
    assert not choice.alternatives([first, second])


def test_full_names_do_not_establish_a_family_without_a_pointer():
    for query in ("能转移余额吗？", "不同版本能转移余额吗？", "所有版本能转移余额吗？"):
        a = candidate("山光轻绘版", "山光轻绘版支持转移余额。", query=query)
        b = candidate("山光复绘版", "山光复绘版无法转移余额。", query=query, key="b")
        assert not choice.alternatives([a, b])
