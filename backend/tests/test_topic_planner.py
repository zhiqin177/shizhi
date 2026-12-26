"""Synthetic snapshots only. No application initialization or filesystem fixtures."""

import copy
import json
import unittest

from app.schemas.library import Detail
from app.schemas.retrieval import Hit
from app.schemas.workspace import WorkspaceCard
from app.services.topic_planner import plan_topics, search_terms


def card(key="p", version=1, **changes):
    return {
        "id": key,
        "version": version,
        "name": "同名",
        "mode": "current",
        "status": "active",
        "facts": {
            "conflicts": [],
            "progress": {"risk": "人脸识别", "due": "2026-01-01"},
        },
        "activity": {"runners": [{"sessions": 9, "direct": 6}]},
        "pending": [],
        "saved": {
            "stage": "原型",
            "next_step": "研究检索召回",
            "due": None,
            "risk": "",
        },
        **changes,
    }


def material(doc="d", quote="检索召回实测", version=1, kind="original"):
    start = len("段首😃")
    return {
        "hit": {
            "id": doc,
            "version": version,
            "edition_id": "e",
            "quote": quote,
            "start": start,
            "end": start + len(quote),
            "kind": "result",
            "match": "both",
            "title": "标题不算正文",
            "evidence": {
                "id": doc,
                "version": version,
                "edition_id": None,
                "body": {"edition_id": "e", "kind": kind},
                "sources": [{"relation": "supports", "locator": "不应透传"}],
            },
        },
        "current": {
            "id": doc,
            "version": version,
            "body": "段首😃" + quote + "结尾",
            "missing": "",
        },
    }


def plan(*rows, **changes):
    return plan_topics(
        {
            "schema": "topics.v1",
            "today": "2026-12-26",
            "projects": list(rows),
            "materials": [],
            "breakthroughs": [],
            **changes,
        }
    )


def topic(*docs):
    return plan(card(), materials=list(docs))["projects"][0]["topics"][0]


def release(key="event", status="unverified", version="2.1"):
    return {"id": key, "version": version, "title": "弦音", "status": status}


