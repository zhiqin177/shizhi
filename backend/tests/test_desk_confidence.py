"""Source, confidence, attention and reader choices are distinct. No live requests."""

import pytest
from test_workspace_desk import DAY, get, post, report
from test_workspace_desk import desk as desk
from test_workspace_desk import root as root

from app.repositories import sessions
from workspace_trial.lookup import lookup

LINK = "https://wire.example.org/rumour"


def claim(label="【官方发布】", title="靛蓝星河", url=LINK):
    return (
        f"{label}{title}｜发布日期：{DAY}｜宣称效率翻倍｜范围：桌面用户｜条件：相同样本｜"
        f"对照：旧版｜结果：自报效率翻倍｜局限：样本较少｜建议：检查复测｜{url}"
    )


def submit(desk, line):
    receipt = post(desk, "receive", text=report(1, line, total=1))
    paper = get(desk, "paper/" + receipt["first"])
    assert receipt["count"] == 1 and paper["original"] == line
    return paper


def find(desk, query):
    with desk.app.state.db() as db:
        return lookup(db, sessions.OWNER, query, [])


def test_attention_does_not_demote_a_scoped_editorial_estimate_or_double_count_commentary(desk):
    hot = get(desk, area="热议")
    record = next(row for row in hot["rows"] if row["id"] == "deepseek-cost")
    assert record["attention"] == "热议回看" and record["quality"] == "团队估算"
    article = get(desk, "paper/deepseek-cost")
    assert article["url"].startswith("https://arxiv.org/")
    assert article["context_url"].startswith("https://fsi.stanford.edu/")
    assert "不能算作第二份独立" in article["basis"]
    assert "估算" in article["wording"] and "V3" in article["wording"]
    assert "未计入" in article["wording"] and "总投入" in article["limit"]
    hits = find(desk, "DeepSeek V3")
    assert hits[0].id == article["id"] and hits[0].wording == article["wording"]


@pytest.mark.parametrize("query", ["DeepSeek 股价", "DeepSeek R1", "DeepSeek R2"])
def test_a_publisher_name_or_an_exclusion_is_not_evidence_for_another_claim(desk, query):
    assert not find(desk, query)


@pytest.mark.parametrize(
    "label,quality,hot",
    [
        ("【热传待核】", "热传待核", True),
        ("【热议待核】", "热传待核", True),
        ("【存疑】", "存疑待核", False),
        ("【更正】", "更正待核", False),
        ("[存疑]", "存疑待核", False),
        ("【官方发布】[热议待核]", "热传待核", True),
        ("【公告】存疑：", "存疑待核", False),
        ("【独立评测】【更正】", "更正待核", False),
    ],
)
def test_flags_survive_ingestion_and_a_personal_verdict_cannot_upgrade_them(desk, label, quality, hot):
    item = submit(desk, claim(label))
    assert item["quality"] == quality and bool(item["attention"]) is hot
    assert not item["wording"]
    assert bool(get(desk, area="热议", q="靛蓝星河")["rows"]) is hot
    assert not find(desk, "靛蓝星河")
    post(desk, "mark", id=item["id"], decision="已验证", saved=True, note="我看过这个消息了")
    saved = get(desk, "paper/" + item["id"])
    assert saved["mark"]["decision"] == "已验证" and saved["mark"]["saved"]
    assert saved["quality"] == quality and saved["basis"] == item["basis"]
    assert not saved["wording"] and not find(desk, "靛蓝星河")


def test_correction_and_doubt_are_preserved_separately_from_the_initial_report(desk):
    lines = [claim(label) for label in ("【热传待核】", "【存疑】", "【更正】")]
    reply = post(desk, "receive", text=report(1, *lines, total=1))
    assert reply["count"] == reply["unique"] == 3
    rows = get(desk, area="公开回报", q="靛蓝星河")["rows"]
    assert {r["quality"] for r in rows} == {"热传待核", "存疑待核", "更正待核"}
    assert {get(desk, "paper/" + r["id"])["original"] for r in rows} == set(lines)
    assert not find(desk, "靛蓝星河")


