"""Effective text and evidence are distinct from the collection history."""

from types import SimpleNamespace

import pytest
from library_support import (
    answer_message,
    call,
    consent,
    grant,
    project,
    sync,
    upload,
    user_message,
    write_export,
)
from sqlalchemy import event, select
from test_library import sync_report
from test_long_prompt_revision import write as write_prompt
from test_report_identity import as_legacy_import
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Entry, Origin
from app.repositories import database
from app.repositories.owned import writing
from app.services import library

FIRST = "晨塔.md"
SECOND = "海湾.md"
A = "# 云杉试验\n旧雪松。"
B = "# 云杉试验\n新石英。"
C = "本人青瓷。"


def evidence(user, item, **params):
    return call(user, f"library/{item['id']}/evidence", **params)


def relations(result):
    return {s["locator"]: s["relation"] for s in result["sources"]}


def read_fields(user, result):
    path = "library/" + result["id"] + "/versions/"
    return {name: call(user, path + result[name]["edition_id"])[name] for name in ("title", "body")}


@pytest.mark.parametrize("first", ["manual", "reports", "same_inbox"])
def test_origin_kind_and_all_locator_terms_share_one_witness(user, tmp_path, first):
    box = tmp_path / "inbox"
    box.mkdir()
    src = grant(user, "reports", box)
    primary = "reports" if first == "same_inbox" else first
    secondary = "manual" if first == "reports" else "reports"

    def put(kind, name, stamp, body, action):
        if kind == "reports":
            sync_report(user, src, box / name, stamp, body, action)
        else:
            assert upload(user, name, body)["action"] == action

    def count(q, source=None):
        return call(user, "library", q=q, **({"source": source} if source else {}))["total"]

    put(primary, FIRST, 2, A, "added")
    put(secondary, SECOND, 3, A, "duplicates")
    assert count("晨塔", primary) == count("海湾 旧雪松", secondary) == 1
    if primary != secondary:
        assert count("海湾", primary) == count("晨塔", secondary) == 0
    assert count("晨塔 海湾") == 0
    put(primary, FIRST, 4, B, "updated")
    assert count("新石英 晨塔", primary) == 1
    assert count("海湾 新石英") == count("海湾", secondary) == count("旧雪松") == 0
    if primary != secondary:
        assert count("新石英", secondary) == count("", secondary) == 0
    (item,) = call(user, "library")["items"]
    assert len(item["sources"]) == 2 and all("relation" not in t for t in item["sources"])
    assert relations(evidence(user, item)) == {FIRST: "supports", SECOND: "historical"}
    put(secondary, SECOND, 8, A, "duplicates")
    if secondary == "reports":
        put(secondary, SECOND, 6, "迟到修订", "ignored")
    assert count("海湾 新石英") == 0
    put(secondary, SECOND, 9, B, "duplicates")
    assert count("海湾 新石英", secondary) == 1
    assert set(relations(evidence(user, item)).values()) == {"supports"}
    put(secondary, SECOND, 10, "独立修订", "added")
    assert relations(evidence(user, item)) == {FIRST: "supports"}
    assert count("海湾 新石英") == 0 and count("海湾 独立修订") == 1


def test_local_navigation_needs_one_current_original_and_shared_body_terms(user, tmp_path):
    raw = "# 云杉试验\n共有词 新石英。"
    old = "# 云杉试验\n共有词 旧雪松。"
    upload(user, FIRST, old)
    box = tmp_path / "inbox"
    box.mkdir()
    source = grant(user, "reports", box)
    sync_report(user, source, box / SECOND, 2, old, "duplicates")
    updated = upload(user, FIRST, raw)["entry"]
    route = "library/" + updated["id"]
    edited = call(
        user,
        route,
        "PATCH",
        **consent(updated),
        title="私改标题",
        body="共有词 本人青瓷。",
        tags=["水系"],
    )

    def matches(q, **kwargs):
        return call(user, "library", q=q, **kwargs)["total"]

    assert matches("水系 共有词 私改标题 晨塔.md") == 1
    assert matches("晨塔.md 共有词", source="manual") == 0
    assert matches("水系 共有词 海湾.md") == 0
    assert matches("本人青瓷 晨塔.md") == matches("新石英 晨塔.md") == 0
    assert matches("晨塔.md 海湾.md") == 0
    assert matches("本人青瓷") == 1
    assert "supports" not in relations(evidence(user, edited)).values()
    restored = call(user, route, "PATCH", **consent(edited), body=old)
    assert matches("海湾.md 旧雪松", source="reports") == 1
    assert matches("晨塔.md 旧雪松") == matches("晨塔.md 新石英") == 0
    assert matches("共有词 晨塔.md", source="manual") == 0
    assert relations(evidence(user, restored)) == {FIRST: "historical", SECOND: "supports"}