class ProjectTests(unittest.TestCase):
    def test_duplicate_sessions_and_same_name_different_products(self):
        p = card()
        rows = plan(p, card("q"), card(activity={}))["projects"]
        self.assertEqual([r["id"] for r in rows], ["p", "q"])
        self.assertEqual(rows[0]["topics"][0]["key"], "retrieval")
        self.assertEqual(len(rows[0]["topics"]), 1)

    def test_completed_or_unselected_even_with_activity(self):
        for phase in ("candidate", "paused", "completed", "hidden"):
            self.assertEqual(plan(card(status=phase))["projects"], [])
        self.assertEqual(plan(card(mode="example"))["projects"], [])
        done = card(version=3, status="completed")
        self.assertEqual(plan(done, card())["projects"], [])
        self.assertEqual(plan(card(), done)["projects"], [])

    def test_split_snapshot_never_chooses_active(self):
        for other in (card(status="completed"), card(saved={"stage": "知识库"})):
            result = plan(card(), other)
            self.assertEqual(result["projects"], [])
            self.assertTrue(result["review"])

    def test_only_saved_no_candidate_text_or_implicit_due(self):
        row = card(pending=[{"field": "risk", "proposed": "识别图片"}])
        answer = plan(row)
        self.assertEqual(answer["projects"][0]["review_fields"], ["risk"])
        self.assertEqual(answer["projects"][0]["urgency"], "undated")
        self.assertIsNone(answer["projects"][0]["due"])
        text = json.dumps(answer, ensure_ascii=False)
        for token in ("识别图片", "人脸识别", "2026-01-01"):
            self.assertNotIn(token, text)
        self.assertEqual(plan(card(saved={}))["projects"][0]["topics"], [])

    def test_conflicts_excluded_while_unrelated_facts_still_usable(self):
        p = card(
            saved={"risk": "OCR 效果差", "next_step": "检索召回", "due": "2026-12-24"},
            facts={"conflicts": ["next_step", "due"]},
        )
        row = plan(p)["projects"][0]
        self.assertEqual(set(row["review_fields"]), {"next_step", "due"})
        self.assertIsNone(row["due"])
        self.assertEqual([t["key"] for t in row["topics"]], ["vision"])
        self.assertNotIn("next_step", row["topics"][0]["fields"])

    def test_ambiguous_source_requires_review(self):
        self.assertTrue(plan(card(error="conflict"))["review"])
        self.assertFalse(plan(card(error="unavailable"))["projects"])

    def test_portfolio_milestones_and_explicit_resume(self):
        mark = {"area": "a", "group": None, "resumed_at": None, "status": "settled"}
        portfolio = {
            "selected": [{"id": "a", "group": "g"}],
            "unavailable": [],
            "milestones": [mark],
        }
        options = {"portfolio": portfolio, "area_by_project": {"p": "a"}}
        self.assertFalse(plan(card(), **options)["projects"])
        mark.update(area="elsewhere", group="g", status="finished")
        self.assertFalse(plan(card(), **options)["projects"])
        mark.update(resumed_at=17)
        self.assertEqual(len(plan(card(), **options)["projects"]), 1)
        portfolio["unavailable"] = ["a"]
        self.assertFalse(plan(card(), **options)["projects"])
        portfolio["unavailable"] = []
        self.assertFalse(plan(card(), portfolio=portfolio)["projects"])

    def test_due_priority_reproducible_and_no_fake_dates(self):
        def dated(key, due):
            return card(key, saved={"next_step": "召回", "due": due})

        rows = [
            dated("b", "2026-12-26"),
            dated("a", "2026-12-25"),
            dated("d", "2027-01-15"),
            dated("c", "2026-12-27"),
            dated("e", None),
        ]
        result = plan(*rows)
        self.assertEqual(result, plan(*reversed(rows)))
        self.assertEqual(
            [p["urgency"] for p in result["projects"]],
            ["overdue", "today", "upcoming", "later", "undated"],
        )
        self.assertTrue(plan(dated("x", "2026-02-29"))["review"])

    def test_depth_reason_and_concrete_evidence_requests(self):
        def one(**saved):
            return plan(card(saved={"next_step": "研究召回", **saved}))["projects"][0]["topics"][0]

        early = one(stage="调研")
        launch = one(stage="上线验收")
        risk = one(risk="检索跑偏")
        self.assertNotEqual(early["depth"], launch["depth"])
        self.assertNotEqual(early["depth"], risk["depth"])
        self.assertIn("risk", risk["fields"])
        self.assertIn("stage", launch["fields"])
        self.assertGreater(len(launch["missing"]), len(early["missing"]))
        self.assertTrue(
            all(t["reason"] and t["question"] and t["technology"] for t in (early, launch, risk))
        )

    def test_multiple_topics_prioritise_risk_and_negative_scope(self):
        p = card(saved={"next_step": "不做 OCR，调研检索与 Agent", "risk": "外发越权"})
        subjects = plan(p)["projects"][0]["topics"]
        self.assertEqual(subjects[0]["key"], "privacy")
        self.assertEqual({s["key"] for s in subjects}, {"privacy", "retrieval", "agent"})
        for words in ("agentic", "storage", "不做 OCR", "暂停检索", "文档排版"):
            self.assertFalse(plan(card(saved={"next_step": words}))["projects"][0]["topics"])

    def test_negative_and_positive_clauses_keep_their_own_scope(self):
        for words in (
            "不要做图像识别，验证检索",
            "不需要图像识别，验证检索",
            "暂不做图像识别但需要验证检索",
            "不必做 OCR 但是必须验证检索",
            "不打算接入 OCR 而是核对检索",
            "验证检索并且不做图像识别",
            "不要漏掉检索",
            "不要忽略检索",
            "不要取消检索",
            "验证不需要联网的检索",
            "不需要图像识别并验证检索",
            "暂不做图像识别同时验证检索",
            "验证检索并排除图像识别",
        ):
            with self.subTest(words=words):
                topics = plan(card(saved={"next_step": words}))["projects"][0]["topics"]
                self.assertEqual([item["key"] for item in topics], ["retrieval"])
        both = card(saved={"next_step": "不但要检查检索还要比较 OCR"})
        self.assertEqual(
            {item["key"] for item in plan(both)["projects"][0]["topics"]},
            {"retrieval", "vision"},
        )

    def test_exclusion_still_covers_lists_but_not_constraints_or_other_fields(self):
        for words in ("不用做检索和图像识别", "不需要检索与 OCR", "不需要联网的检索暂缓"):
            with self.subTest(words=words):
                self.assertFalse(plan(card(saved={"next_step": words}))["projects"][0]["topics"])
        project = card(saved={"next_step": "检查无需联网的 OCR", "risk": "不能排除越权"})
        self.assertEqual(
            {item["key"] for item in plan(project)["projects"][0]["topics"]},
            {"privacy", "vision"},
        )


