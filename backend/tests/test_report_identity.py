"""FR2/FR3 source revisions. Only generated files and in-process requests."""

from dataclasses import replace
from os import utime

import pytest
from library_support import call, consent, grant, sync, upload
from sqlalchemy import select
from test_grok_daily import MORNING, NINE, A
from test_library import sync_report
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Edition, Entry, Origin, Source, Suppression
from app.repositories.owned import writing
from app.services import library
from app.services.research import Research, digest, normalized
from app.tools import documents
from app.tools.daily import Report

LOW = "额定功率为 5 mW。"
HIGH = "额定功率为 5 MW。"


def read(user, key):
    route = "library/" + key
    item = call(user, route)
    versions = [call(user, route + "/versions/" + v["id"]) for v in item["versions"]]
    return item, {v["reason"]: v["body"] for v in versions}


def as_legacy_import(user, key):
    """Reproduce the pre-2-7 digest on a single import and its identical copies."""
    with writing(user.client.app.state.db) as db:
        row = db.get(Entry, key)
        old = digest("report", normalized(row.body))
        row.digest = old
        for model in (Origin, Edition):
            for record in db.scalars(select(model).where(model.entry_id == key)):
                record.digest = old


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (LOW, HIGH),
        (HIGH, LOW),
        ("传输速率为 5 Mb/s。", "传输速率为 5 MB/s。"),
        ("测量值为 10²。", "测量值为 102。"),
        ("甲列  乙列", "甲列 乙列"),
        (LOW, "额定功率为 6 mW。"),
        (LOW, LOW),
    ],
    ids=["power", "reverse", "rate", "exponent", "layout", "number", "identical"],
)
@pytest.mark.parametrize("copy", [False, True])
def test_manual_import_keeps_distinct_source_text(paths, first, second, copy):
    with offline(paths) as user:
        original = upload(user, "原始.md", first)["entry"]
        name = "副本.txt" if copy else "原始.md"
        expected = "duplicates" if first == second else "added" if copy else "updated"
        result = upload(user, name, second)
        assert result["action"] == expected
        item = result["entry"]
        assert item["body"] == second
        assert upload(user, name, second)["action"] == "duplicates"
        assert (item["id"] != original["id"]) == (expected == "added")
    with offline(paths) as user:
        current, versions = read(user, item["id"])
        assert current == item
        assert len(current["versions"]) == (2 if expected == "updated" else 1)
        assert versions == (
            {"import": first, "update": second} if expected == "updated" else {"import": second}
        )
        assert call(user, "library")["total"] == (2 if expected == "added" else 1)
        if expected == "added":
            assert read(user, original["id"])[0] == original
            assert current["title"] == "副本"
        assert len(current["sources"]) == (2 if copy and first == second else 1)


@pytest.mark.parametrize(
    ("initial", "revision"),
    [
        (LOW, LOW),
        (LOW, "额定功率为 6 mW。"),
        (LOW, HIGH),
        ("传输速率为 5 Mb/s。", "传输速率为 5 MB/s。"),
        ("测量值为 10²。", "测量值为 102。"),
        ("采样点在山顶。", "采样点在山脚。"),
    ],
    ids=["same", "number", "unit", "rate", "exponent", "text"],
)
@pytest.mark.parametrize("first", ["reports", "manual"])
@pytest.mark.parametrize("changed", ["reports", "manual"])
def test_interleaved_imports_keep_each_original(paths, tmp_path, initial, revision, first, changed):
    box = tmp_path / "交替收取"
    box.mkdir()
    file = box / "同名.md"
    other = "manual" if first == "reports" else "reports"

    def send(user, channel, when, body, expected):
        if channel == "reports":
            sync_report(user, src, file, when, body, expected)
        else:
            assert upload(user, file.name, body)["action"] == expected

    def snapshot(user):
        result = {}
        for item in call(user, "library")["items"]:
            detail, history = read(user, item["id"])
            assert len(detail["versions"]) == len(history)
            result[item["id"]] = (detail["body"], detail["versions"], history)
        return result

    with offline(paths) as user:
        src = grant(user, "reports", box)
        send(user, first, 2, initial, "added")
        send(user, other, 3, initial, "duplicates")
        (original,) = snapshot(user)
        action = "duplicates" if initial == revision else "updated" if first == changed else "added"
        send(user, changed, 4, revision, action)
        saved = snapshot(user)
        body, _, versions = saved[original]
        if action == "updated":
            assert body == revision and versions == {"import": initial, "update": revision}
        else:
            assert body == initial and versions == {"import": initial}
        if action == "added":
            (fork,) = saved.keys() - {original}
            assert saved[fork][0] == revision and saved[fork][2] == {"import": revision}
        else:
            assert len(saved) == 1
    with offline(paths) as user:
        assert snapshot(user) == saved
        send(user, changed, 5, revision, "duplicates")
        send(user, other if changed == first else first, 6, initial, "duplicates")
        assert snapshot(user) == saved


