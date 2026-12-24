"""Source confidence, version integrity, current knowledge and consent."""

import pytest
from library_support import (
    answer_message,
    call,
    consent,
    grant,
    project,
    sync,
    user_message,
    write_export,
)
from sqlalchemy import select
from test_grok_daily import MINUTE, NINE, A, B, C, D, E, F, deliver

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.insights import Article, Bookmark, Preference
from app.models.library import Entry, Project
from app.models.tables import Audit
from app.repositories.owned import writing
from app.schemas.insights import Save, TopicView
from app.services import methods, news, preferences
from app.tools import daily


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("GPT-5.2", "GPT-5.2"),
        ("GPT-5.2 Pro版", "GPT-5.2-pro"),
        ("GPT-5.2 mini版", "GPT-5.2-mini"),
        ("GPT-5.2-2026-12-13", "GPT-5.2-2026-12-13"),
        ("DeepSeek V4.1 Flash", "DeepSeek-V4.1-flash"),
        ("Claude Sonnet 4.5", "Claude-sonnet-4.5"),
        ("Gemini 2.5 Pro", "Gemini-2.5-pro"),
        ("弦音 1.0", "弦音-1.0"),
        ("Qwen3-8B", "Qwen-3-8b"),
        ("弦音 2.0 版本", "弦音-2.0"),
    ],
)
def test_variant_is_part_of_version(text, expected):
    assert news.topics(text) == {expected}


@pytest.mark.parametrize(
    "value",
    [
        "GPT",
        "研发报告",
        "1.2",
        "ChatGPT",
        "GPT-5.2 vs GPT-5.1",
        "GPT-5.2 与 5.1",
        "GPT-5.2 mini和GPT-5.2",
        "GPT-5.1-",
        "GPT-5.2和DeepSeek-V3",
    ],
)
def test_never_transfer_ambiguous_evidence(value):
    item = daily.Item(value, "对照测试", "independent", "https://review.example/page", {}, NINE, True)
    assert news.classify(item) == ("lead", "")


def accept(t, *lines):
    t.now = NINE
    src = grant(t, "grok_file", deliver(t.folder / "daily.md", *lines))
    sync(t, src)
    return src


def story_content(topic):
    # Random identifiers can contain "220" without carrying a latency measurement.
    # Exclude only opaque identities. Check reference ownership separately below.
    return TopicView.model_validate(topic).model_dump_json(
        exclude={
            "references": True,
            "evidence": {"__all__": {"id", "origin_ids", "project_id"}},
        }
    )


def test_identifiers_are_not_measurements_but_results_and_guidance_are(t):
    accept(t, E)
    view = call(t, "news")["groups"][0]
    row = view["evidence"][0]
    row["id"] = row["project_id"] = "220" + "a" * 29
    row["origin_ids"] = view["references"] = [row["id"]]
    assert "220" not in story_content(view)
    row["facts"]["result"] = "220 毫秒"
    assert "220 毫秒" in story_content(view)
    row["facts"]["result"] = ""
    view["suggestion"] = "用 220 毫秒作对照"
    assert "220 毫秒" in story_content(view)


