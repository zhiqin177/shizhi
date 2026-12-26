"""Retrieval must agree with the owned, versioned library, not with its collection history."""

import pytest
from library_support import call, consent, grant, project, sync, upload, user_message, write_export
from sqlalchemy import event
from test_library import sync_report
from test_research_replay import offline

from app.core.config import OWNER
from app.repositories.owned import writing
from app.services import library

ROUTE = "library/retrieve"
QUERY = "云杉 断点续传"
RESULT = "中断后从第七片接收。"
REPORT = "# 云杉｜独立实测报告\n" + "本轮分次登记观察日期和对象。" * 54 + "\n## 断点续传\n" + RESULT


def find(t, q=QUERY, *, status=200, **options):
    return call(t, ROUTE, "POST", status, q=q, **options)


def add(t, name, text):
    return upload(t, name + ".md", text)["entry"]


def scope(row):
    return {"entry_id": row["id"], "version": row["version"]}


def quote(t, hit):
    assert hit["edition_id"] == hit["evidence"]["body"]["edition_id"]
    raw = call(t, f"library/{hit['id']}/versions/{hit['edition_id']}")["body"]
    assert 0 <= hit["start"] < hit["end"] <= len(raw)
    assert raw[hit["start"] : hit["end"]] == hit["quote"]
    assert len(hit["quote"]) <= 320
    return hit["quote"]


def test_rank_before_offset_and_manual_group_selection(user):
    result = add(user, "原稿", REPORT)
    plans = [
        add(
            user,
            f"访谈{i}",
            f"# 云杉｜访谈提纲第{i}期\n访谈议题为断点续传。本稿只列问题，暂未收回结论。",
        )
        for i in range(7)
    ]
    leading = call(user, "library", q=QUERY, limit=1)
    assert leading["total"] == 8 and leading["items"][0]["id"] == result["id"]
    assert RESULT in leading["items"][0]["excerpt"]
    rest = call(user, "library", q=QUERY, offset=1)
    assert {item["id"] for item in rest["items"]} == {p["id"] for p in plans}
    call(
        user,
        "library/" + result["id"] + "/group",
        "PUT",
        **consent(result),
        other_id=plans[0]["id"],
        other_version=plans[0]["version"],
    )
    # Ensure the weaker grouped member is newer, independent of clock precision.
    weaker = call(user, "library/" + plans[0]["id"])
    call(user, "library/" + weaker["id"], "PATCH", **consent(weaker), favorite=True)
    page = call(user, "library", q=QUERY)
    assert page["total"] == 7 and page["items"][0]["id"] == result["id"]
    assert call(user, "library", q=QUERY, favorite=True)["items"][0]["id"] == weaker["id"]
    hit = find(user)["items"][0]
    assert RESULT in quote(user, hit)
    assert weaker["id"] in hit["folded_ids"]
    assert not find(user, favorite=True)["items"][0]["folded_ids"]


def test_versioned_quote_survives_reopen_but_is_not_default_after_edit(paths):
    with offline(paths) as t:
        row = add(t, "手册", "# 青釉\n🌿 窑温记录\n" + "观察色泽。" * 84 + "\n末次测量结果为 850 度。")
        hit = find(t, "末次测量", **scope(row))["items"][0]
        assert "850" in quote(t, hit)
        first = hit["edition_id"]
        route = "library/" + row["id"]
        title = call(t, route, "PATCH", **consent(row), title="手工命名")
        split = find(t, "末次测量", **scope(title))["items"][0]
        assert split["evidence"]["title"]["kind"] == "manual" and split["edition_id"] == first
        corrected = call(t, route, "PATCH", **consent(title), body="末次测量结果为 910 度。")
    with offline(paths) as t:
        find(t, "末次测量", **scope(title), status=409)
        assert not find(t, "850")["items"]
        assert not find(t, "910", source="manual")["items"]
        hit = find(t, "910", **scope(corrected))["items"][0]
        assert "910" in quote(t, hit) and hit["evidence"]["body"]["kind"] == "manual"
        assert not any(s["relation"] == "supports" for s in hit["evidence"]["sources"])
        old = find(t, "850", **scope(corrected), edition_id=first)["items"][0]
        assert old["edition_id"] == first and "850" in quote(t, old)
        other = add(t, "他文", "另一条记录 850 度。")
        find(t, "850", **scope(other), edition_id=first, status=404)
        call(t, route, "DELETE", **consent(corrected))
        find(t, "850", **scope(corrected), edition_id=first, status=404)


