"""Generated report tables, through the normal local parser and both import paths."""

import csv
import io
import os
from types import SimpleNamespace

import pytest
from docx import Document
from library_support import call, consent, grant, sync, upload
from test_report_identity import as_legacy_import
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Suppression
from app.repositories.owned import writing
from app.services import library
from app.services.research import digest, normalized
from app.tools.documents import MAX_TEXT, ReadIssue, extract, protect_credentials


def word(*cells, table_first=False):
    doc = Document()
    doc.add_paragraph("起始")
    if not table_first:
        doc.add_paragraph("说明")
    table = doc.add_table(rows=1, cols=len(cells))
    for cell, value in zip(table.rows[0].cells, cells, strict=True):
        cell.text = value
    if table_first:
        doc.add_paragraph("说明")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def html(*cells):
    return ("<table><tr>" + "".join(f"<td>{v}</td>" for v in cells) + "</tr></table>").encode()


@pytest.fixture(params=["html", "csv", "docx"])
def table(request):
    # The two versions of each document used to have identical extracted text.
    if request.param == "html":
        return "html", (html("1", "23"), html("12", "3")), ("1 | 23", "12 | 3"), "123"
    if request.param == "csv":
        data = ('"甲 | 乙",丙'.encode(), '甲,"乙 | 丙"'.encode())
        return "csv", data, ('"甲 | 乙" | 丙', '甲 | "乙 | 丙"'), "甲 | 乙 | 丙"
    data = (word("甲", "乙"), word("甲", "乙", table_first=True))
    return "docx", data, ("起始\n说明\n甲 | 乙", "起始\n甲 | 乙\n说明"), "起始\n说明\n甲 | 乙"


@pytest.mark.parametrize("inbox", [False, True])
def test_table_revision_and_replay(paths, tmp_path, monkeypatch, table, inbox):
    suffix, files, expected, legacy = table
    name = "样例." + suffix
    observed = []
    put_report = library.put_report

    def record(db, owner, filename, text, *args, **kwargs):
        observed.append((text, getattr(text, "legacy_text", None)))
        return put_report(db, owner, filename, text, *args, **kwargs)

    monkeypatch.setattr(library, "put_report", record)
    with offline(paths) as user:
        if inbox:
            box = tmp_path / "收件箱"
            box.mkdir()
            src = grant(user, "reports", box)
        for step, (data, action) in enumerate(
            zip((*files, files[1]), ("added", "updated", "duplicates"), strict=True)
        ):
            if inbox:
                path = box / name
                path.write_bytes(data)
                stamp = 1_740_000_000 + step
                os.utime(path, (stamp, stamp))
                assert sync(user, src)[action] == 1
            else:
                result = upload(user, name, data)
                assert result["action"] == action
                assert "legacy_text" not in str(result)
        assert observed == [(v, legacy if v != legacy else None) for v in (*expected, expected[1])]
        assert all(type(old) is str for _, old in observed if old is not None)
        assert call(user, "library")["total"] == 1
        route = "library/" + call(user, "library")["items"][0]["id"]
    with offline(paths) as user:
        current = call(user, route)
        assert current["body"] == expected[1]
        assert len(current["versions"]) == 2
        history = {
            v["reason"]: call(user, route + "/versions/" + v["id"])["body"] for v in current["versions"]
        }
        assert history == {"import": expected[0], "update": expected[1]}
        call(user, route, "DELETE", **consent(current))
        for data in files:
            assert upload(user, "另存." + suffix, data)["action"] == "removed"


def legacy_entry(user, table):
    """Seed the flattened pre-upgrade edition with the original filename and file size."""
    suffix, files, _, old = table
    name = "原表." + suffix
    assert extract(name, files[1]).legacy_text == old
    with writing(user.client.app.state.db) as db:
        _, row = library.put_report(db, OWNER, name, old, len(files[1]))
        key = row.id
    as_legacy_import(user, key)
    return "library/" + key