class EvidenceTests(unittest.TestCase):
    def test_current_exact_quote_deduplicated_and_minimised(self):
        doc = material()
        before = copy.deepcopy(doc)
        result = topic(doc, doc)
        self.assertEqual(len(result["materials"]), 1)
        ref = result["materials"][0]
        self.assertEqual(ref["quote"], doc["current"]["body"][ref["start"] : ref["end"]])
        self.assertEqual(ref["edition_id"], "e")
        self.assertEqual(ref["version"], 1)
        self.assertEqual(ref["id"], "d")
        self.assertLess(len(result["missing"]), len(topic()["missing"]))
        self.assertTrue(result["missing"])
        self.assertEqual(doc, before)
        for private in ("不应透传", "段首", "结尾"):
            self.assertNotIn(private, json.dumps(result, ensure_ascii=False))

    def test_old_edition_and_stale_result_do_not_prove_current_version(self):
        for mutation in (
            lambda hit: hit["evidence"].update(edition_id="e"),
            lambda hit: hit["evidence"]["body"].update(edition_id="wrong"),
            lambda hit: hit["evidence"].update(id="elsewhere"),
            lambda hit: hit["evidence"].update(version=True),
            lambda hit: hit.update(version=2),
            lambda hit: hit.update(start=-1),
            lambda hit: hit.update(start=True),
            lambda hit: hit.update(end=100),
            lambda hit: hit["evidence"].update(sources=[{"relation": "historical"}]),
            lambda hit: hit["evidence"]["body"].update(kind="unknown"),
        ):
            doc = material()
            mutation(doc["hit"])
            self.assertFalse(topic(doc)["materials"], doc)

    def test_ambiguous_current_edition_and_withdrawn_material(self):
        doc = material()
        for fields in (
            {"body": "改后正文"},
            {"missing": "缺答"},
            {"deleted": True},
            {"removed": True},
            {"withdrawn": True},
            {"id": "foreign"},
        ):
            changed = copy.deepcopy(doc)
            changed["current"].update(fields)
            self.assertFalse(topic(changed)["materials"])
        newer = material(version=2, quote="已改为其他结论")
        self.assertFalse(topic(doc, newer)["materials"])
        self.assertFalse(topic(newer, doc)["materials"])

    def test_plan_unanswered_and_related_are_not_results(self):
        for attrs in (
            {"kind": "plan"},
            {"kind": "missing"},
            {"kind": "discussion"},
            {"match": "related"},
            {"match": "locator"},
        ):
            doc = material()
            doc["hit"].update(attrs)
            self.assertFalse(topic(doc)["materials"])
        doc = material(quote="另一领域")
        doc["hit"]["title"] = "检索召回"
        self.assertFalse(topic(doc)["materials"])

    def test_duplicate_current_body_divergence_and_stale_removal(self):
        doc = material()
        for changes in (
            {"body": "新正文"},
            {"removed": True},
            {"missing": "ambiguous"},
        ):
            other = copy.deepcopy(doc)
            other["current"].update(changes)
            self.assertFalse(topic(doc, other)["materials"])
            self.assertFalse(topic(other, doc)["materials"])

    def test_technical_version_is_separate_from_document_revision(self):
        p = card(saved={"next_step": "验证检索 v2.1"})
        docs = [
            material("other", "检索 v2.0"),
            material("match", "检索版本 2.1"),
            material("unspecified", "检索未说明版本"),
        ]
        refs = plan(p, materials=docs)["projects"][0]["topics"][0]["materials"]
        self.assertEqual([r["id"] for r in refs], ["match"])
        p["saved"]["next_step"] = "把检索压到 0.5 秒"
        self.assertTrue(plan(p, materials=docs)["projects"][0]["topics"][0]["materials"])

    def test_owner_revision_cannot_replace_original_source(self):
        doc = material(kind="manual")
        doc["hit"]["evidence"]["sources"] = []
        matched = topic(doc)
        self.assertEqual(matched["materials"][0]["kind"], "manual")
        self.assertEqual(matched["missing"], topic()["missing"])