def test_weak_keys_cannot_supply_a_filename_for_edited_text(user):
    item = upload(user, FIRST, "共有词 5 mW")["entry"]
    as_legacy_import(user, item["id"])
    call(user, "library/" + item["id"], "PATCH", **consent(item), body="共有词 5 MW")
    assert not call(user, "library", q="共有词 晨塔.md")["total"]


def test_limit_query_combines_one_locator_with_sixty_nine_shared_terms(user):
    words = " ".join(chr(0x5000 + i) for i in range(69))
    item = upload(user, "海湾.md", "# 云杉\n" + words)["entry"]
    query = words + " 海湾"
    assert len(query) == 140
    assert call(user, "library", q=query, source="manual")["total"] == 1
    call(user, "library/" + item["id"], "PATCH", **consent(item), body=words + " 增补")
    assert call(user, "library", q=query)["total"] == 1
    assert not call(user, "library", q=query, source="manual")["total"]
    assert not call(user, "library", q=words + " 错词")["total"]


def test_stale_copies_do_not_multiply_full_text_checks(paths, tmp_path, monkeypatch):
    # Count exact checks on the real SQL function rather than asserting wall time.
    original = database.report_digest
    checks = 0

    def count(text):
        nonlocal checks
        checks += 1
        return original(text)

    monkeypatch.setattr(database, "report_digest", count)
    with offline(paths) as user:
        box = tmp_path / "copies"
        box.mkdir()
        source = grant(user, "reports", box)
        old = "重复内容。" * 500 + "旧版。"
        upload(user, FIRST, old)
        for i in range(24):
            (box / f"副本{i}.md").write_text(old)
        assert sync(user, source)["duplicates"] == 24
        item = upload(user, FIRST, "原文。" * 500 + "新版。")["entry"]
        route = "library/" + item["id"]
        checks = 0
        assert not call(user, "library", source="reports", q="新版")["total"]
        assert checks == 0
        corrected = call(user, route, "PATCH", **consent(item), body="另写。" * 500 + "私人。")
        for query in (dict(source="reports", q="私人"), dict(q="副本 私人")):
            checks = 0
            assert not call(user, "library", **query)["total"]
            # At most one membership probe per query for count and for page.
            assert checks <= 2
        call(user, route, "PATCH", **consent(corrected), body=old)
        checks = 0
        assert call(user, "library", source="reports", q="旧版")["total"] == 1
        assert 0 < checks <= 2


def test_filter_before_group_count_and_page(user, tmp_path):
    box = tmp_path / "input"
    box.mkdir()
    source = grant(user, "reports", box)
    upload(user, FIRST, A)
    sync_report(user, source, box / SECOND, 1, A, "duplicates")
    valid = box / "蓝桥.md"
    sync_report(user, source, valid, 2, "新石英 合规副本", "added")
    (good,) = call(user, "library", q="蓝桥")["items"]
    invalid = upload(user, FIRST, B)["entry"]
    query = dict(source="reports", q="新石英", limit=1)
    page = call(user, "library", **query)
    assert page["total"] == 1 and page["items"][0]["id"] == good["id"]
    assert not call(user, "library", offset=1, **query)["items"]
    call(
        user,
        f"library/{invalid['id']}/group",
        "PUT",
        **consent(invalid),
        other_id=good["id"],
        other_version=good["version"],
    )
    assert call(user, "library", **query)["items"][0]["id"] == good["id"]