def test_one_origin_and_all_filters_apply_before_group_or_fold(user, tmp_path):
    account = grant(user, "reports", tmp_path)
    old = "# 石英试验\n陶土旧稿的实测结论。"
    add(user, "晨塔", old)
    sync_report(user, account, tmp_path / "海湾.md", 2, old, "duplicates")
    row = add(user, "晨塔", "# 石英试验\n陶土新稿的实测结论。")
    route = "library/" + row["id"]
    row = call(user, route, "PATCH", **consent(row), tags=["瓷器"], favorite=True)
    pid = project(user)["id"]
    call(user, route + "/project", "PUT", **consent(row), project_id=pid, linked=True)
    add(user, "未关联", "# 石英试验\n陶土新稿的其它结论。")
    filters = dict(project_id=pid, tag="瓷器", favorite=True, category="report")
    hit = find(user, "陶土新稿", source="manual", **filters)["items"][0]
    assert hit["id"] == row["id"] and not hit["folded_ids"]
    assert not find(user, "陶土新稿", source="reports", **filters)["items"]
    assert not find(user, "陶土新稿 海湾.md", **filters)["items"]
    assert not find(user, "晨塔 海湾", **filters)["items"]
    assert find(user, "陶土新稿 晨塔.md", **filters)["items"][0]["match"] == "locator"
    assert not find(user, "陶土新稿", tag="陶", project_id=pid)["items"]
    find(user, "陶土新稿", project_id="0" * 32, status=404)


def test_missing_is_a_searchable_gap_not_an_answer(user, tmp_path):
    path = write_export(tmp_path / "陶罐.json", [user_message("如何核对陶土的烧制温度？")])
    source = grant(user, "orca_export", path)
    assert sync(user, source)["missing"] == 1
    page = find(user, "陶土", source="orca", missing=True)
    assert page["status"] == "no_evidence"
    (row,) = page["items"]
    assert row["kind"] == "missing" and not row["quote"] and row["start"] == row["end"] == 0
    assert row["evidence"]["body"]["kind"] == "missing"
    assert not any(s["relation"] == "supports" for s in row["evidence"]["sources"])
    assert find(user, "红杉林独有", source="orca")["status"] == "empty"


@pytest.mark.parametrize(
    "options",
    [
        {"entry_id": "0" * 32},
        {"version": 1},
        {"edition_id": "0" * 32},
        {"version": True, "entry_id": "0" * 32},
        {"limit": 101},
        {"offset": -1},
        {"limit": "2"},
        {"q": "   "},
        {"q": "词" * 141},
        {"owner": "foreign"},
    ],
)
def test_retrieval_rejects_incomplete_context_or_forged_arguments(user, options):
    call(user, ROUTE, "POST", 422, **{"q": QUERY, **options})