@pytest.mark.parametrize("legacy", [False, True])
def test_copy_replay_compares_its_own_edition_not_manual_or_latest(paths, tmp_path, legacy):
    box = tmp_path / "报告"
    box.mkdir()
    original, copy = box / "原始.md", box / "副本.md"
    with offline(paths) as user:
        src = grant(user, "reports", box)
        sync_report(user, src, original, 2, LOW, "added")
        sync_report(user, src, copy, 3, LOW, "duplicates")
        key = call(user, "library")["items"][0]["id"]
        if legacy:
            as_legacy_import(user, key)
        before = call(user, "library/" + key)
        call(user, "library/" + key, "PATCH", **consent(before), body="本人复核", favorite=True)
    with offline(paths) as user:
        sync_report(user, src, original, 4, HIGH, "updated")
        sync_report(user, src, copy, 8, LOW, "duplicates")
        sync_report(user, src, copy, 6, "迟到内容", "ignored")
        assert call(user, "library")["total"] == 1
        item, history = read(user, key)
        assert item["favorite"] and item["body"] == "本人复核"
        assert history == {"import": LOW, "manual": "本人复核", "update": HIGH}
        sync_report(user, src, original, 10, HIGH, "duplicates")
        sync_report(user, src, original, 7, LOW, "ignored")
        sync_report(user, src, copy, 9, "额定功率为 5 Mw。", "added")
        assert read(user, key)[1] == history
        assert call(user, "library")["total"] == 2


@pytest.mark.parametrize("legacy", [False, True])
def test_independent_sources_and_delete_do_not_suppress_another_unit(paths, tmp_path, legacy):
    box = tmp_path / "独立收件箱"
    box.mkdir()
    with offline(paths) as user:
        entry = upload(user, "样本.md", LOW)["entry"]
        if legacy:
            as_legacy_import(user, entry["id"])
        source = grant(user, "reports", box)
        sync_report(user, source, box / "样本.md", 2, LOW, "duplicates")
        assert len(read(user, entry["id"])[0]["sources"]) == 2
        sync_report(user, source, box / "样本.md", 4, HIGH, "added")
        other = upload(user, "另存.md", HIGH)
        assert other["action"] == "duplicates"
        assert other["entry"]["id"] != entry["id"]
        assert other["entry"]["body"] == HIGH
        current = read(user, entry["id"])[0]
        call(user, "library/" + entry["id"], "DELETE", **consent(current))
    with offline(paths) as user:
        assert upload(user, "改名.md", LOW)["action"] == "removed"
        assert upload(user, "样本.md", "已移除的来源")["action"] == "removed"
        assert upload(user, "另存.md", HIGH)["action"] == "duplicates"
        assert read(user, other["entry"]["id"])[0] == other["entry"]