def test_personal_editions_and_returned_content_across_restart(paths):
    with offline(paths) as user:
        initial = upload(user, FIRST, A)["entry"]
        route = "library/" + initial["id"]
        old = initial["versions"][0]["id"]
        upload(user, SECOND, A)
        updated = upload(user, FIRST, B)["entry"]
        (current,) = [v["id"] for v in updated["versions"] if v["reason"] == "update"]
        before = evidence(user, updated, version=updated["version"])
        assert before["edition_id"] is None and before["version"] == updated["version"]
        assert before["body"] == {"kind": "original", "edition_id": current}
        original = evidence(user, updated, edition_id=old)
        assert original["edition_id"] == old and original["body"]["edition_id"] == old
        assert relations(original) == {FIRST: "historical", SECOND: "supports"}
        assert read_fields(user, original)["body"] == A
        item = call(user, route, "PATCH", **consent(updated), favorite=True, tags=["蓝"])
        tagged = evidence(user, item)
        assert tagged["body"] == before["body"] and tagged["title"] == before["title"]
        assert call(user, "library", source="manual", q="蓝 晨塔", favorite=True)["total"] == 1
        title = call(user, route, "PATCH", **consent(item), title="本人标题")
        separate = evidence(user, title)
        assert separate["title"]["kind"] == "manual" and separate["body"] == before["body"]
        assert read_fields(user, separate) == {"title": "本人标题", "body": B}
        assert relations(separate) == relations(before)
        changed = call(user, route, "PATCH", **consent(title), body=C)
        manual = evidence(user, changed)
        assert manual["body"]["kind"] == "manual"
        assert "supports" not in relations(manual).values()
        assert not call(user, "library", source="manual")["total"]
        assert not call(user, "library", q="晨塔 本人青瓷")["total"]
        assert call(user, "library", q="本人青瓷")["total"] == 1
        restored = call(user, route, "PATCH", **consent(changed), body=A)
        proof = evidence(user, restored)
        assert proof["body"]["kind"] == "manual" and proof["body"]["edition_id"] != old
        assert relations(proof) == relations(original)
        assert read_fields(user, proof) == {"title": "本人标题", "body": A}
        assert call(user, "library", q="海湾 旧雪松", source="manual")["total"] == 1
        assert not call(user, "library", q="晨塔 旧雪松")["total"]
    with offline(paths) as user:
        assert evidence(user, restored) == proof
        past = evidence(user, restored, edition_id=manual["body"]["edition_id"])
        assert read_fields(user, past)["body"] == C and "supports" not in relations(past).values()
        reverted = upload(user, FIRST, A)["entry"]
        again = evidence(user, reverted)
        assert set(relations(again).values()) == {"supports"}
        assert again["body"] == proof["body"] and reverted["favorite"]
        assert "supports" not in relations(evidence(user, reverted, edition_id=current)).values()
        assert call(user, route) == reverted
        call(user, route, "DELETE", **consent(reverted))
        evidence(user, reverted, status=404, edition_id=old)
        assert upload(user, FIRST, A)["action"] == "removed"


def test_exact_content_again_is_not_a_claim_about_the_original_delivery(user):
    item = upload(user, FIRST, A)["entry"]
    original = item["versions"][0]["id"]
    upload(user, FIRST, B)
    upload(user, FIRST, A)
    current = upload(user, SECOND, A)["entry"]
    view = evidence(user, current)
    assert view["body"]["edition_id"] != original
    assert read_fields(user, view)["body"] == A
    prior = evidence(user, current, edition_id=original)
    assert prior["body"]["edition_id"] == original
    for result in (view, prior):
        assert relations(result) == {FIRST: "supports", SECOND: "supports"}
        assert set(result["sources"][0]) == {"locator", "observed_at", "source", "size", "relation"}


def test_old_folded_keys_are_not_proof(user):
    item = upload(user, FIRST, "额定功率为 5 mW。")["entry"]
    upload(user, SECOND, "额定功率为 5 mW。")
    as_legacy_import(user, item["id"])
    old = evidence(user, item)
    assert set(relations(old).values()) == {"unknown"}
    assert read_fields(user, old)["body"] == "额定功率为 5 mW。"
    assert not call(user, "library", source="manual")["total"]
    assert call(user, "library", q="额定功率")["total"] == 1
    updated = upload(user, FIRST, "额定功率为 5 MW。")["entry"]
    assert relations(evidence(user, updated)) == {FIRST: "supports", SECOND: "unknown"}
    assert not call(user, "library", q="海湾")["total"]


