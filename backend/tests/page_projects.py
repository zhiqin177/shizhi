"""FR1–FR3 page inputs from the same signed-in, fictional local instance."""

from library_support import call, consent, grant, project, sync, upload
from page_support import save_case
from test_progress import decide, detail, legacy_pending, progress_inputs, propose, supporting
from test_research_replay import A, B, C, answer, current, export, question


def test_project_and_research_pages(user, tmp_path):
    project(user, "候选样本", follow=False)
    card = project(user, "在研样本", due="2026-12-28")
    file = tmp_path / "进度.md"
    file.write_text("截止日：未定\n## 阶段历史\n截止日：2024-01-01", encoding="utf-8")
    sync(user, grant(user, "progress_file", file, card["id"]))
    pending = detail(user, card)
    assert pending["due"] == card["due"] and pending["changes"][0]["fields"] == {"due": None}
    cases = {
        "workspace": call(user, "workspace"),
        "pending": pending,
        "before": call(user, "projects"),
        "accepted": decide(user, pending),
        "after": call(user, "projects"),
    }
    assert cases["accepted"]["due"] is None

    path = tmp_path / "陶土.json"
    export(path, question(), answer(8, A, "a"))
    source = grant(user, "orca_export", path)
    sync(user, source)
    first = current(user)
    route = "library/" + first["id"]
    export(path, question(), answer(8, B, "b"), mtime=110)
    sync(user, source, "partial")
    cases["sources"] = call(user, "sources")
    cases["list"] = call(user, "library", category="question", missing=True, limit=12, offset=0)
    cases["tie"] = current(user)
    assert cases["tie"]["missing"] == "ambiguous" and len(cases["tie"]["versions"]) == 2
    cases["original"] = call(user, route + "/versions/" + first["versions"][0]["id"])
    assert cases["original"]["body"] == A
    export(path, question(), answer(9, C, "c"), mtime=120)
    sync(user, source)
    newer = current(user)
    assert newer["body"] == C
    cases["newer"] = newer
    call(user, route, "PATCH", **consent(newer), body="手改陶土答复。")
    export(path, question(), answer(9, A, "d"), mtime=130)
    sync(user, source, "partial")
    cases["edited"] = current(user)
    assert cases["edited"]["corrected"] and cases["edited"]["body"] == "手改陶土答复。"

    export(path, question(turn="T2"), mtime=140)
    sync(user, source)
    missing = call(user, "library", missing=True)["items"]
    assert len(missing) == 1 and missing[0]["missing"] == "no_answer"
    cases["unanswered"] = call(user, "library/" + missing[0]["id"])

    for n in range(1, 206):
        row = upload(user, "山茶.md", f"# 山茶第{n}稿\n离线调研第{n}次。")["entry"]
        if n == 100:
            cases["hundred"] = row
    route = "library/" + row["id"]
    cases["history"] = call(user, route, "PATCH", **consent(row), body="本人当前修订。")
    index = route + "/versions"
    for source, target in (("history", "middle"), ("middle", "earliest")):
        cases[target] = call(user, index, before=cases[source]["versions"][-1]["id"])
    first = cases["earliest"]["versions"][-1]
    assert first["reason"] == "import"
    cases["firstBody"] = call(user, index + "/" + first["id"])
    assert call(user, route) == cases["history"]
    cases["changed"] = call(user, route, "PATCH", **consent(cases["history"]), title="核正后的山茶")
    cases["changedPage"] = call(user, index, before=cases["history"]["versions"][-1]["id"])
    assert not user.calls and not user.accounts.calls
    save_case("projects", cases)


def test_library_search_pages(user):
    common = "红岩 草原 草甸 高山 沿海 湖区 台地 盆地"
    for i in range(13):
        upload(user, f"样地{i}.txt", f"{common} 北坡 · {i}")
    upload(user, "排除样地.txt", common + " 南峰")
    query = common + " 北坡"
    save_case(
        "search",
        {
            "workspace": call(user, "workspace"),
            "projects": call(user, "projects"),
            "all": call(user, "library", limit=12),
            "first": call(user, "library", q=query, limit=12),
            "second": call(user, "library", q=query, limit=12, offset=12),
            "empty": call(user, "library", q=common + " 北岸", limit=12),
        },
    )


def test_project_evidence_pages(user, tmp_path, monkeypatch):
    card, _, _ = legacy_pending(user, tmp_path, monkeypatch)
    old = detail(user, card)
    cases = {
        "workspace": call(user, "workspace"),
        "legacy": old,
        "list": call(user, "projects"),
        "kept": decide(user, old, "ignore", change=supporting(old, risk="等回访")),
    }
    other = tmp_path / "交叉核对"
    other.mkdir()
    fresh, main, drop = progress_inputs(user, other)
    for source, day in ((main, 12), (drop, 13)):
        propose(user, source, day, "截止日：2026-08-22", "风险：等回访")
    for source, day in ((main, 14), (drop, 15)):
        propose(user, source, day, "截止日：2026-08-23")
    propose(user, drop, 16, "风险：场地未定")
    cases["conflict"] = detail(user, fresh)
    save_case("progress", cases)