def test_timeline_of_an_announcement_until_evidence_and_both_opinions(t):
    src = accept(t, A)
    one = call(t, "news")["groups"][0]
    assert "暂无独立评测" in one["gaps"] and "暂无社区反馈" in one["gaps"]
    assert one["evidence"][0]["stated_date"]
    path = t.folder / "daily.md"
    deliver(path, A, B, C, D, E, at=NINE)
    assert sync(t, src)["updated"] == 1
    items = call(t, "news")["groups"]
    assert len(items) == 2
    newer, older = sorted(items, key=lambda row: row["topic"], reverse=True)
    assert newer["topic"] == "弦音-2.1" and "220" not in story_content(newer)
    assert older["topic"] == "弦音-2.0" and "220 毫秒" in story_content(older)
    assert [r["facts"]["result"] for r in older["evidence"] if r["kind"] == "benchmark"] == ["220 毫秒"]
    (release,) = newer["evidence"]
    assert newer["total"] == 1 and newer["references"] == [release["id"]]
    assert release["kind"] == "announcement" and release["excerpt"] == "增加标点。"
    assert release["url"] == "https://release.example/new"
    assert set(newer["references"]).isdisjoint(older["references"])
    assert not newer["evidence"][0]["stated_date"]
    assert "暂无独立评测" in newer["gaps"]
    assert older["total"] == 4 and not older["gaps"]
    assert {r["id"] for r in older["evidence"]} == set(older["references"])
    assert {r["excerpt"] for r in older["evidence"] if r["kind"] == "feedback"} == {
        "在地铁上会漏词。",
        "在会议室效果很好。",
    }
    assert "个别意见" in older["suggestion"]
    assert all(row["origin_ids"] for row in older["evidence"])
    assert call(t, "news", q="弦音 2.0")["groups"] == [older]
    assert call(t, "news", channel="community")["groups"] == [older]
    assert call(t, "news", q="地铁")["groups"] == [older]
    assert call(t, "news", q="%")["total"] == 0
    assert not call(t, "projects")["projects"]
    assert sync(t, src)["added"] == 0
    assert call(t, "briefs")["news_total"] == 5


def test_no_public_fetch_or_verified_claim_for_missing_link(t):
    accept(
        t,
        "- 【官方发布】弦音 3.0｜传言要发布。",
        "- 【网评】弦音 3.0｜单次体验。｜http://internal.local/",
        "- 【评测】弦音 2.0 对比弦音 2.1｜不可信｜https://test.example/b",
    )
    call(t, "feeds", status=404)
    story = call(t, "news", q="3.0")["groups"][0]
    assert all(x["kind"] == "lead" and not x["url"] for x in story["evidence"])
    assert "暂无带原文的发布公告" in story["gaps"]
    assert "internal.local" not in str(call(t, "briefs"))
    item = story["evidence"][0]
    call(
        t,
        "news/" + item["id"] + "/evidence",
        "PUT",
        422,
        **consent(item),
        kind="announcement",
        topic="弦音 3.0",
        facts={"result": "声称发布"},
    )


def test_manual_review_cannot_move_scores_or_roles_and_retracts_old_brief(t):
    accept(t, B)
    t.now = NINE + 180 * MINUTE
    assert t.state.scheduler.publish() == 1
    row = call(t, "news")["groups"][0]["evidence"][0]
    url = "news/" + row["id"] + "/evidence"
    draft = dict(
        **consent(row),
        kind="benchmark",
        topic="弦音 2.0",
        facts={"task": "短录音", "result": "220 毫秒"},
    )
    for edits, status in [
        ({"topic": "弦音 2.1"}, 409),
        ({"kind": "announcement"}, 422),
        ({"topic": "弦音 2.0 和弦音 2.1"}, 422),
        ({"facts": {"result": "弦音 3.0 是 130 毫秒", "task": "对照"}}, 422),
        ({"confirm": False}, 422),
    ]:
        call(t, url, "PUT", status, **{**draft, **edits})
    after = call(t, url, "PUT", **draft)
    assert after["version"] == row["version"] + 1 and after["reviewed"]
    call(t, url, "PUT", 409, **draft)
    prior = call(t, "briefs", cutoff=t.now)["news"][0]
    assert prior["state"] == "corrected" and not prior["excerpt"] and not prior["url"]
    assert len(call(t, "briefs")["news"]) == 1


def test_different_reports_share_only_same_article_and_delete_follows_last_original(t):
    deliver(t.folder / "每日资讯.md", A, B)
    deliver(t.folder / "每日新闻.md", A, E)
    src = grant(t, "grok_folder", t.folder)
    sync(t, src)
    assert call(t, "briefs")["news_total"] == 3
    first = call(t, "news", q="字幕")["groups"][0]
    common = next(row for row in first["evidence"] if row["kind"] == "announcement")
    assert len(common["origin_ids"]) == 2
    t.now = NINE + 180 * MINUTE
    assert t.state.scheduler.publish() == 1
    bind = {"article_version": common["version"], "confirm": True, "version": 0, "project_id": None}
    call(t, "bookmarks/" + common["id"], "PUT", **bind)
    for count, key in enumerate(common["origin_ids"]):
        entry = call(t, "library/" + key)
        call(t, "library/" + key, "DELETE", **consent(entry))
        assert call(t, "bookmarks")["total"] == 1 - count
    assert not call(t, "news")["groups"]
    assert all(
        row["state"] == "withdrawn" and not row["url"]
        for row in call(t, "briefs", cutoff=t.now)["news"]
    )
    deliver(t.folder / "每日资讯.md", A, B)
    assert sync(t, src)["removed"] == 1
    assert call(t, "news")["total"] == 0


