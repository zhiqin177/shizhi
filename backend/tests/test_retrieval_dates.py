"""Calendar evidence must match the subject, event, edition and active assertion."""

import pytest
from library_support import call, consent, upload

from app.services.retrieval_dates import classify
from app.services.retrieval_intent import analyze
from app.services.retrieval_rank import rank

ROUTE = "library/retrieve"


@pytest.mark.parametrize(
    "claim",
    [
        "到期前3天提醒。",
        "到期时间为4月31日。",
        "到期日为2027年2月29日。",
        "到期日为2月30日。",
        "到期后还可保留10天。",
        "到期日为六月十日。现改至十三月五日。",
        "到期时间为5月20日，仅限新用户。",
        "到期日为5月1日。该日期已撤销。",
        "到期日为5月1日。前提是续期成功。",
        "续期申请有效期为五月一日至五月十日。",
        "到期日为七月三日吗？",
        "到期提醒时间为5月1日。",
        "到期时间为2024-02-31。",
        "到期时间为六月一日25:00。",
        "到期日已由五月一日提前至五月三日。",
        "到期日原定为6月2日，新日期待定。",
        "到期日为六月一日，到期日为六月十日。",
    ],
)
def test_date_must_be_applicable(claim):
    body = "紫云会员" + claim
    hit = rank(analyze("紫云会员何时到期？"), title="", body=body)
    assert hit.kind != "result"


@pytest.mark.parametrize(
    "claim",
    [
        "到期时间为八月二十日。",
        "到期日为2028年2月29日。",
        "到期日为2024-02-29。",
        "于十二月二十一日到期。",
        "到期日是二〇二七年三月二日。",
        "有效期至九月十日。",
        "到期日是5月5日下午三点。",
        "到期日已由5月1日延至5月3日。",
        "有效期为三月一日至五月一日。",
    ],
)
def test_explicit_expiry_with_exact_offsets(claim):
    quote = "绿竹会员" + claim
    text = "其他说明。" + quote
    span = rank(analyze("绿竹会员何时到期？"), title="", body=text)
    assert span.kind == "result" and text[span.start : span.end] == quote


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("报名和缴费分别于五月三日和五月五日截止。", True),
        ("报名和缴费分别于五月三日和二月三十日截止。", False),
        ("报名截止日已由四月一日推迟至三月一日。", False),
        ("报名截止日期为六月一日，现改至六月八日。", True),
        ("报名时间为六月一日至六月八日。", True),
        ("报名日期为六月八日至六月一日。", False),
    ],
)
def test_one_claim_per_named_event(phrase, expected):
    assert classify(("紫叶赛", "报名截止"), "紫叶赛" + phrase, "") is expected


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    "q,answer,wrong",
    [
        (
            "风雪展何时截止报名？",
            "风雪展报名截止日期为六月十五日。",
            "风雪展报名截止日为6月3日。该日期已取消。",
        ),
        ("砾石会员何时到期？", "砾石会员到期日为九月三日。", "砾石会员到期前3天发送短信提醒。"),
        (
            "青麦展报名何时截止？",
            "青麦展报名截止日为五月二日。现改至五月四日。",
            "青麦展报名费为50元，缴费截止日为5月5日。",
        ),
    ],
)
def test_only_correct_version_can_prove_date(user, q, answer, wrong, reverse):
    bodies = (answer, wrong) if reverse else (wrong, answer)
    docs = {body: upload(user, f"资料{i}.md", body)["entry"] for i, body in enumerate(bodies)}
    result = call(user, ROUTE, "POST", q=q, limit=1)
    assert result["status"] == "ok"
    hit = result["items"][0]
    row = docs[answer]
    assert hit["id"] == row["id"] and hit["version"] == row["version"]
    assert hit["quote"] == answer == answer[hit["start"] : hit["end"]]
    assert hit["kind"] == "result" and hit["match"] != "related" and hit["evidence"]["sources"]
    call(user, "library/" + row["id"], "DELETE", **consent(row))
    page = call(user, ROUTE, "POST", q=q, limit=10)
    assert page["status"] in ("no_evidence", "empty")
    assert not any(h["kind"] == "result" for h in page["items"])


@pytest.mark.parametrize(
    "body,q,ok",
    [
        ("白云会员到期时间为八月九日。", "白云会员到期时间 八月", True),
        ("白云会员到期时间为十二月九日。", "白云会员到期时间 二月", False),
        ("白云会员到期时间为八月九日，五月一日开卡。", "白云会员到期时间 五月", False),
        ("仅限新用户。白云会员到期时间为八月九日。", "白云会员何时到期？", False),
        ("白云会员到期时间为八月九日。", "白云会员到期时间 十月", False),
    ],
)
def test_month_is_a_filter_not_a_new_source(body, q, ok):
    span = rank(analyze(q), title="", body=body)
    assert (span.kind == "result" and not span.related) is ok
