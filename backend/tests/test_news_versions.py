"""FR4: synthetic daily articles only, with an isolated database on each test."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent
from sqlalchemy import select
from test_grok_daily import MINUTE, NINE
from test_insights import accept

from app.main import create_app
from app.models.insights import Article, ArticleOrigin, Bookmark, PressLine
from app.models.library import Entry
from app.repositories.owned import writing
from app.services import news

CASES = (
    ("2.0", "只测试了旧版 1.9，新版尚未测试。", "相同设备"),
    ("3.0", "转写延迟对照。", "成绩仅适用于 2.9 版，3.0 版未测。"),
    ("4.0 Pro", "仅测试 Mini 版，Pro 版未测。", "相同设备"),
)


def announcement(version):
    return f"- 【官方发布】星图 {version}｜发布实时字幕。｜https://release.example/subtitles"


def benchmark(version, text="转写延迟实测。", conditions="相同设备"):
    return (
        f"- 【独立评测】星图 {version}｜{text}｜任务：实时字幕｜条件：{conditions}｜"
        "对照：本机方案｜结果：1.9 毫秒｜局限：仅测安静环境｜https://test.example/subtitles"
    )


def review(t, row, status, **facts):
    return call(
        t,
        "news/" + row["id"] + "/evidence",
        "PUT",
        status,
        **consent(row),
        kind="benchmark",
        topic=row["title"],
        facts={"task": "转写", "result": "1.9 毫秒", **facts},
    )


def check_gap(t, title):
    (group,) = call(t, "news", q=title)["groups"]
    assert "暂无独立评测" in group["gaps"], (title, group["gaps"])
    (release,) = group["evidence"]
    assert release["kind"] == "announcement" and group["total"] == 1
    assert group["references"] == [release["id"]]
    assert call(t, "news", q=title, channel="independent")["total"] == 0


def test_six_daily_items_keep_conflicting_reports_searchable_but_uncited(t):
    accept(t, *(line for case in CASES for line in (announcement(case[0]), benchmark(*case))))
    for version, text, conditions in CASES:
        title = "星图 " + version
        check_gap(t, title)
        (group,) = call(t, "news", q=text)["groups"]
        assert not group["references"] and not group["topic"]
        (lead,) = group["evidence"]
        assert lead["kind"] == "lead" and lead["origin_ids"]
        assert (lead["title"], lead["excerpt"], lead["facts"]["conditions"]) == (
            title,
            text,
            conditions,
        )
        assert call(t, "news/" + lead["id"]) == group
    assert call(t, "news", q="星图")["total"] == 6
    t.now = NINE + 180 * MINUTE
    assert t.state.scheduler.publish() == 1
    brief = call(t, "briefs", cutoff=t.now)
    assert brief["news_total"] == 6
    leads = [row for row in brief["news"] if row["kind"] == "lead"]
    assert len(leads) == 3
    assert all(not row["topic"] and not row["method"] and not row["step"] for row in leads)


@pytest.mark.parametrize("case", [*CASES, ("2.0", "只测试星图 1.9。", "同一设备")])
def test_review_cannot_drop_original_limits(t, case):
    accept(t, benchmark(*case))
    (group,) = call(t, "news")["groups"]
    (row,) = group["evidence"]
    assert review(t, row, 422)["error"]["code"] == "mixed_version"
    assert call(t, "news/" + row["id"]) == group


@pytest.mark.parametrize("field", ["scope", "task", "conditions", "comparison", "result", "limitation"])
def test_review_cannot_add_conflicting_facts_to_valid_report(t, field):
    accept(t, benchmark("3.0"))
    (group,) = call(t, "news", q="星图 3.0")["groups"]
    (row,) = group["evidence"]
    facts = {field: "只测试了旧版 2.9，新版尚未测试。"}
    assert review(t, row, 422, **facts)["error"]["code"] == "mixed_version"
    assert call(t, "news/" + row["id"]) == group


@pytest.mark.parametrize(
    "version,text,conditions",
    [
        ("2.0", "只测试了 2.0 版。", "测量 12 次，耗时 1.9 毫秒"),
        ("3.0", "延迟为 1.8 和 1.9 毫秒。", "2026.12.25 测量 30 次"),
        ("4.0 Pro", "仅测试 Pro 版，旧版未测。", "与 1.9 毫秒基线相比"),
        ("4.0 Pro", "4.0 版已测，无字图片未测。", "试验日期为 2026.12.24 和 2026.12.25"),
        ("3.0", "新版未测试长文本。", "分别测量 12 次和 30 次"),
    ],
)
def test_legitimate_measurements_still_count_and_allow_review(t, version, text, conditions):
    accept(t, benchmark(version, text, conditions))
    (group,) = call(t, "news", q="星图 " + version)["groups"]
    (row,) = group["evidence"]
    assert row["kind"] == "benchmark" and group["references"] == [row["id"]]
    assert "暂无独立评测" not in group["gaps"]
    revised = review(t, row, 200, conditions=conditions, result=text)
    assert revised["reviewed"] and revised["version"] == row["version"] + 1
    assert call(t, "news/" + row["id"])["evidence"] == [revised]


@contextmanager
def instance(paths, tmp_path):
    t = SimpleNamespace(now=NINE, folder=tmp_path)
    app = create_app(
        paths,
        accounts=FakeAccounts(),
        clock=lambda: t.now,
        generate=lambda *_: pytest.fail("unexpected model request"),
    )
    with open_client(app) as client:
        sign_in(client)
        t.client, t.state = client, app.state
        yield t


def stored(t):
    with t.state.db() as db:
        return [
            db.execute(select(table.__table__).order_by(table.id)).all()
            for table in (Entry, Article, ArticleOrigin, PressLine, Bookmark)
        ]


def test_legacy_classification_after_restart_keeps_personal_edits_and_frozen_issue(
    paths, tmp_path, monkeypatch
):
    with instance(paths, tmp_path) as t:
        with monkeypatch.context() as patch:
            patch.setattr(news, "classify", lambda item: (news.ROLES[item.channel], "星图-2.0"))
            accept(t, announcement("2.0"), benchmark(*CASES[0]))
        # Simulate an existing personal review from the older build, without invoking new validation.
        with writing(t.state.db) as db:
            row = db.scalar(select(Article).where(Article.channel == "independent"))
            assert row.kind == "benchmark"
            row.reviewed, row.version = True, 2
            row.facts = {**row.facts, "task": "个人核对过的任务"}
            key = row.id
        call(t, "bookmarks/" + key, "PUT", article_version=2, confirm=True, version=0, project_id=None)
        t.now = NINE + 180 * MINUTE
        assert t.state.scheduler.publish() == 1
        baseline = stored(t)
    with instance(paths, tmp_path) as t:
        check_gap(t, "星图 2.0")
        (group,) = call(t, "news", q="旧版")["groups"]
        assert not group["references"] and not group["topic"]
        assert call(t, "news/" + key) == group
        (lead,) = group["evidence"]
        assert lead["kind"] == "lead" and lead["id"] == key and lead["origin_ids"]
        assert lead["reviewed"] and lead["version"] == 2 and lead["facts"]["task"] == "个人核对过的任务"
        assert call(t, "bookmarks")["items"][0]["evidence"] == lead
        for params in ({}, {"cutoff": NINE + 180 * MINUTE}):
            t.now = params.get("cutoff", NINE)
            brief = call(t, "briefs", **params)
            (old,) = [v for v in brief["news"] if v["excerpt"] == CASES[0][1]]
            assert old["kind"] == "lead" and not old["topic"] and not old["method"] and not old["step"]
        home = call(t, "home")
        (story,) = [s for s in home["daily"] if s["evidence"]["id"] == key]
        assert story["assessment"]["exclusion"] and story["evidence"] == lead
        assert key not in home["recommended"] and "1.9 毫秒" not in story["takeaway"]
        assert review(t, lead, 422)["error"]["code"] == "mixed_version"
        assert stored(t) == baseline


@pytest.mark.parametrize("size", (10000, 16384, 16385, 20000))
def test_synthetic_benchmark_page_cost(tmp_path, monkeypatch, size):
    """Observe costs, never use timing as a pass threshold. No real source files."""
    from statistics import median
    from time import perf_counter

    from test_news_chunks import NOW, count_queries, entry

    from app.repositories import database as repository
    from app.repositories.database import database
    from app.tools import daily

    def sample(i):
        return daily.Item(
            f"星图 {i % 64 + 1}.0",
            f"第 {i} 组测得平均耗时 1.9 毫秒。",
            "independent",
            f"https://test.example/result/{i}",
            {"task": "语音转写", "result": "1.9 毫秒", "conditions": "同一设备"},
            NOW,
            True,
        )

    with database(tmp_path) as factory, writing(factory) as db:
        monkeypatch.setattr(daily, "parts", lambda body, stamp, now: body)
        assert news.reconcile(db, "a", entry(db), map(sample, range(size)), NOW) == size
    visits = 0
    original = repository.conflicts

    def counted(*args, **kwargs):
        nonlocal visits
        visits += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(repository, "conflicts", counted)
    # Reopen after seeding. Compare only queries over known valid rows.
    for label, q in [("all", ""), ("control", ""), ("exact", "星图 1.0")]:
        with database(tmp_path) as factory, factory() as db, monkeypatch.context() as patch:
            if label == "control":
                patch.setattr(news, "topic_clause", lambda: Article.topic)
            elapsed, misses = [], []
            with count_queries(db) as queries:
                for _ in range(4):
                    visits = 0
                    start = perf_counter()
                    page = news.page(db, "a", q=q)
                    elapsed.append((perf_counter() - start) * 1000)
                    misses.append(visits)
                    assert page.total == (1 if q else 64)
                    assert len(page.groups) == (1 if q else 8)
                    for group in page.groups:
                        topic_index = int(group.topic.split("-")[1].split(".")[0]) - 1
                        assert group.total == size // 64 + (topic_index < size % 64)
                        assert len(group.references) == 16
                        assert all(
                            e.topic == group.topic and e.id in group.references for e in group.evidence
                        )
            assert not (queries["INSERT"] or queries["UPDATE"] or queries["DELETE"])
            if label == "all":
                # Check actual re-evaluations, independent of machine speed.
                # Overflow still produces misses, without a full scan of cold entries.
                assert misses[0] >= size
                assert all(max(0, size - 16384) <= n < size // 2 for n in misses[1:])
            print(
                f"{size} {label} first {elapsed[0]:.1f} ms, median of 3 warm {median(elapsed[1:]):.1f} ms, checks {misses}"
            )


@pytest.mark.parametrize(
    "pair", ["Pro 与 Mini", "Pro vs Mini", "Mini vs. Pro", "Pro/Mini", "Pro 版和 Mini 版"]
)
def test_mixed_variants_are_not_evidence_even_when_only_one_has_a_family(t, pair):
    title = "星图 2.0 Pro"
    mixed = f"星图 2.0 {pair}" if pair.startswith("Pro") else title
    body = (pair if mixed == title else "") + "两款混合计分，无法拆分。"
    line = benchmark("2.0 Pro", body).replace(title, mixed)
    accept(t, announcement("2.0 Pro"), line, benchmark("2.0 Pro"))
    groups = call(t, "news", q="星图")["groups"]
    rows = [r for g in groups for r in g["evidence"] if r["channel"] == "independent"]
    (suspect,) = [r for r in rows if "混合" in r["excerpt"]]
    (valid,) = [r for r in rows if "混合" not in r["excerpt"]]
    (group,) = call(t, "news", q=title)["groups"]
    assert group["total"] == 2 and valid["id"] in group["references"]
    assert (
        suspect["kind"] == "lead" and not suspect["topic"] and suspect["id"] not in group["references"]
    )
    call(
        t,
        "news/" + suspect["id"] + "/evidence",
        "PUT",
        422,
        **consent(suspect),
        topic=title,
        kind="benchmark",
        facts={"task": "转写", "result": "1.9 毫秒"},
    )
    assert review(t, valid, 422, comparison=pair)["error"]["code"] == "mixed_version"


@pytest.mark.parametrize(
    "conditions",
    [
        "只测 Pro，Mini 未测。",
        "仅测试 Pro 版，Mini 版尚未测试。",
        "在 iPad Pro 与 Mini 上测 12 次，耗时 1.9 毫秒。",
        "在iPad Pro 与 Mini 上测 12 次，耗时分别为 1.8s 和 1.9s。",
        "在 iPad Pro 和 iPad mini 上各测 20 次。",
        "设备为 Mac mini，与 1.9 毫秒基线对照。",
        "Pro 和 Pro 同版复测。",
    ],
)
def test_variant_aliases_do_not_misclassify_devices_or_exclusions(t, conditions):
    accept(t, benchmark("2.0 Pro", conditions=conditions))
    (group,) = call(t, "news", q="星图 2.0 Pro")["groups"]
    (row,) = group["evidence"]
    assert row["kind"] == "benchmark"
    assert review(t, row, 200, conditions=conditions)["kind"] == "benchmark"


def test_legacy_conflicts_are_isolated_before_paging_and_cache_follows_edited_facts(t, monkeypatch):
    # More old labels than both list limits. A valid measurement must still be on page one.
    with monkeypatch.context() as patch:
        patch.setattr(news, "classify", lambda item: (news.ROLES[item.channel], "星图-2.0"))
        accept(
            t,
            announcement("2.0"),
            benchmark("2.0"),
            *(benchmark("2.0", f"旧数据第 {i} 组。", "仅测试 1.9 版。") for i in range(17)),
        )
    (valid,) = call(t, "news", q="星图 2.0")["groups"]
    assert valid["total"] == len(valid["references"]) == 2
    pages = [call(t, "news", q="星图", offset=x) for x in (0, 8, 16, 24)]
    assert [len(p["groups"]) for p in pages] == [8, 8, 2, 0] and all(p["total"] == 18 for p in pages)
    leads = [g for p in pages for g in p["groups"] if not g["topic"]]
    assert len({g["evidence"][0]["id"] for g in leads}) == 17
    assert all(g["total"] == 1 and not g["references"] for g in leads)

    # Change only a manual field in this synthetic legacy row with the cache warm.
    # Even a reused fingerprint and unchanged revision cannot override the actual content.
    (key,) = [r["id"] for r in valid["evidence"] if r["kind"] == "benchmark"]
    with writing(t.state.db) as db:
        row = db.get(Article, key)
        row.facts = {**row.facts, "result": "只测试了旧版 1.9。"}
    check_gap(t, "星图 2.0")
    assert not call(t, "news/" + key)["topic"]
    with writing(t.state.db) as db:
        row = db.get(Article, key)
        row.facts = {**row.facts, "result": "1.9 毫秒"}
    assert call(t, "news", q="星图 2.0")["groups"] == [valid]


@pytest.mark.parametrize(
    "text",
    [
        "仅测试 Mini 版。",
        "仅测试 Mini。",
        "成绩仅适用于 1.9 版。",
        "旧版 1.9 的均值。",
        "只测试了 1.9。",
        "仅针对 V1.9。",
        "新版未测试。",
        "Pro 没有测试。",
        "2.0 版尚未实测。",
        "测试版本号：1.9。",
        "Pro 与 Mini 分别为 1.9 和 2.4 毫秒。",
    ],
)
def test_one_conflicting_claim_is_sufficient(text):
    from app.tools import daily

    (item,) = daily.parts(benchmark("2.0 Pro", text), NINE, NINE)
    assert news.classify(item) == ("lead", "")


def test_cached_decisions_depend_on_each_live_field_and_survive_eviction():
    from app.repositories.database import benchmark_checker

    check = benchmark_checker(capacity=2)
    good = ("星图-2.0-pro", "星图 2.0 Pro", "合法同版成绩。", "{}")
    bad = ("星图-2.0-mini", "星图 2.0 Pro 与 Mini", "Pro 未测。", '{"result":"旧版 1.9 的成绩。"}')
    for _ in range(20):
        assert check(*good) is False
        for index, changed in enumerate(bad):
            fields = list(good)
            fields[index] = changed
            assert check(*fields) is True
            assert check(*fields) is True