def test_remove_story_stops_its_return_across_imports(t):
    src = accept(t, A, B)
    mark = call(t, "news")["groups"][0]["evidence"][0]
    call(t, "news/" + mark["id"], "DELETE", 422, version=mark["version"])
    call(t, "news/" + mark["id"], "DELETE", **consent(mark))
    deliver(t.folder / "daily.md", A, B, C)
    sync(t, src)
    rows = call(t, "news")["groups"][0]["evidence"]
    assert len(rows) == 2 and mark["url"] not in [row["url"] for row in rows]
    assert call(t, "library")["total"] == 1
    call(t, "news/" + mark["id"], status=404)


def test_multiple_pages_of_feedback_keep_official_test_and_all_refs(t):
    accept(t, A, B, *[f"- 【网评】弦音 2.0｜体验场景 {n}｜https://post.example/{n}" for n in range(27)])
    start = call(t, "news")["groups"][0]
    assert start["total"] == 29 and {"announcement", "benchmark", "feedback"} == {
        x["kind"] for x in start["evidence"]
    }
    next_page = call(t, "news/" + start["evidence"][0]["id"], offset=16)
    assert len({r["id"] for r in start["evidence"] + next_page["evidence"]}) == 29
    pages = [call(t, "briefs", news_offset=i) for i in (0, 12, 24)]
    assert {p["news_total"] for p in pages} == {29}
    assert len({r["url"] for page in pages for r in page["news"]}) == 29


@pytest.mark.parametrize(
    ("term", "key"),
    [
        ("怎么评估一个 AI 功能是否值得上线", "launch"),
        ("用户访谈", "interview"),
        ("需求判断", "needs"),
        ("竞品分析", "competitor"),
        ("模型选型", "selection"),
        ("上线复盘", "retro"),
        ("产品指标", "metrics"),
        ("机会树", "opportunity"),
    ],
)
def test_method_can_be_used_from_a_task(t, term, key):
    result = call(t, "methods", q=term)["items"][0]
    assert result["key"] == key
    assert len(result["steps"]) >= 3 and all(
        result[k] for k in ("source", "template", "applies", "example", "limit")
    )
    assert result["url"].startswith("https://") and "\\n" not in result["template"]
    assert not call(t, "bookmarks")["total"]


def test_method_no_guess_and_links_only_after_consent(t):
    assert len(call(t, "methods")["items"]) == 8
    none = call(t, "methods", q="应该给花盆浇多少水")
    assert not none["items"] and "暂无" in none["note"]
    candidate = project(t, follow=False)
    followed = project(t, "字幕")
    path = "bookmarks/launch"
    data = {"confirm": True, "version": 0, "project_id": followed["id"]}
    call(t, path, "PUT", 409, **{**data, "project_id": candidate["id"]})
    call(t, path, "PUT", 422, **{**data, "confirm": 1})
    result = call(t, path, "PUT", **data)
    assert result["project_name"] == "字幕" and result["method"]["saved_version"] == 1
    call(t, path, "PUT", 409, **data)
    assert call(t, "bookmarks", project_id=followed["id"], q="值得上线")["total"] == 1
    assert not call(t, "bookmarks", project_id=candidate["id"])["items"]
    changed = call(t, path, "PUT", **consent(result), project_id=None)
    assert changed["project_id"] is None
    call(t, path, "DELETE", **consent(changed))
    assert call(t, "methods", q="值得上线")["items"][0]["saved_version"] == 0
    assert call(t, "projects/" + candidate["id"])["state"] == "candidate"