def test_openapi_keeps_entry_and_project_evidence_separate(user):
    # Generate the schema in process. The deployed app deliberately doesn't serve it.
    schema = user.client.app.openapi()
    op = schema["paths"]["/api/v1/library/{uid}/evidence"]["get"]
    response = op["responses"]["200"]["content"]["application/json"]["schema"]
    assert response["$ref"].endswith("/EntryEvidence")
    assert {p["name"] for p in op["parameters"]} >= {"edition_id", "version", "uid"}
    types = schema["components"]["schemas"]
    assert set(types["EntryEvidence"]["properties"]) == {
        "id",
        "version",
        "edition_id",
        "title",
        "body",
        "sources",
    }
    project_ref = types["History"]["properties"]["evidence"]["items"]["$ref"]
    assert types["Change"]["properties"]["evidence"]["items"]["$ref"] == project_ref
    assert (
        types["ProjectCard"]["properties"]["provenance"]["additionalProperties"]["items"]["$ref"]
        == project_ref
    )
    project_schema = types[project_ref.rsplit("/", 1)[1]]
    assert set(project_schema["properties"]) == {"source_id", "kind", "label", "observed_at"}
    assert project_schema["properties"]["kind"]["enum"] == ["manual", "progress_file", "progress_drop"]
    row = project(user, next_step="检查样本")
    view = call(user, "projects/" + row["id"])
    assert view["provenance"]["next_step"][0]["kind"] == "manual"
    assert call(user, "projects")["projects"][0]["provenance"] == view["provenance"]


def test_evidence_is_owned_and_conditional(user):
    item = upload(user, FIRST, A)["entry"]
    another = upload(user, SECOND, B)["entry"]
    evidence(user, item, edition_id=another["versions"][0]["id"], status=404)
    evidence(user, item, version=0, status=422)
    evidence(user, item, edition_id="invalid", status=422)
    call(user, "library/" + item["id"], "PATCH", **consent(item), favorite=True)
    error = evidence(user, item, version=item["version"], status=409)
    assert error["error"]["code"] == "stale_version"
    with writing(user.state.db) as db:
        db.get(Entry, item["id"]).owner_id = "another"
    evidence(user, item, status=404)


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
def test_missing_answer_can_be_found_but_is_not_evidence(user, tmp_path, kind):
    question = user_message("如何核对陶土的烧制温度？")
    path = write_export(tmp_path / "陶罐.json", [question])
    src = grant(user, kind, path)
    assert sync(user, src)["missing"] == 1
    query = dict(source=kind.split("_")[0], q="陶罐 陶土")
    (item,) = call(user, "library", missing=True, **query)["items"]
    before = evidence(user, item)
    assert before["body"]["kind"] == "missing" and before["title"]["kind"] == "original"
    assert "supports" not in relations(before).values()
    write_export(path, [question, answer_message("按烧制温度记录。")])
    assert sync(user, src)["updated"] == 1
    (row,) = call(user, "library", **query)["items"]
    proof = evidence(user, row)
    assert set(relations(proof).values()) == {"supports"}
    assert evidence(user, row, edition_id=before["body"]["edition_id"])["body"]["kind"] == "missing"
    for text, ok in (("本人补记。", False), ("按烧制温度记录。", True)):
        row = call(user, "library/" + row["id"], "PATCH", **consent(row), body=text)
        result = evidence(user, row)
        assert result["body"]["kind"] == "manual"
        assert ("supports" in relations(result).values()) is ok
        assert bool(call(user, "library", **query)["total"]) is ok


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("correction", [False, True])
def test_reanchor_invalidates_answer_proof_without_an_edition(paths, tmp_path, kind, correction):
    path = tmp_path / "sample.json"
    label = "如何比较" + "甲" * 146 + "…" + "乙" * 148 + "？"
    expanded = label.replace("…", "河谷试片")
    assert len(label) == 300 and len(expanded) == 303
    write_prompt(path, label, 2, 1)
    with offline(paths) as user:
        source = grant(user, kind, path)
        assert sync(user, source)["added"] == 1
        kind_filter = kind.split("_")[0]
        (row,) = call(user, "library", source=kind_filter)["items"]
        route = "library/" + row["id"]
        before = call(user, route)
        original = before["versions"][0]["id"]
        assert set(relations(evidence(user, before)).values()) == {"supports"}
        if correction:
            before = call(user, route, "PATCH", **consent(before), body=C, favorite=True)
        assert set(relations(evidence(user, before, edition_id=original)).values()) == {"supports"}
        write_prompt(path, expanded, 2, 2)
        result = sync(user, source, "partial")
        assert result["duplicates"] == 1 and result["updated"] == 0
        after = call(user, route)
        assert after == dict(before, version=before["version"] + 1)
        assert not call(user, "library", source=kind_filter)["total"]
        for params in ({}, {"edition_id": original}):
            error = evidence(user, after, version=before["version"], status=409, **params)
            assert error["error"]["code"] == "stale_version"
            proof = evidence(user, after, version=after["version"], **params)
            assert set(relations(proof).values()) == {"unknown"}
            assert "河谷试片" not in str(proof)
        assert call(user, "library")["total"] == 1
    with offline(paths) as user:
        write_prompt(path, expanded, 2, 3)
        assert sync(user, source, "partial")["duplicates"] == 1
        assert call(user, route) == after
        write_prompt(path, expanded, 4, 4)
        assert sync(user, source, "partial")["duplicates"] == 1
        latest = call(user, route)
        assert latest["version"] == after["version"]
        assert latest["updated_at"] == after["updated_at"]
        assert latest["versions"] == after["versions"]
        assert latest["sources"][0]["observed_at"] == after["sources"][0]["observed_at"] + 2