def check_removed(user, tmp_path, suffix, data):
    inbox = tmp_path / "收件箱"
    inbox.mkdir()
    for name in ("原表.", "另存."):
        assert upload(user, name + suffix, data)["action"] == "removed"
        (inbox / (name + suffix)).write_bytes(data)
    assert sync(user, grant(user, "reports", inbox))["removed"] == 2
    assert call(user, "library")["total"] == 0


def test_old_table_removed_only_after_upgrade(paths, tmp_path, table):
    suffix, files, _, old = table
    with offline(paths) as user:
        route = legacy_entry(user, table)
    with offline(paths) as user:
        before = call(user, route)
        assert before["body"] == old and len(before["versions"]) == 1
        call(user, route, "DELETE", **consent(before))
    with offline(paths) as user:
        check_removed(user, tmp_path, suffix, files[1])


def test_old_deletion_without_original_blocks_renamed_report(paths, tmp_path, table):
    suffix, files, _, old = table
    with offline(paths) as user:
        with writing(user.client.app.state.db) as db:
            db.add(Suppression(owner_id=OWNER, fingerprint=digest("report", normalized(old))))
    with offline(paths) as user:
        # A v1 marker alone cannot disambiguate these two layouts.
        assert upload(user, "不同表." + suffix, files[0])["action"] == "removed"
        check_removed(user, tmp_path, suffix, files[1])


def test_rereading_old_table_preserves_both_renderings_once(paths, table):
    suffix, files, expected, old = table
    with offline(paths) as user:
        route = legacy_entry(user, table)
    with offline(paths) as user:
        assert upload(user, "原表." + suffix, files[1])["action"] == "updated"
        for name in ("原表.", "另存."):
            assert upload(user, name + suffix, files[1])["action"] == "duplicates"
        item = call(user, route)
        assert item["body"] == expected[1] and len(item["versions"]) == 2
        assert {
            v["reason"]: call(user, route + "/versions/" + v["id"])["body"] for v in item["versions"]
        } == {"import": old, "update": expected[1]}


@pytest.mark.parametrize("deleted", [0, 1])
def test_new_table_deletion_does_not_suppress_other_layout(paths, tmp_path, table, deleted):
    suffix, files, expected, _ = table
    names = ["甲." + suffix, "乙." + suffix]
    kept = 1 - deleted
    with offline(paths) as user:
        rows = [upload(user, name, data)["entry"] for name, data in zip(names, files, strict=True)]
        assert rows[0]["id"] != rows[1]["id"] and tuple(r["body"] for r in rows) == expected
        row = rows[deleted]
        call(user, "library/" + row["id"], "DELETE", **consent(row))
    with offline(paths) as user:
        inbox = tmp_path / "收件箱"
        inbox.mkdir()
        for name in (names[deleted], "另存." + suffix):
            assert upload(user, name, files[deleted])["action"] == "removed"
            (inbox / name).write_bytes(files[deleted])
        for name in (names[kept], "副本." + suffix):
            result = upload(user, name, files[kept])
            assert result["action"] == "duplicates" and result["entry"]["id"] == rows[kept]["id"]
            assert result["entry"]["body"] == expected[kept] and len(result["entry"]["versions"]) == 1
            (inbox / name).write_bytes(files[kept])
        stats = sync(user, grant(user, "reports", inbox))
        assert stats["removed"] == stats["duplicates"] == 2
        assert call(user, "library")["total"] == 1


def test_unchanged_formats_have_plain_text():
    for name, data, expected in (
        ("表格.csv", '项目,费用\n甲,"12, 34"'.encode(), "项目 | 费用\n甲 | 12, 34"),
        ("表格.csv", b'width,"12"""', 'width | 12"'),
        ("表格.docx", word("甲", "乙"), "起始\n说明\n甲 | 乙"),
        ("正文.txt", b"1 | 23\n", "1 | 23"),
        ("正文.htm", b"<p>A &amp; B</p><p>C</p>", "A & B\nC"),
    ):
        text = extract(name, data)
        assert type(text) is str and text == expected