def test_article_can_become_local_method_with_personal_example_only(t):
    accept(t, A, F)
    practice = call(t, "news", channel="practice")["groups"][0]["evidence"][0]
    data = dict(confirm=True, version=0, project_id=None, article_version=1)
    draft = dict(
        title="用一组字幕任务盲比",
        applies="可提供同一任务",
        limit="输入不一致时暂停",
        steps=["选样本", "去掉工具名再打分"],
        example="本地测试用例",
        template="任务｜\\n样本｜\\n结果｜",
    )
    with_note = call(t, "bookmarks/" + practice["id"], "PUT", recipe=draft, **data)
    assert with_note["kind"] == "recipe" and with_note["method"]["url"] == practice["url"]
    assert call(t, "methods", q="盲比")["items"][0]["example"] == "本地测试用例"
    assert "本地测试用例" not in str(call(t, "briefs"))
    assert call(t, "bookmarks", q="盲比")["total"] == 1
    other = call(t, "news", channel="official")["groups"][0]["evidence"][0]
    call(t, "bookmarks/" + other["id"], "PUT", 422, recipe=draft, **data)
    call(t, "bookmarks/" + practice["id"], "DELETE", **consent(with_note))
    assert not call(t, "methods", q="盲比")["items"]


def test_concept_lookup_uses_only_existing_qa_and_does_not_change_preferences(t):
    rows = [
        user_message("什么是 RAG？"),
        answer_message("RAG 把检索结果作为生成时的参考资料。"),
        user_message("何为复利？", "T2"),
        answer_message("本金与累计利息一起计息。", "T2"),
        user_message("什么是贝叶斯定理？", "T3"),
    ]
    src = grant(t, "orca_export", write_export(t.folder / "research.json", rows))
    sync(t, src)
    for q, expect in [("RAG 是什么", "生成时"), ("what is RAG?", "生成时"), ("什么是复利", "本金")]:
        result = call(t, "library", q=q)
        assert result["total"] == 1 and expect in result["items"][0]["excerpt"]
        assert result["items"][0]["sources"][0]["source"] == "orca"
    assert call(t, "library", q="贝叶斯定理")["items"][0]["missing"]
    assert call(t, "preferences")["state"] == "empty" and call(t, "library")["total"] == 3


def test_orca_progress_file_uses_current_section_and_requires_approval(t):
    path = t.folder / "项目状态.md"
    path.write_text(
        "# Orca 项目状态\n## 当前阶段\n- 阶段：原型核对\n- 下一步：检查字幕\n- 截止日：2026-12-25\n## 阶段历史\n- 截止日：2026-12-21\n- 下一步：已过时"
    )
    p = project(t, "字幕", due="2026-12-24")
    source = grant(t, "progress_file", path, p["id"])
    sync(t, source)
    result = call(t, "projects/" + p["id"])
    assert result["due"] == "2026-12-24" and result["pending"] == 1
    assert result["changes"][0]["fields"] == {
        "stage": "原型核对",
        "next_step": "检查字幕",
        "due": "2026-12-25",
    }


def test_owner_isolation(t):
    accept(t, B)
    story = call(t, "news")["groups"][0]["evidence"][0]
    p = project(t)
    call(t, "bookmarks/launch", "PUT", confirm=True, version=0, project_id=p["id"])
    call(t, "preferences", "PUT", confirm=True, version=0, prefer=["读书"])
    with writing(t.state.db) as db:
        assert not news.page(db, "other").total
        assert not methods.saved(db, "other", "", None, 0).total
        assert all(not m.saved_version for m in methods.methods(db, "other", "").items)
        assert not preferences.current(db, "other").prefer
        with pytest.raises(AppError):
            methods.save(
                db,
                "other",
                story["id"],
                Save(confirm=True, version=0, project_id=None, article_version=1),
                NINE,
            )
        with pytest.raises(AppError):
            methods.save(db, "other", "launch", Save(confirm=True, version=0, project_id=p["id"]), NINE)
        assert db.scalar(select(Project)).owner_id == OWNER
        assert db.scalar(select(Bookmark)).owner_id == OWNER
        assert db.scalar(select(Article)).owner_id == OWNER
        assert db.scalar(select(Entry)).owner_id == OWNER
        assert db.scalar(select(Preference)).owner_id == OWNER
        assert "读书" not in str([(r.action, r.result, r.job_id) for r in db.scalars(select(Audit))])


