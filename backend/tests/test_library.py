"""Local knowledge base, FR3. All fixtures are generated under the test instance."""

import os
import time
from concurrent.futures import ThreadPoolExecutor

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
from sqlalchemy import func, select, update
from test_research_replay import offline

from app.api.routes import logged_in
from app.models.library import Edition, Entry, Origin, ProjectLink, Suppression
from app.models.tables import Audit
from app.repositories.owned import writing


def history_pages(user, detail):
    page = detail
    seen = set()
    while True:
        ids = [r["id"] for r in page["versions"]]
        assert len(set(ids)) == len(ids) <= 100 and seen.isdisjoint(ids)
        assert all("body" not in v for v in page["versions"])
        seen.update(ids)
        yield page["versions"]
        if not page.get("has_earlier"):
            break
        assert len(ids) == 100
        page = call(user, "library/" + detail["id"] + "/versions", before=ids[-1])
        assert page["id"] == detail["id"] and page["version"] == detail["version"]
        assert "body" not in page


def test_original_is_reachable_after_more_than_a_hundred_imports_and_restart(paths):
    with offline(paths) as user:
        for n in range(1, 106):
            item = upload(user, "雪原.md", f"# 调研第{n}稿\n虚构正文{n}。")["entry"]
            if n not in {99, 100, 101, 105}:
                continue
            route = "library/" + item["id"]
            current = call(user, route)
            assert current == item
            assert current.get("has_earlier", False) == (n > 100)
            batches = list(history_pages(user, current))
            assert [v["title"] for batch in batches for v in batch] == [
                f"调研第{i}稿" for i in range(n, 0, -1)
            ]
    with offline(paths) as user:
        current = call(user, route)
        batches = list(history_pages(user, current))
        assert list(map(len, batches)) == [100, 5]
        # No saved ID from the import. Find the original by walking the index.
        original = batches[-1][-1]
        assert original["reason"] == "import"
        first = call(user, route + "/versions/" + original["id"])
        assert first["body"] == "# 调研第1稿\n虚构正文1。"
        assert call(user, route) == current


def test_history_equal_times_multiple_batches_and_manual_correction(user):
    for n in range(200):
        item = upload(user, "陶土.md", f"# 陶土报告{n}\n测量记录{n}。")["entry"]
    route = "library/" + item["id"]
    assert [len(p) for p in history_pages(user, item)] == [100, 100]
    manual = call(user, route, "PATCH", **consent(item), body="本人核正后的记录。")
    updated = upload(user, "陶土.md", "下一次来源更新。")["entry"]
    assert manual["body"] == updated["body"]
    with writing(user.state.db) as db:
        db.execute(update(Edition).where(Edition.entry_id == item["id"]).values(created_at=5000))
    current = call(user, route)
    pages = list(history_pages(user, current))
    assert list(map(len, pages)) == [100, 100, 2]
    rows = [v for batch in pages for v in batch]
    assert [v["id"] for v in rows] == sorted((v["id"] for v in rows), reverse=True)
    assert {v["created_at"] for v in rows} == {5000}
    for reason, expected in (("manual", manual["body"]), ("import", "# 陶土报告0\n测量记录0。")):
        (v,) = [r for r in rows if r["reason"] == reason]
        assert call(user, route + "/versions/" + v["id"])["body"] == expected
    assert call(user, route) == current
    assert call(user, "library", q="测量记录")["total"] == 0


def test_history_cursor_bound_to_owner_entry_and_removal(user):
    first = upload(user, "样本.md", "首份正文。")["entry"]
    row = upload(user, "样本.md", "再次更新。")["entry"]
    other = upload(user, "对照.md", "独立记录。")["entry"]
    path = "library/" + row["id"]
    index = path + "/versions"
    cursor = row["versions"][0]["id"]
    body = index + "/" + first["versions"][0]["id"]
    assert call(user, index, before=cursor)["versions"] == first["versions"]
    assert call(user, index, before=first["versions"][0]["id"])["versions"] == []
    call(user, index, status=422)
    call(user, index, before="invalid", status=422)
    call(user, index, before=other["versions"][0]["id"], status=404)
    call(user, index, before="0" * 32, status=404)
    user.client.app.dependency_overrides[logged_in] = lambda: "another-owner"
    try:
        call(user, index, before=cursor, status=404)
        call(user, body, status=404)
    finally:
        del user.client.app.dependency_overrides[logged_in]
    assert user.client.put("/api/v1/" + body, json={"confirm": True}).status_code == 405
    assert call(user, path) == row
    call(user, path, "DELETE", **consent(row))
    call(user, index, before=cursor, status=404)
    call(user, body, status=404)
    assert upload(user, "样本.md", "首份正文。")["action"] == "removed"