def test_retrieval_keeps_selection_and_quote_in_one_snapshot(user):
    from app.schemas.retrieval import Retrieve
    from app.services import retrieval

    first = add(user, "独立记录", REPORT)
    db = user.state.db
    engine = db.kw["bind"]
    changed = []

    def publish(conn, _cursor, statement, *args):
        sql = statement.lower()
        if changed or "from library_versions" not in sql or not sql.startswith("select"):
            return
        changed.append(conn.connection.driver_connection.in_transaction)
        with writing(db) as other:
            assert library.put_report(other, OWNER, "独立记录.md", "内容已撤回。", 20)[0] == "updated"

    event.listen(engine, "before_cursor_execute", publish)
    try:
        # Inspect the first snapshot itself. The public route then rechecks
        # it in a separate transaction (tested for each mutation below).
        with db() as snapshot:
            snapshot.connection().exec_driver_sql("BEGIN")
            page = retrieval.retrieve(snapshot, OWNER, Retrieve(q=QUERY))
            hit = page.items[0].model_dump()
        assert changed == [True] and hit["version"] == first["version"]
        assert hit["edition_id"] == first["versions"][0]["id"] and RESULT in quote(user, hit)
    finally:
        event.remove(engine, "before_cursor_execute", publish)
    find(user, **scope(first), status=409)


def test_selected_article_and_project_resolve_context_only_after_ownership(user):
    p = project(user)
    mine = add(user, "蓝山", "# 样本甲\n青釉实测温度为 825 度。")
    another = add(user, "陶工", "# 样本乙\n青釉实测温度为 802 度。")
    route = "library/" + mine["id"]
    mine = call(user, route + "/project", "PUT", **consent(mine), project_id=p["id"], linked=True)
    unclear = find(user, "这个怎么样？")
    assert unclear["status"] == "clarify" and unclear["clarify"] and not unclear["items"]
    assert {c["entry_id"] for c in unclear["choices"]} == {mine["id"], another["id"]}
    for options in (scope(mine), {"project_id": p["id"]}):
        page = find(user, "这个怎么样？", **options)
        assert page["status"] == "ok" and not page["clarify"]
        assert page["total"] == 1 and "825" in quote(user, page["items"][0])
    assert find(user, "这个怎么样？", **scope(another), project_id=p["id"])["status"] == "empty"
    find(user, "这个怎么样？", entry_id="0" * 32, version=1, status=404)


def test_reverse_intent_and_folding_keep_distinct_results_and_offsets(user):
    body = "防潮膜  回潮率访谈提纲\n仅 12 ℃ 环境下是否通过？"
    a = add(user, "访谈提纲", body)
    b = add(user, "访谈提纲（副本）", body.replace("  ", " "))
    x = add(user, "独立测试", "防潮膜回潮率实测结果 5%。")
    y = add(user, "独立复验", "防潮膜回潮率实测结果 6%。")
    query = "防潮膜 回潮率"
    assert call(user, "library", q=query)["total"] == 4
    pages = [find(user, query, offset=i, limit=1) for i in range(4)]
    assert [p["total"] for p in pages] == [3] * 4 and pages[-1]["items"] == []
    hits = [p["items"][0] for p in pages[:-1]]
    assert {row["id"] for row in hits[:2]} == {x["id"], y["id"]}
    assert all(not row["folded_ids"] for row in hits[:2])
    outline = find(user, query + " 提纲", limit=1)
    assert outline["intent"] == "outline"
    first = outline["items"][0]
    assert first["kind"] == "plan"
    assert {first["id"], *first["folded_ids"]} == {a["id"], b["id"]}
    assert first["id"] == hits[-1]["id"]
    assert "访谈提纲" in quote(user, first)


@pytest.mark.parametrize(
    "query,other", [("5 mW", "5 MW"), ("5 Mb/s", "5 MB/s"), ("IX-5", "IX-50"), ("85", "185")]
)
def test_filename_is_not_a_way_around_hard_limits(user, query, other):
    right = add(user, "青山", "# 测试记录\n实测 " + query + "。")
    add(user, "青山复核", "# 测试记录\n实测 " + other + "。")
    for source in ({}, {"source": "manual"}):
        for q in (query, query + " 青山", "青山 " + query):
            page = call(user, "library", q=q, **source)
            assert [i["id"] for i in page["items"]] == [right["id"]]
            assert [i["id"] for i in find(user, q, **source)["items"]] == [right["id"]]