def test_automatic_replacement_does_not_erase_personal_notes_or_republish_stale_excerpt(t):
    src = accept(t, F)
    practice = call(t, "news")["groups"][0]["evidence"][0]
    draft = dict(
        title="盲评复核",
        applies="同一任务",
        limit="不同输入不比较",
        steps=["取样", "打分"],
        example="个人用例",
        template="任务、样本、结果、结论",
    )
    call(
        t,
        "bookmarks/" + practice["id"],
        "PUT",
        recipe=draft,
        confirm=True,
        version=0,
        project_id=None,
        article_version=1,
    )
    t.now = NINE + 180 * MINUTE
    assert t.state.scheduler.publish() == 1
    deliver(t.folder / "daily.md", E, at=t.now)
    assert sync(t, src)["updated"] == 1
    assert len(call(t, "news")["groups"]) == 1
    call(t, "news/" + practice["id"], status=409)
    item = call(t, "bookmarks")["items"][0]
    assert item["evidence"]["archived"] and item["method"]["example"] == "个人用例"
    assert call(t, "methods", q="盲评复核")["items"][0]["template"] == draft["template"]
    assert call(t, "briefs", cutoff=t.now)["news"][0]["state"] == "corrected"
    assert [r["topic"] for r in call(t, "briefs")["news"]] == ["弦音-2.1"]
    deliver(t.folder / "daily.md", E, F, at=t.now + MINUTE)
    t.now += MINUTE
    sync(t, src)
    assert not call(t, "bookmarks")["items"][0]["evidence"]["archived"]
    original = call(t, "library/" + practice["origin_ids"][0])
    call(t, "library/" + original["id"], "DELETE", **consent(original))
    assert call(t, "bookmarks")["total"] == 0


def test_orca_current_section_cannot_bypass_project_name(t):
    path = t.folder / "项目状态.md"
    path.write_text(
        "# 项目状态\n- 项目名称：另一个项目\n## 当前阶段\n- 下一步：核对排期\n## 历史\n- 项目名称：字幕"
    )
    item = project(t, "字幕")
    src = grant(t, "progress_file", path, item["id"])
    assert sync(t, src, "failed")["issues"] == ["wrong_project"]
    assert not call(t, "projects/" + item["id"])["pending"]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Grok 4.2", "Grok-4.2"),
        ("ChatGPT 5.2", "ChatGPT-5.2"),
        ("Orca 2.1", "Orca-2.1"),
        ("Kimi K2.1", "Kimi-k2.1"),
        ("GLM-4.7", "GLM-4.7"),
        ("豆包 1.6", "豆包-1.6"),
        ("MiniMax M2.0", "MiniMax-m2.0"),
    ],
)
def test_additional_products_keep_separate_versions(source, expected):
    assert news.topics(source) == {expected}


def test_exact_version_query_avoids_variants_and_similar_prefixes(t):
    accept(t, A, A.replace("2.0", "2.01"), A.replace("2.0", "2.0 pro"), A.replace("2.0", "2.0 mini"))
    assert call(t, "news", q="弦音")["total"] == 4
    for suffix in ("2.0", "2.01", "2.0 pro", "2.0 mini"):
        matches = call(t, "news", q="弦音 " + suffix)
        assert matches["total"] == 1 and suffix in matches["groups"][0]["evidence"][0]["title"]


def test_mixed_version_comparison_cannot_be_attached_to_one_version(t):
    accept(t, B.replace("2.0", "2.0 vs 2.1"))
    row = call(t, "news")["groups"][0]["evidence"][0]
    assert row["kind"] == "lead"
    call(
        t,
        "news/" + row["id"] + "/evidence",
        "PUT",
        422,
        **consent(row),
        kind="benchmark",
        topic="弦音 2.0",
        facts={"task": "录音", "result": "220 毫秒"},
    )