def test_headings_empty_cells_and_hidden_markup():
    data = b"""<html><template><table><tr><td>hidden</td></tr></table></template>
    <table><tr><th>A</th> <th>B</th><th>C</th></tr>
    <tr><td>1</td><td><script>hidden</script></td><td>23</td></tr></table></html>"""
    text = extract("table.html", data)
    assert text == "A | B | C\n1 |  | 23"
    assert "hidden" not in text.legacy_text
    assert extract("data.csv", b"a,,b") != extract("data.csv", b"a,b,")
    assert extract("x.htm", html("a", "", "b")) != extract("x.htm", html("a", "b", ""))
    assert extract("x.htm", html("a", " b")) != extract("x.htm", html("a", "b"))
    assert extract("x.htm", html("a") + html("")) != extract("x.htm", html("a"))
    assert extract("x.htm", html("<p>a</p>", "<p>b</p>")) == "a | b"
    assert extract("x.htm", html("a", "<template><tr></tr></template>b")) == "a | b"
    assert extract("x.htm", html("a<br>b", "c")) == '"a\\nb" | c'
    assert extract("x.htm", b"<table><tr><td>a<td>b<tr><td>c<td>d") == "a | b\nc | d"


@pytest.mark.parametrize("suffix", ["csv", "html", "docx"])
def test_embedded_separator_quotes_and_line_breaks_are_unambiguous(suffix):
    def render(*cells):
        if suffix == "csv":
            buf = io.StringIO()
            csv.writer(buf).writerow(cells)
            data = buf.getvalue().encode()
        elif suffix == "html":
            data = html(*cells)
        else:
            data = word(*cells)
        return extract("样例." + suffix, data)

    assert render("甲 | 乙", "丙") != render("甲", "乙 | 丙")
    assert render("甲 | 乙", "丙") != render('"甲 | 乙"', "丙")
    assert render("甲\n乙", "丙") != render(r"甲\n乙", "丙")


@pytest.mark.parametrize("cells", [("密", "码：虚构内容"), ("甲", "密码：虚构内容 | 乙")])
def test_new_separators_and_quotes_cannot_hide_sensitive_fields(cells):
    with pytest.raises(ReadIssue, match="sensitive"):
        extract("样例.html", html(*cells))


def test_parent_checks_local_credentials_in_legacy_docx_and_new_body():
    data = word("甲", "乙", table_first=True)
    for needle in ("起始\n说明", "乙\n说明"):
        with (
            protect_credentials(SimpleNamespace(invite=needle, api_key="")),
            pytest.raises(ReadIssue, match="sensitive"),
        ):
            extract("样例.docx", data)


def test_limits_apply_to_both_renderings():
    assert len(extract("表格.html", html("a" * (MAX_TEXT - 4), "b"))) == MAX_TEXT
    with pytest.raises(ReadIssue, match="too_large"):
        extract("表格.html", html("a" * (MAX_TEXT - 3), "b"))
    # Formatting between cells can disappear in the new representation.
    with pytest.raises(ReadIssue, match="too_large"):
        extract("表格.html", b"<table><tr><td>a</td>" + b" " * MAX_TEXT + b"<td>b</td></tr></table>")
    with pytest.raises(ReadIssue, match="too_large"):
        extract("表格.csv", b"x" * (MAX_TEXT - 8) + b" | a,b")
    with pytest.raises(ReadIssue, match="empty"):
        extract("表格.html", html("", ""))


def nested_word(value, depth=1, *, bare=False):
    doc = Document()
    outer = cell = doc.add_table(rows=1, cols=1).cell(0, 0)
    if not bare:
        outer.text = "指标"
    for _ in range(depth):
        cell = cell.add_table(rows=1, cols=1).cell(0, 0)
    cell.text = value
    if not bare:
        outer.paragraphs[-1].text = "结束"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def grid(row):
    return ("<table><tr><th>甲</th><th>乙</th><th>丙</th></tr>" + row + "</table>").encode()