@pytest.mark.parametrize(
    "prefix, suffix", [("", "\n"), ("", "\r\n"), ("", "\n\n"), ("   \n  ", "  \r\n\n ")]
)
def test_raw_api_and_quote_use_the_same_code_points(user, prefix, suffix):
    raw = prefix + "🌿  云杉  断点续传实测完成。" + suffix
    with writing(user.state.db) as db:
        _, entry = library.put_report(db, OWNER, "云杉.md", raw, len(raw.encode()))
        key = entry.id
    detail = call(user, "library/" + key)
    assert detail["body"] == raw
    hit = find(user, **scope(detail))["items"][0]
    assert quote(user, hit) == raw[hit["start"] : hit["end"]]
    assert raw == call(user, f"library/{key}/versions/{hit['edition_id']}")["body"]


def test_retrieval_requires_login_and_never_borrows_another_owner(user):
    from app.api.routes import logged_in

    first = add(user, "原稿", REPORT)
    app = user.client.app
    app.dependency_overrides[logged_in] = lambda: "someone_else"
    try:
        assert find(user)["status"] == "empty"
        assert find(user, "它呢？")["choices"] == []
        find(user, **scope(first), status=404)
    finally:
        app.dependency_overrides.pop(logged_in)
    user.client.cookies.clear()
    find(user, status=401)


def test_opposite_capabilities_need_the_variant_not_an_inferred_winner(user):
    models = [
        add(user, f"飞桥文件能力{variant}", f"飞桥{variant}{verdict}离线导出。")
        for variant, verdict in (("基础版", "不支持"), ("专业版", "支持"))
    ]
    query = "它支持离线导出吗？"
    page = find(user, query, limit=1)
    assert page["status"] == "clarify" and page["clarify"] and not page["items"]
    assert {c["entry_id"] for c in page["choices"]} == {r["id"] for r in models}
    for choice in page["choices"]:
        selected = {k: choice[k] for k in ("entry_id", "version")}
        result = find(user, query, **selected)
        assert result["status"] == "ok" and not result["clarify"]
        (hit,) = result["items"]
        assert hit["id"] == selected["entry_id"] and hit["title"] == choice["title"]
        assert quote(user, hit) == call(user, "library/" + hit["id"])["body"]
    single = call(user, "library/" + models[0]["id"], "PATCH", **consent(models[0]), favorite=True)
    assert find(user, query, favorite=True)["items"][0]["id"] == single["id"]
    find(user, query, **scope(models[0]), status=409)


@pytest.mark.parametrize("agree", [True, False])
def test_do_not_ask_for_variant_when_outcome_is_independent_or_agreed(user, agree):
    for suffix, decision in (
        (("甲型", "支持"), ("乙型", "支持"))
        if agree
        else (("实验室对照", "支持"), ("现场复测", "不支持"))
    ):
        add(user, f"飞桥{suffix}", f"飞桥{suffix}{decision}离线导出。")
    page = find(user, "它支持离线导出吗？")
    assert page["status"] == "ok" and not page["clarify"]
    assert len(page["items"]) == 2


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("expires", [False, True])
def test_closing_the_login_while_reading_cannot_return_a_page(user, method, expires):
    from sqlalchemy import delete, update

    from app.models.tables import BrowserSession

    add(user, "实测样本", REPORT)
    factory = user.state.db
    engine = factory.kw["bind"]
    closed = []

    def revoke(_conn, _cursor, statement, *args):
        if closed or "from library_entries" not in statement.lower():
            return
        closed.append(True)
        with writing(factory) as other:
            action = update(BrowserSession).values(expires_at=1) if expires else delete(BrowserSession)
            assert other.execute(action.where(BrowserSession.owner_id == OWNER)).rowcount == 1

    event.listen(engine, "before_cursor_execute", revoke)
    try:
        route = ROUTE if method == "POST" else "library"
        error = call(user, route, method, 401, q=QUERY)
        assert closed == [True] and error["error"]["code"] == "login_required"
    finally:
        event.remove(engine, "before_cursor_execute", revoke)