class FrontierTests(unittest.TestCase):
    def test_unrelated_breakthroughs_retained_without_projects_or_daily_cap(self):
        rows = [release(str(i)) for i in range(8)]
        result = plan(card(status="completed"), breakthroughs=rows + rows)
        self.assertEqual(len(result["breakthroughs"]), 8)
        self.assertTrue(all("未核实" in row["label"] for row in result["breakthroughs"]))

    def test_versions_not_merged_and_withdrawals_not_revived(self):
        result = plan(
            breakthroughs=[
                release(status="supported"),
                release(status="withdrawn"),
                release(version="2.2", status="refuted"),
                release(version="2.3", status="announced"),
            ]
        )
        self.assertEqual({r["version"] for r in result["breakthroughs"]}, {"2.2", "2.3"})
        self.assertEqual({r["status"] for r in result["breakthroughs"]}, {"refuted", "announced"})

    def test_mixed_claims_show_pending_instead_of_supported(self):
        rows = [release(status="supported"), release(status="unverified")]
        self.assertEqual(plan(breakthroughs=rows)["breakthroughs"][0]["status"], "pending")
        self.assertEqual(plan(breakthroughs=rows), plan(breakthroughs=list(reversed(rows))))

    def test_contract_and_row_errors_disclose_no_payload(self):
        for value in (
            {},
            {"schema": "topics.v2"},
            None,
            {"schema": "topics.v1", "today": "坏输入"},
        ):
            self.assertEqual(set(plan_topics(value)["error"]), {"code", "message"})
        result = plan(card(), None, {"id": "坏输入"}, breakthroughs=[release()], materials=[None])
        self.assertEqual(len(result["projects"]), 1)
        self.assertEqual(len(result["breakthroughs"]), 1)
        self.assertTrue(result["review"])
        self.assertNotIn("坏输入", json.dumps(result, ensure_ascii=False))


class ReaderContractTests(unittest.TestCase):
    def test_workspace_card_hit_and_current_detail(self):
        project = WorkspaceCard.model_validate(
            card(
                "a" * 32,
                2,
                observed_at=13,
                facts={"progress": {"stage": "视觉识别"}, "clock": 6},
                activity={"runners": [{"engine": "虚构执行器", "sessions": 3, "direct": 1}]},
                dismissed=[],
                history=[],
            )
        )
        data = material(doc="b" * 32)
        hit = data["hit"]
        hit.update(edition_id="c" * 32, folded_ids=[])
        hit["evidence"].update(
            title={"kind": "original", "edition_id": hit["edition_id"]},
            body={"kind": "original", "edition_id": hit["edition_id"]},
            sources=[
                {
                    "source": "reports",
                    "observed_at": 1,
                    "size": 20,
                    "locator": "虚构位置",
                    "relation": "supports",
                }
            ],
        )
        match = Hit.model_validate(hit)
        detail = Detail.model_validate(
            {
                **data["current"],
                "category": "investigation",
                "title": "虚构报告",
                "excerpt": "原文节选",
                "tags": [],
                "favorite": False,
                "corrected": False,
                "published_at": 1,
                "updated_at": 1,
                "created_at": 1,
                "sources": [],
                "project_ids": [project.id],
                "group_id": None,
                "related": [],
                "versions": [],
            }
        )
        response = plan_topics(
            {
                "schema": "topics.v1",
                "today": "2026-12-26",
                "projects": [project.model_dump(mode="json")],
                "materials": [
                    {
                        "hit": match.model_dump(mode="json"),
                        "current": detail.model_dump(mode="json"),
                    }
                ],
            }
        )
        self.assertEqual(response["review"], [])
        topics = response["projects"][0]["topics"]
        self.assertEqual([t["key"] for t in topics], ["retrieval"])
        self.assertEqual(topics[0]["materials"][0]["quote"], hit["quote"])