def test_only_selected_inbox_and_project_topic_keyword_lookup(user, tmp_path):
    inbox = tmp_path / "报告"
    inbox.mkdir()
    competitor = inbox / "竞品分析.md"
    competitor.write_text("# 语音模型横向比较\n首字延迟 220 毫秒，乙是 310 毫秒。")
    study = inbox / "用户调研报告.txt"
    study.write_text("9 位用户希望静音时也有字幕提示。#无障碍")
    (tmp_path / "范围外.md").write_text("不允许读取桌面")
    nested = inbox / "文件夹"
    nested.mkdir()
    (nested / "深层.md").write_text("不要读子文件夹")
    (inbox / ".备份.md").write_text("隐藏资料也不读")
    src = grant(user, "reports", inbox)
    assert sync(user, src)["added"] == 2
    assert sync(user, src)["checked"] == 0
    all_entries = call(user, "library")
    assert all_entries["total"] == 2 and "不读" not in str(all_entries)
    assert call(user, "library", q="桌面")["total"] == 0
    assert (
        call(user, "library", q="语音 220", category="competitor", source="reports", tag="语音模型")[
            "total"
        ]
        == 1
    )
    assert call(user, "library", q="用户调研报告.txt")["total"] == 1
    assert call(user, "library", q="字幕", tag="无障碍", category="investigation")["total"] == 1
    p = project(user)
    item = call(user, "library", q="横向比较")["items"][0]
    key = item["id"]
    ref = "library/" + key + "/project"
    linked = call(user, ref, "PUT", **consent(item), project_id=p["id"], linked=True)
    assert call(user, "library", project_id=p["id"], q="语音")["items"][0]["id"] == key
    assert call(user, "projects/" + p["id"])["linked"] == 1
    unlinked = call(user, ref, "PUT", **consent(linked), project_id=p["id"], linked=False)
    assert not unlinked["project_ids"] and not call(user, "library", project_id=p["id"])["total"]
    b = project(user, "待选", False)
    assert (
        call(user, ref, "PUT", 409, **consent(unlinked), project_id=b["id"], linked=True)["error"][
            "code"
        ]
        == "not_followed"
    )
    assert not user.calls and not user.accounts.calls