def test_stopping_the_folder_does_not_revoke_existing_local_material(user, tmp_path):
    folder = tmp_path / "samples"
    folder.mkdir()
    src = grant(user, "reports", folder)
    sync_report(user, src, folder / "原件.md", 1, REPORT, "added")
    info = call(user, "sources")[0]
    call(user, "sources/" + src["id"], "PATCH", **consent(info), enabled=False)
    (folder / "原件.md").write_text("另一份未获准的新内容。")
    (hit,) = find(user, source="reports")["items"]
    assert RESULT in quote(user, hit)
    assert find(user, "未获准的新内容")["status"] == "empty"


@pytest.mark.parametrize("change", ["revise", "remove", "owner", "edition", "unrelated"])
def test_public_retrieval_rechecks_ownership_and_version_after_selection(user, change):
    from app.models.library import Edition, Entry

    first = add(user, "归属检查", REPORT)
    db = user.state.db
    engine = db.kw["bind"]
    changed = []

    def publish(conn, _cursor, statement, *args):
        if changed or "from library_versions" not in statement.lower():
            return
        changed.append(conn.connection.driver_connection.in_transaction)
        with writing(db) as other:
            if change == "revise":
                assert library.put_report(other, OWNER, "归属检查.md", "新结论。", 12)[0] == "updated"
            elif change == "remove":
                library.remove(other, OWNER, first["id"], first["version"])
            elif change == "owner":
                other.get(Entry, first["id"]).owner_id = "other"
            elif change == "edition":
                other.get(Edition, first["versions"][0]["id"]).owner_id = "other"
            else:
                assert library.put_report(other, OWNER, "其他.md", "独立文献。", 15)[0] == "added"

    event.listen(engine, "before_cursor_execute", publish)
    try:
        status = {"unrelated": 200, "revise": 409}.get(change, 404)
        page = find(user, status=status)
        assert changed == [True]
        if status == 200:
            (hit,) = page["items"]
            assert hit["version"] == first["version"] and RESULT in quote(user, hit)
        else:
            assert page["error"]["code"] == ("stale_version" if status == 409 else "not_found")
            assert RESULT not in str(page)
    finally:
        event.remove(engine, "before_cursor_execute", publish)


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_both_authorization_checks_use_the_same_owner_dependency(user, method):
    from app.api.routes import logged_in

    first = add(user, "第一份", REPORT)
    app = user.client.app
    endpoint = ROUTE if method == "POST" else "library"
    try:
        app.dependency_overrides[logged_in] = lambda: "second-reader"
        second = add(user, "第二份", REPORT)
        assert first["id"] != second["id"]
        (hit,) = call(user, endpoint, method, q=QUERY)["items"]
        assert hit["id"] == second["id"]
        identities = iter(["second-reader", OWNER])
        app.dependency_overrides[logged_in] = lambda: next(identities)
        assert call(user, endpoint, method, status=401, q=QUERY)["error"]["code"] == "login_required"
    finally:
        app.dependency_overrides.pop(logged_in)


@pytest.mark.parametrize("field", ["body", "locator"])
@pytest.mark.parametrize(
    "query, exact, wrong",
    [
        ("5 MW", "5 MW", "5 mW"),
        ("5MW", "5 MW", "5 mW"),
        ("v2.0", "v2.0", "v2.01"),
        ("−2 °C", "-2°C", "2°C"),
        ("-2°C", "−2 °C", "-12°C"),
    ],
)
def test_hard_limits_with_units_and_alternate_spelling(user, query, exact, wrong, field):
    rows = []
    for sample, value in (("松针", exact), ("树皮", wrong)):
        title = "松林" + sample
        name = title + (" " + value if field == "locator" else "")
        body = "# 独立对照\n" + sample + "实测记录" + (value if field == "body" else "") + "。"
        rows.append(add(user, name, body))
    for q in (query, "松林 " + query, query + " 松林"):
        for source in ({}, {"source": "manual"}):
            for page in (call(user, "library", q=q, **source), find(user, q, **source)):
                assert [item["id"] for item in page["items"]] == [rows[0]["id"]]
                assert page["total"] == 1