@pytest.fixture(params=["docx", "html-nested", "html-colspan", "html-rowspan", "html-block"])
def layout(request):
    if request.param == "docx":
        data = (nested_word("17"), nested_word("29"))
        expected = ("指标〔内表〕17〔/内表〕结束", "指标〔内表〕29〔/内表〕结束")
        return "docx", data, expected, ("指标\n结束", "指标\n结束")
    if request.param == "html-nested":
        head = "指标" + html("17").decode()
        data = (html(head + "1", "23"), html(head + html("123").decode()))
        expected = ("指标〔内表〕17〔/内表〕1 | 23", "指标〔内表〕17〔/内表〕〔内表〕123〔/内表〕")
        return "html", data, expected, ("指标\n17123", "指标\n17\n123")
    if request.param == "html-colspan":
        data = (
            grid('<tr><td colspan="2">12</td><td>34</td></tr>'),
            grid('<tr><td>12</td><td colspan="2">34</td></tr>'),
        )
        expected = ("甲 | 乙 | 丙\n〔跨2列〕12 | 34", "甲 | 乙 | 丙\n12 | 〔跨2列〕34")
        return "html", data, expected, ("甲乙丙\n1234",) * 2
    if request.param == "html-rowspan":
        tail = "<td>3</td></tr><tr><td>4</td><td>5</td></tr>"
        data = (
            grid('<tr><td rowspan="2">1</td><td>2</td>' + tail),
            grid('<tr><td>1</td><td rowspan="2">2</td>' + tail),
        )
        expected = (
            "甲 | 乙 | 丙\n〔跨2行〕1 | 2 | 3\n4 | 5",
            "甲 | 乙 | 丙\n1 | 〔跨2行〕2 | 3\n4 | 5",
        )
        return "html", data, expected, ("甲乙丙\n123\n45",) * 2
    return "html", (html("<p>12</p>34"), html("1234")), ('"12\\n34"', "1234"), ("1234",) * 2


@pytest.mark.parametrize("inbox", [False, True])
def test_structural_change_is_readable_after_reopen(paths, tmp_path, layout, inbox):
    suffix, files, expected, legacy = layout
    name = "关联." + suffix
    with offline(paths) as user:
        if inbox:
            box = tmp_path / "收件箱"
            box.mkdir()
            src = grant(user, "reports", box)
        for step, action in enumerate(("added", "updated", "duplicates")):
            index = min(step, 1)
            data = files[index]
            if inbox:
                path = box / name
                path.write_bytes(data)
                os.utime(path, (1_740_000_000 + step,) * 2)
                stats = sync(user, src)
                assert stats[action] == 1 and not stats["issues"]
            else:
                assert upload(user, name, data)["action"] == action
        assert call(user, "library")["total"] == 1
        route = "library/" + call(user, "library")["items"][0]["id"]
    with offline(paths) as user:
        item = call(user, route)
        assert item["body"] == expected[1] and len(item["versions"]) == 2
        assert {
            v["reason"]: call(user, route + "/versions/" + v["id"])["body"] for v in item["versions"]
        } == {"import": expected[0], "update": expected[1]}
        for data, old in zip(files, legacy, strict=True):
            value = extract(name, data)
            assert getattr(value, "legacy_text", value) == old


def test_old_removal_covers_complex_layout_after_rename(paths, tmp_path, layout):
    suffix, files, _, prior = layout
    with offline(paths) as user:
        with writing(user.client.app.state.db) as db:
            db.add(Suppression(owner_id=OWNER, fingerprint=digest("report", normalized(prior[0]))))
    with offline(paths) as user:
        check_removed(user, tmp_path, suffix, files[0])


def test_only_inner_word_table_has_actual_readable_text():
    assert extract("样例.docx", nested_word("17", bare=True)) == "〔内表〕17〔/内表〕"
    assert extract("样例.docx", nested_word("29", bare=True)) == "〔内表〕29〔/内表〕"
    with pytest.raises(ReadIssue, match="empty"):
        extract("样例.docx", nested_word("", bare=True))