class BoundedLookupTests(unittest.TestCase):
    def test_topic_terms_are_literal_and_recognized(self):
        keys = ("retrieval", "vision", "privacy", "agent", "capacity", "ingest", "model", "discovery")
        for key in keys:
            terms = search_terms(key)
            self.assertIsInstance(terms, tuple)
            self.assertTrue(terms)
            self.assertEqual(len(set(terms)), len(terms))
            for term in terms:
                self.assertTrue(term.isalnum())
                self.assertLessEqual(len(term), 140)
                topics = plan(card(saved={"next_step": term.lower()}))["projects"][0]["topics"]
                self.assertIn(key, {row["key"] for row in topics})
        self.assertEqual(search_terms("retrieval")[:3], ("检索", "召回", "重排"))
        for unknown in ("", "RAG", "retrieval|vision", "任意项目文字"):
            self.assertEqual(search_terms(unknown), ())

    def test_only_the_project_linked_to_the_result_can_use_it(self):
        left, right = card("p"), card("q")
        doc = material()
        doc["current"]["project_ids"] = ["p"]
        response = plan(left, right, materials=[doc])
        self.assertEqual(response, plan(right, left, materials=[doc]))
        p, q = [c["topics"][0] for c in response["projects"]]
        self.assertEqual(p["materials"][0]["id"], "d")
        self.assertNotIn("project_ids", p["materials"][0])
        self.assertEqual(q["materials"], [])
        self.assertEqual(q["missing"], topic()["missing"])
        doc["current"]["project_ids"] = ["q", "p"]
        both = plan(left, right, materials=[doc])
        self.assertTrue(all(c["topics"][0]["materials"] for c in both["projects"]))

    def test_empty_malformed_and_foreign_links_rejected(self):
        for links in ([], {}, None, "p", ["p", None], ["other"]):
            doc = material()
            doc["current"]["project_ids"] = links
            self.assertFalse(topic(doc)["materials"])
        for status in ("active", "completed", "candidate"):
            response = plan(card(), card("q", status=status), materials=[material()])
            self.assertTrue(all(not c["topics"][0]["materials"] for c in response["projects"]))

    def test_newer_unlinked_revision_cannot_fall_back_to_old_link(self):
        old, newer = material(version=1), material(version=2)
        old["current"]["project_ids"] = ["p"]
        newer["current"]["project_ids"] = []
        self.assertFalse(topic(old, newer)["materials"])
        self.assertFalse(topic(newer, old)["materials"])

    def test_same_revision_different_link_or_edition_fails_closed(self):
        doc = material()
        doc["current"]["project_ids"] = ["p"]
        relinked = copy.deepcopy(doc)
        relinked["current"]["project_ids"] = ["q"]
        revised = copy.deepcopy(doc)
        revised["hit"]["edition_id"] = "different"
        revised["hit"]["evidence"]["body"]["edition_id"] = "different"
        for changed in (relinked, revised):
            self.assertFalse(topic(doc, changed)["materials"])
            self.assertFalse(topic(changed, doc)["materials"])