def test_quantity_is_not_assembled_from_a_title_and_a_different_file(user):
    add(user, "复核温度 °C", "# 温度记录\n测量结果 −2 °F。")
    for q in ("复核温度 −2 °C", "复核温度 -2°C"):
        assert not call(user, "library", q=q)["total"]
        assert find(user, q)["status"] == "empty"


def test_no_expansion_still_requires_whole_words_in_text_filenames_and_editions(user):
    body = add(user, "短文", "# 说明\nHow it works.")
    file = add(user, "How", "# 实例\n这是单独的一份附录。")
    wrong = add(user, "showcase", "# 说明\nA showcase.")
    for page in (call(user, "library", q="how"), find(user, "how")):
        assert {row["id"] for row in page["items"]} == {body["id"], file["id"]}
    for article, expected in ((body, 1), (wrong, 0)):
        edition = article["versions"][0]["id"]
        assert find(user, "how", **scope(article), edition_id=edition)["total"] == expected


@pytest.mark.parametrize(
    "query",
    ["红叶修改前的截止日", "红叶旧稿的退款截止日是哪天？", "红叶最初的截止日", "红叶上一版的截止日"],
)
def test_previous_version_requires_a_directory_choice_even_for_one_article(user, query):
    first = add(user, "红叶", "# 红叶\n红叶退款的截止日为三月五日。")
    revision = add(user, "红叶", "# 红叶\n红叶退款的截止日为九月九日。")
    assert revision["id"] == first["id"]
    for opt in ({}, scope(revision)):
        page = find(user, query, **opt)
        assert page["intent"] == "history" and page["status"] == "clarify"
        assert page["items"] == [] and page["total"] == 0
        assert "版本" in page["clarify"] and "九月" not in str(page)
        (choice,) = page["choices"]
        assert choice == {**scope(revision), "title": revision["title"]}
    versions = call(user, "library/" + choice["entry_id"])["versions"]
    assert len(versions) == 2
    for record, date, other in ((first, "三月五日", "九月九日"), (revision, "九月九日", "三月五日")):
        vid = record["versions"][0]["id"]
        assert vid in {item["id"] for item in versions}
        (hit,) = find(user, query, **scope(revision), edition_id=vid)["items"]
        assert hit["edition_id"] == vid
        text = quote(user, hit)
        assert date in text and other not in text
    find(user, query, **scope(first), status=409)


def test_no_previous_version_is_a_gap_not_the_latest_answer(user):
    only = add(user, "银杏", "# 银杏\n银杏退款的截止日为五月二日。")
    for q, opts in (("银杏修订前的截止日", {}), ("这份的上一版", scope(only))):
        page = find(user, q, **opts)
        assert page["status"] == "no_evidence" and not page["choices"] and not page["items"]
        assert "五月" not in str(page)
    assert find(user, "银杏修订前的截止日", source="reports")["status"] == "empty"
    assert find(user, "银杏修订前的截止日", tag="未登记")["status"] == "empty"


