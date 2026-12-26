"""Cross-check equivalent edition and time boundaries in the local search pipeline."""

import pytest

from app.services.retrieval_intent import analyze
from app.services.retrieval_rank import rank


@pytest.mark.parametrize(
    "tier,other", [("基础版", "专业版"), ("A型", "B型"), ("Mini", "Pro"), ("甲款", "乙款")]
)
@pytest.mark.parametrize("section", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_document_title_cannot_claim_the_other_edition(tier, other, section, reverse):
    title = f"银叶 {tier} 和 {other}"
    join = "\n" if section else " "
    prefix = "## " if section else ""
    parts = [f"{prefix}{tier}{join}不支持下载。", f"{prefix}{other}{join}支持下载。"]
    body = "# " + title + "\n" + "\n".join(parts[::-1] if reverse else parts)
    wrong = rank(analyze(f"银叶 {tier} 支持下载"), title=title, body=body)
    assert not wrong.end
    for name, expected in ((tier, parts[0]), (other, parts[1])):
        hit = rank(analyze(f"银叶 {name} 支持下载吗？"), title=title, body=body)
        assert hit.kind == "result" and expected in body[hit.start : hit.end]


@pytest.mark.parametrize("suffix", ["", " ", "\n", "\r\n"])
@pytest.mark.parametrize(
    "old,new",
    [
        ("不支持下载", "支持下载"),
        ("支持下载", "不支持下载"),
        ("不可以导出", "可以导出"),
        ("可以导出", "不可以导出"),
    ],
)
def test_adjacent_correction_is_not_cut_off(suffix, old, new):
    body = f"星舟原来{old}。{suffix}现在{new}。"
    for term in (new, f"{new.removeprefix('不')}吗？"):
        answer = rank(analyze(f"星舟 {term}"), title="星舟", body=body)
        assert answer.kind == "result" and f"现在{new}。" in body[answer.start : answer.end]
    assert not rank(analyze(f"星舟 {old}"), title="星舟", body=body).end


@pytest.mark.parametrize("other", ["现在不支持上传。", "现在不支持下载插件。", "现在不支持导出。"])
def test_unrelated_present_qualification_does_not_erase_a_different_feature(other):
    body = "星舟支持下载。" + other
    p = rank(analyze("星舟 支持下载"), title="星舟", body=body)
    assert "星舟支持下载。" in body[p.start : p.end]


def test_named_edition_does_not_borrow_the_other_edition_on_an_actual_read(user):
    from library_support import call, upload

    text = "# 海岬基础版和专业版\n基础版不支持下载。\n专业版支持下载。"
    doc = upload(user, "海岬.md", text)["entry"]

    def lookup(q):
        return call(user, "library/retrieve", "POST", q=q, entry_id=doc["id"], version=doc["version"])

    for q in ("海岬 基础版 支持下载", "海岬基础版 支持下载"):
        page = lookup(q)
        assert page["status"] in ("empty", "no_evidence")
        assert not any(item["quote"] for item in page["items"])
    for q, expected in (
        ("海岬基础版支持下载吗？", "基础版不支持下载。"),
        ("海岬 专业版 支持下载", "专业版支持下载。"),
    ):
        page = lookup(q)
        assert page["status"] == "ok"
        item = page["items"][0]
        assert expected in item["quote"]
        raw = call(user, f"library/{doc['id']}/versions/{item['edition_id']}")["body"]
        assert raw[item["start"] : item["end"]] == item["quote"]


@pytest.mark.parametrize("source", ["orca_export", "grok_export"])
@pytest.mark.parametrize("q", ["如何恢复旧版缓存？", "怎样恢复之前的设置？"])
def test_full_question_lookup_finds_a_gap_without_manufacturing_an_answer(user, tmp_path, source, q):
    from library_support import call, grant, sync, user_message, write_export

    path = write_export(tmp_path / "question.json", [user_message(q)])
    assert sync(user, grant(user, source, path))["missing"] == 1
    page = call(user, "library/retrieve", "POST", q=q, missing=True)
    assert page["status"] == "no_evidence"
    (item,) = page["items"]
    assert item["title"] == q
    assert not item["quote"] and item["kind"] == "missing"
    assert not item["evidence"]["sources"]
    assert call(user, "library", q=q, missing=True)["items"][0]["id"] == item["id"]
    prior = call(
        user,
        "library/retrieve",
        "POST",
        q=q,
        entry_id=item["id"],
        version=item["version"],
        edition_id=item["edition_id"],
    )
    assert prior["status"] == "no_evidence" and prior["items"][0]["kind"] == "missing"
    assert call(user, "library/retrieve", "POST", q="如何恢复旧版索引？")["total"] == 0


@pytest.mark.parametrize(
    "q,tag,text",
    [
        ("清岛 Pro 续航多久？", "Pro", "清岛 Mini 实测续航为 86 分钟。"),
        ("清岛 Mini 续航多久？", "Mini", "清岛 Pro 实测续航为 93 分钟。"),
        ("茶仓油耗下降了多少？", "下降", "茶仓油耗实测上升了 25%。"),
        ("茶仓油耗上升了多少？", "上升", "茶仓油耗实测下降了 13%。"),
        ("茶仓油耗下降了多少？", "下降", "茶仓油耗实测没有下降。"),
        ("霜田 需要联网", "需要联网", "霜田实测可离线使用。"),
    ],
)
def test_tag_is_not_proof_of_an_assertion_or_measurement(user, q, tag, text):
    from library_support import call, consent, upload

    raw = upload(user, "测试.txt", text)["entry"]
    call(user, "library/" + raw["id"], "PATCH", **consent(raw), tags=[tag])
    result = call(user, "library/retrieve", "POST", q=q)
    assert result["status"] in ("empty", "no_evidence")
    assert not any(hit["quote"] for hit in result["items"])


@pytest.mark.parametrize("sep", ["，", ", ", "："])
def test_numeric_release_heading_is_not_a_competing_measurement(user, sep):
    from library_support import call, upload

    body = f"峭壁 3.3{sep}实测续航为 86 分钟。"
    row = upload(user, "核实.txt", body)["entry"]
    q = "峭壁 3.3 续航多久？"
    for scope in (
        {},
        dict(edition_id=row["versions"][0]["id"], entry_id=row["id"], version=row["version"]),
    ):
        result = call(user, "library/retrieve", "POST", q=q, **scope)
        assert result["status"] == "ok"
        assert result["items"][0]["quote"] == body
    for wrong in ("峭壁 3.3，峭壁 3.4 实测续航为 86 分钟。", "峭壁 3.3 小时，续航为 86 分钟。"):
        assert not rank(analyze(q), title="", body=wrong).end


@pytest.mark.parametrize("q", ["云山是否收费？", "云山是免费的吗？", "云山需要付费吗？"])
@pytest.mark.parametrize("answer", ["免费", "不免费", "收费", "不收费", "需付费", "无需付费"])
def test_price_status_is_not_a_price_or_a_proposal(q, answer):
    body = f"云山{answer}。"
    hit = rank(analyze(q), title="云山", body=body)
    assert hit.kind == "result" and body[hit.start : hit.end] == body
    assert rank(analyze(q), title="云山", body="云山计划收费。").kind == "plan"
    assert rank(analyze(q), title="云山", body="云山收费吗？").kind != "result"
    assert not rank(analyze("云山需要多少钱？"), title="云山", body=body).end


@pytest.mark.parametrize("query", ["占用", "占用多久？"])
@pytest.mark.parametrize("category", ["report", "question"])
@pytest.mark.parametrize(
    "trail",
    [
        "延长观察后，实测占用为9毫秒。\n但仅在本机。",
        "答：复测占用 11 毫秒。\n仅限虚构试样。",
        "延长观察后，实测占用为9毫秒。\n实测占用为10毫秒。",
        "## 最后一次实验\n|项目|数值|\n|---|---|\n|实测占用|12毫秒|",
    ],
)
def test_dense_lookup_keeps_stronger_late_findings_and_conditions(monkeypatch, query, category, trail):
    from app.services import retrieval_rank

    many = "".join(f"占用{i}毫秒。记录顺序和观察条件。" for i in range(320))
    body = many + "\n" + trail
    kwargs = dict(title="实验", body=body, category=category)
    p = analyze(query)
    fast = rank(p, **kwargs)
    monkeypatch.setattr(retrieval_rank, "_may_improve", lambda *_: True)
    full = rank(p, **kwargs)
    assert fast == full
    assert fast.end > len(many)
    assert trail.split("。")[0] in body[fast.start : fast.end]
    if "仅" in trail:
        assert "仅" in body[fast.start : fast.end]


@pytest.mark.parametrize("target", ["占用4毫秒。", "实测占用4毫秒。", "答：实测占用4毫秒。"])
def test_upper_bound_tie_favors_safe_inner_position_over_earlier_edge(monkeypatch, target):
    from app.services import retrieval_rank

    plan = analyze("占用")
    body = (
        target
        + "\n"
        + "\n".join("复核观察" + target for _ in range(80))
        + "\n且同一条件下另测一次并重复检查"
        + target
        + "结束"
    )
    fast = rank(plan, title="", body=body)
    monkeypatch.setattr(retrieval_rank, "_may_improve", lambda *_: True)
    assert fast == rank(plan, title="", body=body)


@pytest.mark.parametrize(
    "term,positive,negative",
    [
        ("付费", "付费", "无需付费"),
        ("付费", "需要付费", "不付费"),
        ("付费", "应付费", "不用付费"),
        ("免费", "免费", "非免费"),
        ("收费", "收费", "免收费"),
        ("免费", "免费", "不再免费"),
        ("费用", "费用为十元", "付费用户有十人"),
    ],
)
def test_pricing_assertions_do_not_turn_the_opposite_or_a_user_count_into_evidence(
    term, positive, negative
):
    from app.services.retrieval_match import matcher

    check = matcher(analyze(f"雁塔 {term}"))
    assert check(title="雁塔", body=positive)
    assert not check(title="雁塔", body=negative)


@pytest.mark.parametrize("prior,current", [("支持下载", "不支持下载"), ("不支持下载", "支持下载")])
@pytest.mark.parametrize("separator", ["，", "，但", "然而", "。"])
def test_current_statement_overrides_old_polarity_both_ways(prior, current, separator):
    text = f"原来{prior}{separator}现在{current}。"
    assert not rank(analyze(prior), title="", body=text).end
    assert rank(analyze(current), title="", body=text).end


@pytest.mark.parametrize("subject", ["峭壁 3.3", "仅测试峭壁 3.3", "本次实测峭壁 3.3"])
@pytest.mark.parametrize("tail", ["", "，净重为 200 克", "，净重为 0.20 千克"])
def test_release_is_context_for_one_or_more_measurements(subject, tail):
    text = f"{subject}，实测续航为 86 分钟{tail}。"
    assert rank(analyze("峭壁 3.3 续航是多少？"), title="", body=text).end
    assert not rank(analyze("峭壁 3.3 续航 200 克"), title="", body=text).end


@pytest.mark.parametrize(
    "restriction",
    [
        "免费试用三天。",
        "免费版支持下载。",
        "首月免费。",
        "下载免费。",
        "不支持免费试用。",
        "付费用户有10人。",
        "收费版支持10人。",
    ],
)
@pytest.mark.parametrize("q", ["云山收费吗？", "云山是免费的吗？"])
def test_trial_or_tier_is_not_an_unqualified_billing_answer(q, restriction):
    hit = rank(analyze(q), title="云山", body="云山" + restriction)
    assert hit.kind != "result"
    text = "云山" + restriction + "云山正式收费。"
    hit = rank(analyze(q), title="云山", body=text)
    assert hit.kind == "result" and "正式收费。" in text[hit.start : hit.end]


@pytest.mark.parametrize(
    "q,body",
    [
        ("云山多少钱？", "云山收费 10 元。"),
        ("云山每月多少钱？", "云山每月收费 10 元。"),
        ("云山每月的价格是多少？", "云山每月收费 12.5 元。"),
        ("云山费用是多少？", "云山收费十元。"),
        ("云山收费多少元？", "云山收费为 99 元。"),
        ("云山是免费的吗？", "云山不免费。"),
        ("云山试用期免费吗？", "云山试用期免费。"),
        ("云山免费版支持下载吗？", "云山免费版支持下载。"),
        ("云山下载是免费的吗？", "云山下载免费。"),
    ],
)
def test_fee_query_requires_the_requested_qualification(user, q, body):
    from library_support import call, upload

    upload(user, "云山说明.md", body)
    page = call(user, "library/retrieve", "POST", q=q)
    assert page["status"] == "ok"
    assert body in page["items"][0]["quote"]


def test_unrelated_amount_or_preview_does_not_justify_a_price(user):
    from library_support import call, upload

    upload(user, "云山.md", "云山免费试用三天。")
    for q in ("云山免费吗？", "云山付费吗？", "云山 免费"):
        page = call(user, "library/retrieve", "POST", q=q)
        assert page["status"] == "no_evidence"
        assert page["items"][0]["match"] == "related"
    upload(user, "另购.md", "云山不收费，附加组件报价 88 元。")
    assert call(user, "library/retrieve", "POST", q="云山多少钱？")["status"] in (
        "empty",
        "no_evidence",
    )


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_repeated_title_pruning_does_not_drop_section_context_or_an_end_claim(ending):
    label = "青木核对"
    title = f"# {label}{ending}"
    preface = "按次序记录原始资料。" * 440 + ending
    tail = "实测有效结果为第三批。"
    body = title + preface + tail
    query = analyze("有效结果")
    hit = rank(query, title=label, body=body)
    assert body[hit.start : hit.end] == tail
    assert not rank(analyze(label), title=label, body=body).end
    section = title + "## 有效结果" + ending + preface + "复测耗时 11 毫秒。"
    hit = rank(query, title=label, body=section)
    assert hit.kind == "result" and section[hit.start : hit.end].endswith("11 毫秒。")