@pytest.mark.parametrize(("initial", "later"), [(LOW, HIGH), ("原稿甲。", "改稿乙。")])
def test_deleted_history_cannot_freeze_an_independent_origin_clock(paths, tmp_path, initial, later):
    box = tmp_path / "独立来源"
    box.mkdir()
    file = box / "独立.md"
    with offline(paths) as user:
        upload(user, "原稿.md", initial)
        manual = upload(user, "原稿.md", later)["entry"]
        src = grant(user, "reports", box)
        sync_report(user, src, file, 2, initial, "added")
        call(user, "library/" + manual["id"], "DELETE", **consent(manual))
        (retained,) = call(user, "library")["items"]
        key = retained["id"]
        before = read(user, key)[0]
    with offline(paths) as user:
        stamp = 1_740_000_008
        utime(file, (stamp, stamp))
        replay = sync(user, src)
        latest = read(user, key)[0]["sources"][0]["observed_at"]
        file.write_text("延迟到达的草稿。", encoding="utf-8")
        utime(file, (stamp - 2, stamp - 2))
        stale = sync(user, src)
    with offline(paths) as user:
        item, versions = read(user, key)
        assert (replay["duplicates"], replay["removed"]) == (1, 0)
        assert (latest, stale["ignored"], item["body"]) == (stamp * 1000, 1, initial)
        assert item == dict(before, sources=[dict(before["sources"][0], observed_at=latest)])
        assert versions == {"import": initial} and call(user, "library")["total"] == 1


def test_history_replay_exception_never_creates_an_origin_or_accepts_a_rollback(paths, tmp_path):
    box = tmp_path / "已授权"
    other = tmp_path / "另一个来源"
    box.mkdir()
    other.mkdir()
    file = box / "样本.md"
    with offline(paths) as user:
        upload(user, file.name, LOW)
        manual = upload(user, file.name, HIGH)["entry"]
        src = grant(user, "reports", box)
        sync_report(user, src, file, 2, LOW, "added")
        call(user, "library/" + manual["id"], "DELETE", **consent(manual))
        (kept,) = call(user, "library")["items"]
        route = "library/" + kept["id"]
        edited = call(user, route, "PATCH", **consent(kept), body="本人核正。", favorite=True)
        assert upload(user, file.name, LOW)["action"] == "removed"
        assert upload(user, "换名.md", LOW)["action"] == "removed"
        fresh = grant(user, "reports", other)
        sync_report(user, fresh, other / file.name, 7, LOW, "removed")
        sync_report(user, src, box / "换名.md", 7, LOW, "removed")
        sync_report(user, src, file, 9, HIGH, "removed")
        assert call(user, route) == edited
        clock = sync_report(user, src, file, 8, LOW, "duplicates")
        assert call(user, route) == dict(
            edited, sources=[dict(edited["sources"][0], observed_at=clock)]
        )
        sync_report(user, src, file, 10, "独立的修订。", "updated")
        sync_report(user, src, file, 11, LOW, "removed")
    with offline(paths) as user:
        item, versions = read(user, kept["id"])
        assert item["favorite"] and item["body"] == "本人核正。"
        assert versions == {"import": LOW, "manual": "本人核正。", "update": "独立的修订。"}
        assert len(item["versions"]) == 3 and len(item["sources"]) == 1
        call(user, route, "DELETE", **consent(item))
        sync_report(user, src, file, 12, LOW, "removed")
        assert not call(user, "library")["total"]


@pytest.mark.parametrize("mark", ["legacy", "origin"])
def test_explicit_or_ambiguous_removal_still_blocks_known_replay(user, mark):
    upload(user, "删除.md", LOW)
    deleted = upload(user, "删除.md", HIGH)["entry"]
    saved = upload(user, "保留.md", LOW)["entry"]
    call(user, "library/" + deleted["id"], "DELETE", **consent(deleted))
    value = (
        digest("report", normalized(LOW)) if mark == "legacy" else digest("file", "manual", "保留.md")
    )
    with writing(user.state.db) as db:
        db.add(Suppression(owner_id=OWNER, fingerprint=value))
    assert upload(user, "保留.md", LOW)["action"] == "removed"
    assert read(user, saved["id"])[0] == saved