def test_legacy_layout_removed_before_reread_stays_removed(paths, tmp_path, layout):
    suffix, files, _, prior = layout
    with offline(paths) as user:
        with writing(user.client.app.state.db) as db:
            _, row = library.put_report(db, OWNER, "原表." + suffix, prior[0], len(files[0]))
            key = row.id
        as_legacy_import(user, key)
    with offline(paths) as user:
        route = "library/" + key
        before = call(user, route)
        assert before["body"] == prior[0]
        call(user, route, "DELETE", **consent(before))
    with offline(paths) as user:
        check_removed(user, tmp_path, suffix, files[0])


def test_style_and_literal_markers_do_not_change_or_impersonate_structure():
    assert extract("表.htm", html("<p><b>12</b></p>", "34")) == "12 | 34"
    assert extract("表.htm", html("<p>12</p><p>34</p>")) == extract("表.htm", html("12<br>34"))
    assert extract("表.htm", html("\n  <p>12</p>\n  <p>34</p>\n")) == extract(
        "表.htm", html("12<br>34")
    )
    assert extract("表.htm", html("〔内表〕17〔/内表〕")) != extract(
        "表.htm", html(html("17").decode())
    )
    assert extract("表.htm", html("〔跨2列〕12")) != extract("表.htm", b"<table><tr><td colspan=2>12")
    assert extract("表.htm", b"<table><tr><td colspan='01' rowspan=1>12") == "12"


@pytest.mark.parametrize("suffix", ["html", "docx"])
def test_complex_file_reports_a_gap_without_hiding_its_neighbor(paths, tmp_path, suffix):
    if suffix == "docx":
        data = nested_word("真实数值", depth=32)
    else:
        data = b"<table><tr><td>" * 32 + b"17" + b"</td></tr></table>" * 32
    with offline(paths) as user:
        name = "深层." + suffix
        assert upload(user, name, data, status=422)["error"]["code"] == "incomplete"
        box = tmp_path / "收件箱"
        box.mkdir()
        (box / name).write_bytes(data)
        (box / "另一份.txt").write_text("同批正常记录")
        src = grant(user, "reports", box)
        stats = sync(user, src, expected="partial")
        assert "incomplete" in stats["issues"] and stats["added"] == 1
        assert call(user, "library")["total"] == 1
        (box / name).write_bytes(word("甲", "乙") if suffix == "docx" else html("甲", "乙"))
        assert sync(user, src)["added"] == 1
        assert call(user, "library")["total"] == 2


def test_nested_and_spanning_fields_retain_privacy_and_bounds():
    for name, data in (
        ("私密.docx", nested_word("密码：虚构内容")),
        ("私密.htm", html(html("密码：虚构内容").decode())),
        ("私密.htm", "<table><tr><td colspan=2>密码：虚构内容".encode()),
    ):
        with pytest.raises(ReadIssue, match="sensitive"):
            extract(name, data)
    with (
        protect_credentials(SimpleNamespace(invite="虚构口令甲", api_key="")),
        pytest.raises(ReadIssue, match="sensitive"),
    ):
        extract("样例.docx", nested_word("虚构口令甲"))
    with pytest.raises(ReadIssue, match="too_large"):
        extract("样例.htm", html(html("a" * MAX_TEXT).decode()))
    with pytest.raises(ReadIssue, match="incomplete"):
        extract("样例.htm", b"<table><tr><td colspan=" + b"9" * 10000 + b">17")


def test_word_table_and_literal_paragraph_do_not_swap_values_silently():
    def report(first):
        doc = Document()
        if not first:
            doc.add_paragraph("甲 | 10")
        row = doc.add_table(rows=1, cols=2).rows[0]
        row.cells[0].text, row.cells[1].text = ("甲", "10") if first else ("乙", "20")
        if first:
            doc.add_paragraph("乙 | 20")
        buf = io.BytesIO()
        doc.save(buf)
        return extract("报告.docx", buf.getvalue())

    assert report(True) != report(False)