def test_same_report_update_original_edition_and_manual_precedence(user, tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    report = inbox / "调研.md"
    report.write_text("# 初稿\n一次访谈")
    src = grant(user, "reports", inbox)
    assert sync(user, src)["added"] == 1
    old = call(user, "library")["items"][0]
    key = old["id"]
    route = "library/" + key
    edited = call(
        user,
        route,
        "PATCH",
        **consent(old),
        favorite=True,
        category="investigation",
        tags=["研究", "读完", "研究"],
        title="首轮访谈",
        body="本人已补充两次访谈。",
    )
    assert edited["tags"] == ["研究", "读完"] and edited["corrected"]
    assert (
        call(user, route, "PATCH", 409, **consent(old), favorite=False)["error"]["code"]
        == "stale_version"
    )
    report.write_text("# 修订版\n访谈样本 3 人")
    assert sync(user, src)["updated"] == 1
    current = call(user, route)
    assert current["body"] == edited["body"] and current["title"] == edited["title"]
    assert current["tags"] == edited["tags"] and current["favorite"]
    assert (
        call(user, "library", q="两次", favorite=True, tag="读完", category="investigation")["total"]
        == 1
    )
    assert len(current["versions"]) == 3
    bodies = {
        v["reason"]: call(user, route + "/versions/" + v["id"])["body"] for v in current["versions"]
    }
    assert "一次" in bodies["import"] and "两次" in bodies["manual"] and "3 人" in bodies["update"]
    assert sync(user, src)["checked"] == 0
    assert call(user, "library")["total"] == 1


def test_alias_dedup_and_same_name_generates_version_in_same_entry(user):
    original = upload(user, "原报告.md", "调研内容")["entry"]
    second = upload(user, "副本.txt", "调研内容")
    assert second["action"] == "duplicates" and second["entry"]["id"] == original["id"]
    assert len(second["entry"]["sources"]) == 2
    updated = upload(user, "原报告.md", "修订内容")
    assert updated["action"] == "updated" and updated["entry"]["id"] == original["id"]
    assert len(updated["entry"]["versions"]) == 2
    assert upload(user, "副本.txt", "调研内容")["action"] == "duplicates"
    assert call(user, "library")["total"] == 1
    fork = upload(user, "副本.txt", "单独一份完全不同的研究")
    assert fork["action"] == "added" and fork["entry"]["id"] != original["id"]
    assert call(user, "library")["total"] == 2


def test_group_split_and_cascade_do_not_change_original_files(user, tmp_path):
    first = upload(user, "a.md", "第一份摘录")["entry"]
    second = upload(user, "b.md", "第二份摘录")["entry"]
    a, b = first["id"], second["id"]
    assert (
        call(
            user, "library/" + a + "/group", "PUT", 422, **consent(first), other_id=a, other_version=1
        )["error"]["code"]
        == "identical"
    )
    combined = call(
        user, "library/" + a + "/group", "PUT", **consent(first), other_id=b, other_version=1
    )
    assert combined["related"] == [b] and call(user, "library")["total"] == 1
    assert call(user, "library", q="第一")["items"][0]["id"] == a
    assert call(user, "library", q="第二")["items"][0]["id"] == b
    split = call(user, "library/" + a + "/group", "PUT", **consent(combined))
    assert not split["group_id"] and not call(user, "library/" + b)["related"]
    assert call(user, "library")["total"] == 2
    combined = call(
        user,
        "library/" + a + "/group",
        "PUT",
        **consent(split),
        other_id=b,
        other_version=call(user, "library/" + b)["version"],
    )
    assert call(user, "library/" + a, "DELETE", **consent(combined))["removed"]
    assert not call(user, "library/" + b)["group_id"]
    assert (
        call(user, "library/" + b + "/versions/" + second["versions"][0]["id"])["body"]
        == second["body"]
    )


def test_delete_only_local_data_preserve_minimal_suppression(user, tmp_path):
    box = tmp_path / "授权报告"
    box.mkdir()
    source_file = box / "竞品对比.md"
    body = "这段虚构材料不可进入日志"
    source_file.write_text(body)
    src = grant(user, "reports", box)
    sync(user, src)
    p = project(user)
    row = call(user, "library")["items"][0]
    route = "library/" + row["id"]
    item = call(user, route + "/project", "PUT", **consent(row), project_id=p["id"], linked=True)
    item = call(user, route, "PATCH", **consent(item), body="本人补充后的虚构内容")
    edition = route + "/versions/" + item["versions"][0]["id"]
    assert call(user, route, "DELETE", 409, **consent(row))["error"]["code"] == "stale_version"
    assert call(user, route, "DELETE", **consent(item))["removed"]
    for path in (route, edition):
        assert call(user, path, status=404)["error"]["code"] == "not_found"
    assert source_file.read_text() == body
    assert not call(user, "projects/" + p["id"])["linked"]
    source_file.write_text("同名文件有新版本，不应重新出现。")
    (box / "另存.md").write_text(body)
    assert sync(user, src)["removed"] == 2
    assert upload(user, "改名.txt", body)["action"] == "removed"
    assert not call(user, "library")["items"]
    with user.state.db() as db:
        for model in (Entry, Origin, Edition, ProjectLink):
            assert not db.scalar(select(func.count()).select_from(model))
        marks = list(db.scalars(select(Suppression)))
        assert len(marks) == 2 and all(len(r.fingerprint) == 64 for r in marks)
        assert all(
            body not in str(vars(e)) and str(box) not in str(vars(e)) for e in db.scalars(select(Audit))
        )


def test_removed_question_is_not_reimported_when_answer_arrives(user, tmp_path):
    rows = [user_message("棉花如何种植？")]
    path = write_export(tmp_path / "research.json", rows)
    src = grant(user, "grok_export", path)
    sync(user, src)
    row = call(user, "library")["items"][0]
    call(user, "library/" + row["id"], "DELETE", **consent(row))
    write_export(path, [*rows, answer_message("当地温度合适时播种。")])
    assert sync(user, src)["removed"] == 1 and call(user, "library")["total"] == 0


def test_search_escaping_categories_pagination_and_safe_corrections(user):
    a, b = [
        upload(user, k + ".txt", v)["entry"] for k, v in [("A", "字段_打分 98%"), ("B", "另一个结果")]
    ]
    for q in ("_", "%", "98", "打分"):
        assert call(user, "library", q=q)["total"] == 1
    assert call(user, "library", q="一")["items"][0]["id"] == b["id"]
    assert call(user, "library", q="' or 1=1 --")["total"] == 0
    assert (
        call(user, "library", limit=1)["items"][0]["id"]
        != call(user, "library", limit=1, offset=1)["items"][0]["id"]
    )
    path = "library/" + a["id"]
    for patch in (
        {"body": ""},
        {"tags": ["x,y"]},
        {"category": "question"},
        {"tags": ["x"] * 17},
        {"title": "密码：" + "X" * 10},
        {"title": ""},
        {},
    ):
        assert "error" in call(user, path, "PATCH", 422, **consent(a), **patch)
    assert (
        call(user, path + "/versions/" + b["versions"][0]["id"], status=404)["error"]["code"]
        == "not_found"
    )
    assert call(user, "library", status=422, limit=101)["error"]["code"] == "invalid_input"


def test_simultaneous_corrections_only_one_version_wins(user):
    row = upload(user, "a.md", "原文")["entry"]
    path = "/api/v1/library/" + row["id"]

    def edit(value):
        return user.client.patch(path, json=dict(title=value, **consent(row))).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["新标题一", "新标题二"])) == [200, 409]
    assert user.client.get(path).json()["version"] == 2