def test_legacy_same_text_replays_without_changes_then_tracks_real_revision(paths):
    with offline(paths) as user:
        first = upload(user, "初稿.md", LOW)["entry"]
        key = first["id"]
        as_legacy_import(user, key)
    with offline(paths) as user:
        assert upload(user, "初稿.md", LOW) == {"action": "duplicates", "entry": first}
        assert upload(user, "另存.md", LOW)["entry"]["id"] == key
        result = upload(user, "初稿.md", HIGH)
        assert result["action"] == "updated"
        assert result["entry"]["id"] == key
        assert read(user, key)[1] == {"import": LOW, "update": HIGH}
        call(user, "library/" + key, "DELETE", **consent(result["entry"]))
    with offline(paths) as user:
        for body in (LOW, HIGH):
            assert upload(user, "新文件.md", body)["action"] == "removed"
        assert upload(user, "第三份.md", "额定功率为 5 Mw。")["action"] == "added"


def test_legacy_deletion_with_no_text_remains_protected(paths):
    with offline(paths) as user:
        with writing(user.client.app.state.db) as db:
            db.add(Suppression(owner_id=OWNER, fingerprint=digest("report", normalized(LOW))))
            db.add(Suppression(owner_id=OWNER, fingerprint=digest("file", "manual", "已删.md")))
    with offline(paths) as user:
        assert upload(user, "已删.md", "同名新稿")["action"] == "removed"
        assert upload(user, "换名.md", LOW)["action"] == "removed"
        assert not call(user, "library")["total"]


def test_personal_correction_is_not_source_evidence_or_a_deleted_original(user):
    first = upload(user, "原始.md", LOW)["entry"]
    as_legacy_import(user, first["id"])
    route = "library/" + first["id"]
    edited = call(user, route, "PATCH", **consent(first), body=HIGH)
    other = upload(user, "独立.md", HIGH)
    assert other["action"] == "added"
    assert other["entry"]["id"] != first["id"]
    call(user, route, "DELETE", **consent(edited))
    assert upload(user, "另存.md", HIGH)["entry"]["id"] == other["entry"]["id"]
    assert upload(user, "另存原稿.md", LOW)["action"] == "removed"


def test_legacy_copy_does_not_use_manual_history_as_original(user):
    first = upload(user, "原始.md", LOW)["entry"]
    copy = upload(user, "副本.md", LOW)["entry"]
    as_legacy_import(user, first["id"])
    call(user, "library/" + first["id"], "PATCH", **consent(copy), body=HIGH)
    assert upload(user, "原始.md", "另一条证据")["action"] == "updated"
    fork = upload(user, "副本.md", HIGH)
    assert fork["action"] == "added"
    assert fork["entry"]["body"] == HIGH and not fork["entry"]["corrected"]
    assert read(user, first["id"])[0]["corrected"]


@pytest.mark.parametrize("legacy", [False, True])
def test_old_daily_reference_reuses_only_the_matching_report(user, legacy):
    # An unnumbered delivery can carry an older alias. Do not lose its identity
    # when the very same report is seen under the newer delivery key.
    text = MORNING + A
    with writing(user.state.db) as db:
        src = Source(owner_id=OWNER, kind="grok_daily", label="虚构", identity="example")
        db.add(src)
        db.flush()
        original = Report("old", "虚构快讯", text, NINE)
        assert library.put_daily(db, OWNER, src, original, NINE) == "added"
        key = src.id
    (item,) = call(user, "library")["items"]
    if legacy:
        as_legacy_import(user, item["id"])
    with writing(user.state.db) as db:
        src = db.get(Source, key)
        replay = Report("new", "虚构快讯", text, NINE, legacy_ref="old")
        assert library.put_daily(db, OWNER, src, replay, NINE) == "duplicates"
    assert call(user, "library")["items"] == [item]


FLAT = "甲 | 乙 | 丙"
LEFT = '["甲 | 乙", "丙"]'
RIGHT = '["甲", "乙 | 丙"]'


class Extracted(str):
    """Two different table layouts used to produce the same flattened line."""

    legacy_text = FLAT