def test_merged_word_cells_are_bounded_before_expansion():
    doc = Document()
    table = doc.add_table(rows=1, cols=2)
    cell = table.cell(0, 0).merge(table.cell(0, 1))
    cell.text = "17"
    buf = io.BytesIO()
    doc.save(buf)
    assert extract("样例.docx", buf.getvalue()) == "17 | 17"
    # A declared width cannot be allowed to allocate an unbounded Python row.
    cell._tc.grid_span = 1000000
    buf = io.BytesIO()
    doc.save(buf)
    with pytest.raises(ReadIssue, match="incomplete"):
        extract("样例.docx", buf.getvalue())


@pytest.mark.parametrize("inbox", [False, True])
def test_html_paragraph_revisions_and_inline_replays(paths, tmp_path, inbox):
    cases = [
        (b"<p>12</p>34", "added"),
        (b"<div>1<b>2</b></div>\n  <span>3</span>4", "duplicates"),
        (b"<p>1</p>234", "updated"),
        (b"<p>1</p><p>2<i>34</i></p>", "duplicates"),
        (b"<p>1234</p>", "updated"),
        (b"<p>12<span>3</span><strong>4</strong></p>", "duplicates"),
    ]
    name = "段落.html"
    with offline(paths) as user:
        if inbox:
            box = tmp_path / "收件箱"
            box.mkdir()
            src = grant(user, "reports", box)
        for step, (data, action) in enumerate(cases):
            if inbox:
                path = box / name
                path.write_bytes(data)
                os.utime(path, (1_740_000_000 + step,) * 2)
                stats = sync(user, src)
                assert stats[action] == 1 and not stats["issues"]
            else:
                assert upload(user, name, data)["action"] == action
        page = call(user, "library")
        assert page["total"] == 1
        route = "library/" + page["items"][0]["id"]
    with offline(paths) as user:
        item = call(user, route)
        assert item["body"] == "1234" and len(item["versions"]) == 3
        history = {call(user, route + "/versions/" + v["id"])["body"] for v in item["versions"]}
        assert history == {"1234", "1\n234", "12\n34"}


@pytest.mark.parametrize("tag", ["p", "div", "h1", "h2", "h3", "li"])
def test_html_closing_blocks_separate_text_without_changing_inline_words(tag):
    data = f"<html><{tag}>1<b>2</b></{tag}><span>3</span>4</html>".encode()
    text = extract("正文.htm", data)
    assert text == "12\n34" and text.legacy_text == "1234"


def test_inline_html_keeps_literal_spaces_and_ignores_hidden_block_layout():
    assert extract("正文.htm", b"<p>1<i>2</i><em>34</em></p>") == "1234"
    assert extract("正文.htm", b"<p><strong>12</strong> <i>34</i></p>") == "12 34"
    assert extract("正文.htm", b"<p>12<template><div>99</div></template>34</p>") == "1234"


@pytest.mark.parametrize("deleted_before_upgrade", [False, True])
def test_html_paragraph_legacy_removal_after_rename(paths, tmp_path, deleted_before_upgrade):
    data = b"<p>12</p>34"
    with offline(paths) as user:
        if deleted_before_upgrade:
            with writing(user.client.app.state.db) as db:
                db.add(Suppression(owner_id=OWNER, fingerprint=digest("report", normalized("1234"))))
        else:
            versions = ("html", (b"<p>1234</p>", data), ("1234", "12\n34"), "1234")
            route = legacy_entry(user, versions)
            before = call(user, route)
            call(user, route, "DELETE", **consent(before))
    with offline(paths) as user:
        check_removed(user, tmp_path, "html", data)


def test_html_paragraph_legacy_and_new_text_are_both_checked():
    for data in ("<p>密</p>码：虚构内容", "<p>甲</p>密码：虚构内容"):
        with pytest.raises(ReadIssue, match="sensitive"):
            extract("正文.html", data.encode())
    with pytest.raises(ReadIssue, match="too_large"):
        extract("正文.html", b"<p>" + b"a" * (MAX_TEXT - 1) + b"</p>b")