def test_directory_choices_require_a_matching_owned_article_and_more_than_one_edition(user):
    q = "预算修改前的截止日"
    one = add(user, "副刊", "# 副刊\n预算截止日为六月一日。")
    revised = []
    for name, month in (("南区", "三"), ("北区", "四")):
        add(user, name, f"# {name}\n预算截止日为{month}月五日。")
        revised.append(add(user, name, f"# {name}\n预算截止日为{month}月九日。"))
    a, b = revised
    a = call(user, "library/" + a["id"], "PATCH", **consent(a), tags=["专版"], favorite=True)
    assert {c["entry_id"] for c in find(user, q)["choices"]} == {a["id"], b["id"]}
    page = find(user, q, favorite=True, tag="专版", source="manual")
    assert [c["entry_id"] for c in page["choices"]] == [a["id"]]
    assert not find(user, q, **scope(b), favorite=True)["choices"]
    find(user, q, **scope(b), edition_id=one["versions"][0]["id"], status=404)
    from app.api.routes import logged_in

    app = user.client.app
    app.dependency_overrides[logged_in] = lambda: "independent-owner"
    try:
        assert find(user, q)["status"] == "empty"
        find(user, q, **scope(a), status=404)
    finally:
        app.dependency_overrides.pop(logged_in)


def test_historical_words_in_navigation_and_methods_do_not_force_version_selection(user):
    guide = add(user, "旧稿", "# 配置回滚\n以前查过的文件。如何恢复此前的设置？请先备份再恢复。")
    for query in ("以前查过的文件", "如何恢复此前的设置", "旧稿.md"):
        page = find(user, query)
        assert not page["clarify"] and [item["id"] for item in page["items"]] == [guide["id"]]
    assert find(user, "旧稿.md")["items"][0]["match"] == "locator"


def test_single_filtered_object_resolves_a_reference_but_not_a_missing_edition(user):
    add(user, "别篇", "# 岩石\n含铁量为三成。")
    row = add(user, "样本", REPORT)
    row = call(user, "library/" + row["id"], "PATCH", **consent(row), favorite=True)
    assert find(user, "这个怎么样？")["status"] == "clarify"
    page = find(user, "这个怎么样？", favorite=True)
    assert not page["choices"] and not page["clarify"]
    assert [hit["id"] for hit in page["items"]] == [row["id"]]
    assert find(user, "这份的上一版", favorite=True)["status"] == "no_evidence"


@pytest.mark.parametrize("when", ["上次的", "此前核定的", "当时的", "之前确认的"])
def test_past_terms_qualify_the_fact_and_never_select_a_revision_by_position(user, when):
    first = add(user, "告示", "# 公告\n退款截止日为四月一日。")
    add(user, "告示", "# 公告\n退款截止日为七月三日。")
    last = add(user, "告示", "# 公告\n退款截止日为十一月九日。")
    query = when + "退款截止日"
    for options in ({}, scope(last)):
        page = find(user, query, **options)
        assert page["status"] == "clarify" and not page["items"]
        assert [choice["entry_id"] for choice in page["choices"]] == [last["id"]]
    edition_id = first["versions"][0]["id"]
    (hit,) = find(user, query, **scope(last), edition_id=edition_id)["items"]
    assert "四月一日" in quote(user, hit) and hit["edition_id"] == edition_id


@pytest.mark.parametrize("query", ["上次查过的文档", "以前查过的文件", "当时查过的文档"])
def test_having_read_a_document_before_does_not_request_an_obsolete_revision(user, query):
    add(user, "指南", "# 说明\n文件与文档的第一份清单。")
    last = add(user, "指南", "# 说明\n文件与文档的最新清单。")
    result = find(user, query)
    assert not result["choices"] and not result["clarify"]
    (hit,) = result["items"]
    assert hit["id"] == last["id"] and "最新清单" in quote(user, hit)


@pytest.mark.parametrize("marker", ["第几版", "第2版", "第十二版", "第 3 版", "第N版"])
def test_numbered_history_cues_are_not_guesses_about_edition_order(marker):
    from app.services.retrieval import _previous
    from app.services.retrieval_types import Plan

    assert _previous(Plan("回看山茶" + marker, intent="history"))
    assert not _previous(Plan("山茶" + marker + ".md", intent="history"))
    assert not _previous(Plan("山茶" + marker, intent="lookup"))