@pytest.fixture
def table_text(monkeypatch):
    def extract(_name, data):
        text = data.decode()
        return Extracted(text) if text in (LEFT, RIGHT) else text

    monkeypatch.setattr(documents, "extract", extract)


def test_flat_deletion_still_covers_renamed_file_after_extraction_change(paths, table_text):
    with offline(paths) as user:
        with writing(user.client.app.state.db) as db:
            for mark in (digest("file", "manual", "原表.csv"), digest("report", normalized(FLAT))):
                db.add(Suppression(owner_id=OWNER, fingerprint=mark))
    with offline(paths) as user:
        assert upload(user, "原表.csv", "后来改过的数据")["action"] == "removed"
        assert upload(user, "原表.csv", LEFT)["action"] == "removed"
        assert upload(user, "换名.csv", LEFT)["action"] == "removed"
        assert not call(user, "library")["total"]


@pytest.mark.parametrize("suffix", [".html", ".HTM", ".csv", ".docx"])
def test_first_deletion_after_upgrade_protects_unread_legacy_tables(paths, table_text, suffix):
    name = "原表" + suffix
    with offline(paths) as user:
        first = upload(user, name, FLAT)["entry"]
        as_legacy_import(user, first["id"])
    with offline(paths) as user:
        item = read(user, first["id"])[0]
        call(user, "library/" + item["id"], "DELETE", **consent(item))
    with offline(paths) as user:
        assert upload(user, name, LEFT)["action"] == "removed"
        assert upload(user, "改名" + suffix, LEFT)["action"] == "removed"
        assert upload(user, "换列" + suffix, RIGHT)["action"] == "removed"
        assert not call(user, "library")["total"]


@pytest.mark.parametrize(("suffix", "legacy"), [(".txt", True), (".csv", False), (".md", False)])
def test_plain_or_current_flat_text_does_not_block_distinct_tables(user, table_text, suffix, legacy):
    first = upload(user, "普通" + suffix, FLAT)["entry"]
    if legacy:
        as_legacy_import(user, first["id"])
    call(user, "library/" + first["id"], "DELETE", **consent(first))
    assert upload(user, "新表.csv", LEFT)["action"] == "added"
    assert upload(user, "另一表.csv", RIGHT)["action"] == "added"


def test_old_table_mark_uses_exact_imported_history_not_case_folded_edits(paths, table_text):
    with offline(paths) as user:
        first = upload(user, "功率.csv", "功率 | 5 mW")["entry"]
        as_legacy_import(user, first["id"])
        route = "library/" + first["id"]
        call(user, route, "PATCH", **consent(first), body="功率 | 5 MW")
        current = upload(user, "功率.csv", "功率 | 6 mW")["entry"]
        call(user, route, "DELETE", **consent(current))
    with offline(paths) as user, writing(user.client.app.state.db) as db:
        for unit, expected in [("mW", "removed"), ("MW", "added")]:
            text = Extracted(f'["功率", "5 {unit}"]')
            text.legacy_text = f"功率 | 5 {unit}"
            action, _ = library.put_report(db, OWNER, "改名.csv", text, len(text.encode()))
            assert action == expected


def test_flat_version_retained_but_not_used_as_proof_of_equal_columns(paths, table_text):
    with offline(paths) as user:
        prior = upload(user, "表.csv", FLAT)["entry"]
        as_legacy_import(user, prior["id"])
    with offline(paths) as user:
        assert read(user, prior["id"])[0] == prior
        fresh = upload(user, "表.csv", LEFT)
        assert fresh["action"] == "updated" and fresh["entry"]["id"] == prior["id"]
        assert read(user, prior["id"])[1] == {"import": FLAT, "update": LEFT}
        assert upload(user, "表.csv", LEFT) == {"action": "duplicates", "entry": fresh["entry"]}
        assert upload(user, "相同.csv", LEFT)["action"] == "duplicates"
        other = upload(user, "不同.csv", RIGHT)
        assert other["action"] == "added" and other["entry"]["id"] != prior["id"]
        item = read(user, prior["id"])[0]
        call(user, "library/" + item["id"], "DELETE", **consent(item))
    with offline(paths) as user:
        assert upload(user, "换名.csv", LEFT)["action"] == "removed"
        assert upload(user, "另存.txt", FLAT)["action"] == "removed"
        replay = upload(user, "换列.csv", RIGHT)
        assert replay["action"] == "duplicates" and replay["entry"]["id"] == other["entry"]["id"]
        assert replay["entry"]["body"] == RIGHT and len(replay["entry"]["versions"]) == 1