@pytest.mark.parametrize(
    "field,value",
    [("条件", "未知"), ("结果", "待核实"), ("局限", "未披露")],
)
def test_placeholders_are_not_evidence_of_complete_conditions(desk, field, value):
    text = claim()
    original = next(col for col in text.split("｜") if col.startswith(field + "："))
    item = submit(desk, text.replace(original, field + "：" + value))
    assert item["quality"] == "条件待补" and not item["wording"]
    assert all(not hit.wording for hit in find(desk, "靛蓝星河"))


@pytest.mark.parametrize(
    "text",
    [
        claim().replace(f"发布日期：{DAY}｜", ""),
        claim().replace(DAY, "2099-01-01"),
        claim().replace(DAY, "2025-02-30"),
        claim().replace("｜" + LINK, ""),
        claim(url="http://wire.example.org/rumour"),
        claim() + " https://other.example.org/report",
    ],
)
def test_incomplete_provenance_stays_in_the_library_without_entering_evidence(desk, text):
    receipt = post(desk, "receive", text=report(1, text, total=1))
    assert receipt["uncertain"] == 1
    item = get(desk, "paper/" + receipt["first"])
    assert item["quality"] == "待核出处" and not item["wording"]
    assert not find(desk, "靛蓝星河")


def test_self_reported_official_and_independent_labels_never_authorize_attribution(desk):
    rows = [
        claim("【官方发布】", "靛蓝星河官方公告"),
        claim("【独立评测】", "靛蓝星河独立验证"),
    ]
    post(desk, "receive", text=report(1, *rows, total=1))
    page = get(desk, area="公开回报", q="靛蓝星河")
    assert page["total"] == 2
    for clip in page["rows"]:
        item = get(desk, "paper/" + clip["id"])
        assert item["quality"] == "来源待查证"
        assert item["source"] == "wire.example.org"
        assert any(tag.startswith("自报类别") for tag in item["tags"])
        assert "未独立核实" in item["basis"] and not item["wording"]
        post(desk, "mark", id=item["id"], decision="已验证")
        marked = get(desk, "paper/" + clip["id"])
        assert not marked["wording"] and marked["quality"] == item["quality"]
    # Related leads, if shown, cannot be treated as independent confirmation.
    for hit in find(desk, "靛蓝星河"):
        assert hit.quality == "来源待查证" and not hit.wording and not hit.original


def test_personal_blog_cannot_pose_as_a_verified_release(desk):
    result = post(
        desk,
        "blog",
        title="【官方发布】靛蓝星河",
        url=LINK,
        text="靛蓝星河的自述。\n" + claim("【官方发布】"),
    )
    post(desk, "mark", id=result["id"], decision="已验证", saved=True)
    item = get(desk, "paper/" + result["id"])
    assert item["category"] == "博客文章" and item["mark"]["decision"] == "已验证"
    assert not item["wording"] and not item["attention"]
    assert not get(desk, area="公开回报")["rows"]
    assert not get(desk, area="热议", q="靛蓝星河")["rows"]
    assert not find(desk, "靛蓝星河")


def test_reported_publisher_and_link_alerts_are_scoped_and_cannot_change_claims(desk):
    original = submit(desk, claim().replace("范围：桌面用户", "范围：虚构周刊／桌面用户"))
    assert original["reported_by"] == "虚构周刊" and "虚构周刊" in original["basis"]
    assert not original["wording"] and not original["cautions"]
    alternate = submit(desk, claim("【存疑】", url=LINK + "-unrelated"))
    assert not alternate["reported_by"] and not get(desk, "paper/" + original["id"])["cautions"]
    correction = submit(desk, claim("【更正】", "靛蓝星河更正用时").replace("效率翻倍", "尚无结论"))
    previous = get(desk, "paper/" + original["id"])
    assert [s["id"] for s in previous["cautions"]] == [correction["id"]]
    assert previous["original"] == original["original"]
    assert not get(desk, "paper/" + alternate["id"])["cautions"]
    assert not get(desk, "paper/" + correction["id"])["cautions"]


def test_unknown_urls_are_never_assumed_to_be_the_same_source(desk):
    original = submit(desk, claim(url=""))
    submit(desk, claim("【存疑】", url=""))
    assert not get(desk, "paper/" + original["id"])["cautions"]