def test_stale_file_cannot_roll_back_authoritative_content(user, tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    file = reports / "report.md"
    file.write_text("较新的草稿")
    src = grant(user, "reports", reports)
    sync(user, src)
    file.write_text("更旧的内容")
    os.utime(file, (time.time() - 600, time.time() - 600))
    assert sync(user, src)["ignored"] == 1
    assert call(user, "library")["items"][0]["excerpt"] == "较新的草稿"


def sync_report(user, src, file, second, body, expected):
    file.write_text(body, encoding="utf-8")
    stamp = (1_740_000_000 + second) * 1000 if second else 0
    os.utime(file, ns=(stamp * 1_000_000, stamp * 1_000_000))
    assert sync(user, src)[expected] == 1
    return stamp


def test_same_report_tracks_newer_file_time_without_publishing_again(paths, tmp_path):
    box = tmp_path / "报告"
    box.mkdir()
    file = box / "山谷.md"
    with offline(paths) as t:
        src = grant(t, "reports", box)
        first = sync_report(t, src, file, 2, "甲", "added")
        sync_report(t, src, file, 4, "乙", "updated")
        route = "library/" + call(t, "library")["items"][0]["id"]
        before = call(t, route)
        latest = sync_report(t, src, file, 8, "乙", "duplicates")
        after = call(t, route)
        assert after["sources"] == [dict(before["sources"][0], observed_at=latest)]
        assert after == dict(before, sources=after["sources"])
        assert after["published_at"] == first and len(after["versions"]) == 2
        assert sync(t, src)["checked"] == 0
    with offline(paths) as t:
        for when, body, result in (
            (6, "丙", "ignored"),
            (8, "乙", "duplicates"),
            (4, "乙", "duplicates"),
            (0, "乙", "duplicates"),
            (0, "丙", "ignored"),
        ):
            sync_report(t, src, file, when, body, result)
            assert call(t, route) == after
        assert not call(t, "library", q="丙")["total"]
        edit = call(t, route, "PATCH", **consent(after), body="本人保留", favorite=True)
        sync_report(t, src, file, 10, "乙", "duplicates")
        sync_report(t, src, file, 9, "迟到", "ignored")
        assert call(t, route)["versions"] == edit["versions"]
        sync_report(t, src, file, 11, "丁", "updated")
        kept = call(t, route)
        assert kept["body"] == "本人保留" and kept["favorite"]
        assert len(kept["versions"]) == 4
        assert call(t, route + "/versions/" + kept["versions"][0]["id"])["body"] == "丁"
        call(t, route, "DELETE", **consent(kept))
    with offline(paths) as t:
        sync_report(t, src, file, 12, "戊", "removed")
        assert not call(t, "library")["total"]


def test_undated_inbox_file_does_not_block_a_real_revision(user, tmp_path):
    box = tmp_path / "报告"
    box.mkdir()
    file = box / "高地.md"
    src = grant(user, "reports", box)
    sync_report(user, src, file, 0, "最初稿", "added")
    row = call(user, "library")["items"][0]
    sync_report(user, src, file, 0, "最初稿", "duplicates")
    assert call(user, "library")["items"] == [row]
    stamp = sync_report(user, src, file, 3, "明确修订", "updated")
    updated = call(user, "library/" + row["id"])
    assert updated["published_at"] == row["published_at"] > 0
    assert updated["sources"][0]["observed_at"] == stamp
    assert updated["body"] == "明确修订" and len(updated["versions"]) == 2


def test_copy_clock_neither_forks_early_nor_blocks_a_new_original(user, tmp_path):
    box = tmp_path / "资料"
    box.mkdir()
    src = grant(user, "reports", box)
    original, copy = box / "原始.md", box / "副本.md"
    sync_report(user, src, original, 2, "甲", "added")
    sync_report(user, src, copy, 3, "甲", "duplicates")
    stamp = sync_report(user, src, original, 4, "乙", "updated")
    route = "library/" + call(user, "library")["items"][0]["id"]
    before = call(user, route)
    copy_stamp = sync_report(user, src, copy, 8, "甲", "duplicates")
    sync_report(user, src, copy, 6, "丙", "ignored")
    current = call(user, route)
    assert current["version"] == before["version"] and current["body"] == "乙"
    assert {s["locator"]: s["observed_at"] for s in current["sources"]} == {
        original.name: stamp,
        copy.name: copy_stamp,
    }
    sync_report(user, src, original, 6, "丁", "updated")
    sync_report(user, src, original, 10, "丁", "duplicates")
    sync_report(user, src, copy, 9, "戊", "added")
    assert call(user, route)["body"] == "丁" and len(call(user, route)["versions"]) == 3
    assert call(user, "library")["total"] == 2
    assert call(user, "library", q="戊")["items"][0]["sources"][0]["locator"] == copy.name


def test_search_matches_every_word_before_grouping_and_paging(user):
    words = "红岩 草原 草甸 高山 沿海 湖区 台地 盆地"
    north, south = [
        upload(user, name, words + " " + last)["entry"]
        for name, last in (("甲.txt", "北坡"), ("乙.txt", "南峰"))
    ]
    for query in (words + " 北坡", "北坡 " + words, words + "   北坡 北坡"):
        page = call(user, "library", q=query, limit=1)
        assert page["total"] == 1 and page["items"][0]["id"] == north["id"]
        assert not call(user, "library", q=query, limit=1, offset=1)["items"]
    for end in ("不存在", "%", "_"):
        assert not call(user, "library", q=words + " " + end)["total"]
    route = "library/" + north["id"]
    edited = call(user, route, "PATCH", **consent(north), body=words + " 西坡", tags=["水系"])
    assert not call(user, "library", q=words + " 北坡")["total"]
    assert call(user, "library", q=words + " 水系 甲.txt")["total"] == 1
    call(
        user,
        route + "/group",
        "PUT",
        **consent(edited),
        other_id=south["id"],
        other_version=south["version"],
    )
    assert call(user, "library", q=words)["total"] == 1
    hit = call(user, "library", q=words + " 南峰")
    assert hit["total"] == 1 and hit["items"][0]["id"] == south["id"]
    assert not call(user, "library", q=words + " 西坡 南峰")["total"]


def test_search_checks_last_word_at_the_existing_character_limit(user):
    terms = " ".join(chr(0x4E10 + i) for i in range(70))
    query = terms + "山"
    assert len(query) == 140
    upload(user, "样本.txt", query)
    assert call(user, "library", q=query)["total"] == 1
    assert not call(user, "library", q=terms + "水")["total"]
    assert call(user, "library", q=query + "水", status=422)["error"]["code"] == "invalid_input"