def test_unchanged_flat_legacy_entry_cannot_absorb_a_new_table(paths, table_text):
    with offline(paths) as user:
        flat = upload(user, "旧表.csv", FLAT)["entry"]
        as_legacy_import(user, flat["id"])
        left = upload(user, "新表.csv", LEFT)
        assert left["action"] == "added" and left["entry"]["id"] != flat["id"]
        right = upload(user, "新表.csv", RIGHT)
        assert right["action"] == "updated" and right["entry"]["id"] == left["entry"]["id"]
    with offline(paths) as user:
        assert upload(user, "新表.csv", RIGHT) == {"action": "duplicates", "entry": right["entry"]}
        assert read(user, right["entry"]["id"])[1] == {"import": LEFT, "update": RIGHT}
        assert read(user, flat["id"])[0] == flat


def test_new_table_retains_only_actual_text_and_precise_deletion(user, table_text):
    with writing(user.state.db) as db:
        action, row = library.put_report(db, OWNER, "首份.csv", Extracted(LEFT), len(LEFT.encode()))
        assert action == "added" and type(row.body) is str
        key = row.id
    detail, history = read(user, key)
    assert history == {"import": LEFT} and "legacy_text" not in str(detail)
    call(user, "library/" + key, "DELETE", **consent(detail))
    assert upload(user, "不同.csv", RIGHT)["action"] == "added"
    assert upload(user, "改名.csv", LEFT)["action"] == "removed"
    assert upload(user, "普通.txt", FLAT)["action"] == "added"


@pytest.mark.parametrize("tied", [False, True])
def test_long_question_after_legacy_read_preserves_editions_and_detects_changes(paths, tied):
    # The old importer knew only the displayed title. Keep its archive intact.
    title = "如何比较" + "甲" * 146 + "…" + "乙" * 148 + "？"
    old = Research("thread", "request", title, "仪器读数为五。", "", 1, answer_at=4)
    first = replace(
        old, long_prompt_digest=digest("filtered-long-prompt-v1", title.replace("…", "升温"))
    )
    changed = replace(
        old,
        long_prompt_digest=digest("filtered-long-prompt-v1", title.replace("…", "降温")),
        answer_at=4 if tied else 5,
    )
    with offline(paths) as user, writing(user.client.app.state.db) as db:
        src = Source(owner_id=OWNER, kind="orca_export", label="虚构", identity="fiction")
        db.add(src)
        db.flush()
        assert library.put_research(db, OWNER, src, old) == "added"
        source_id = src.id
        archived = db.scalar(select(Edition.digest))
    with offline(paths) as user, writing(user.client.app.state.db) as db:
        src = db.get(Source, source_id)
        assert library.put_research(db, OWNER, src, replace(changed, answer_at=3)) == "ignored"
        assert library.put_research(db, OWNER, src, first) == "duplicates"
        assert list(db.scalars(select(Edition.digest))) == [archived]
    with offline(paths) as user, writing(user.client.app.state.db) as db:
        src = db.get(Source, source_id)
        assert library.put_research(db, OWNER, src, changed) == "updated"
        assert library.put_research(db, OWNER, src, changed) == ("ignored" if tied else "duplicates")
        row = db.scalar(select(Entry))
        assert row.missing == ("ambiguous" if tied else "")
        assert row.body == ("" if tied else old.body)
        history = list(db.scalars(select(Edition.digest)))
        assert len(history) == 2 and archived in history