@pytest.mark.parametrize("cut", ["count", "origins", "evidence"])
def test_page_and_proof_keep_one_snapshot_when_another_connection_commits(user, cut):
    record = upload(user, FIRST, A)["entry"]
    route = "library/" + record["id"]
    record = call(user, route, "PATCH", **consent(record), tags=[])
    db = user.state.db
    engine = db.kw["bind"]
    begun = []

    def commit_other(conn, _cursor, statement, *args):
        sql = " ".join(statement.lower().split())
        if begun or not sql.startswith("select"):
            return
        if cut == "count":
            if "from library_entries" not in sql or "count(" in sql:
                return
        elif "from library_origins" not in sql:
            return
        begun.append(conn.connection.driver_connection.in_transaction)
        with writing(db) as other:
            assert (
                other.connection().connection.driver_connection is not conn.connection.driver_connection
            )
            action, _ = library.put_report(
                other,
                OWNER,
                FIRST,
                B,
                len(B.encode()),
                stamp=record["sources"][0]["observed_at"] + 5000,
            )
            assert action == "updated"

    event.listen(engine, "before_cursor_execute", commit_other)
    try:
        if cut == "evidence":
            proof = evidence(user, record, version=record["version"])
            assert proof["version"] == record["version"] and relations(proof) == {FIRST: "supports"}
            assert proof["sources"][0]["observed_at"] == record["sources"][0]["observed_at"]
        else:
            page = call(user, "library", q="旧雪松" if cut == "count" else "")
            assert page["total"] == len(page["items"]) == 1
            (item,) = page["items"]
            assert item["excerpt"] == "旧雪松。" and item["sources"] == record["sources"]
    finally:
        event.remove(engine, "before_cursor_execute", commit_other)
    assert begun == [True]
    assert call(user, route)["body"] == B


def test_shared_body_predicate_checks_both_ownership_axes(user):
    from app.services.provenance import supports_body

    item = upload(user, FIRST, A)["entry"]
    with user.state.db() as db:
        entry = db.get(Entry, item["id"])
        origin = db.scalar(select(Origin).where(Origin.entry_id == entry.id))
        assert supports_body(entry, origin)
        for changes in (dict(owner_id="another"), dict(entry_id="0" * 32)):
            assert not supports_body(entry, SimpleNamespace(**(vars(origin) | changes)))
