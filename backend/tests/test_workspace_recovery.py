"""One isolated workspace and its inventory, including partial and failed reads."""

import pytest
from test_portfolio_day import clock, moment
from test_workspace_consistency import (
    decide,
    edit,
    getcard,
    open_app,
    pending,
    refresh,
    request,
    set_source,
    setup,
)
from test_workspace_flow import reply

from app.services import workspace
from app.tools.documents import ReadIssue


def ask(c, view, text="今天有更新吗？", area=None):
    return request(c, "portfolio/ask", revision=view["revision"], area=area, question=text)


@pytest.mark.parametrize("cut,count", [(False, 0), (True, 0), (True, 3)])
def test_first_execution_page_is_not_a_complete_activity_report(tmp_path, monkeypatch, cut, count):
    clock(monkeypatch, "2026-12-24 16:30")
    root, p, listing = setup(tmp_path, monkeypatch)
    for row in listing.data[2]["records"]:
        row["lastActivityAt"] = 0
    feed = listing.data[3]
    feed.update(truncated=cut, records=feed["records"][:4] if count else [])
    with open_app(root, p, listing) as c:
        v = edit(c, {"revision": 0}, "update")
        assert not v["issue"] and v["snapshot"]["activity_complete"] is not cut
        assert len(v["snapshot"]["areas"]) == 7 and len(v["suggested"]) == count
        r = ask(c, v)
        assert "2026-12-24 16:30" in r["evidence"]
        assert ("没有今天的活动记录" in r["answer"]) is not cut
        assert ("不完整" in r["answer"]) is cut
        if count:
            assert all(x in r["answer"] for x in ("晴页", "雨线", "叶片"))
        assert request(c, "portfolio") == v and listing.calls == 1 and p.calls == 0


@pytest.mark.parametrize(
    "damage",
    ["mixed", "no_repo", "no_ids", "no_link", "archived", "count", "missing_counts", "missing_current"],
)
def test_incomplete_metadata_never_unhides_a_worktree(tmp_path, monkeypatch, damage):
    clock(monkeypatch, "2026-12-24 16:30")
    root, p, listing = setup(tmp_path, monkeypatch)
    groups, repos, spaces = listing.data[:3]
    if damage == "mixed":
        groups[2]["sourceRepoIds"].append(groups[3]["sourceRepoIds"].pop())
    with open_app(root, p, listing) as c:
        first = edit(c, {"revision": 0}, "update")
        target = 3 if damage == "archived" else 6
        area = first["snapshot"]["areas"][target]
        assert area["hidden"] or area["archived"]
        if damage in ("no_repo", "no_link"):
            repos.pop(2)
        if damage in ("mixed", "no_ids", "no_link"):
            spaces["records"][6]["repoId"] = None
        if damage == "no_ids":
            spaces["records"][6]["projectId"] = None
        if damage == "archived":
            spaces["records"][3]["isArchived"] = None
        if damage == "count":
            spaces.update(totalCount=0, returned=0)
        if damage == "missing_counts":
            del spaces["returned"], spaces["totalCount"]
        if damage == "missing_current":
            spaces.update(totalCount=0, returned=0, records=[])
        bad = edit(c, first, "update")
        assert bad == {**first, "issue": "incomplete", "revision": first["revision"] + 1}
        edit(c, bad, "select", code=409, action="include", areas=[area["id"]])
        assert request(c, "portfolio") == bad


def test_partial_folder_loss_and_explicit_visibility_change(tmp_path, monkeypatch):
    clock(monkeypatch, "2026-12-24 16:30")
    root, p, listing = setup(tmp_path, monkeypatch)
    groups, repos, spaces, feed = listing.data[:4]
    groups[2]["sourceRepoIds"].append(groups[3]["sourceRepoIds"].pop())
    # The selector can legitimately skip remote records.
    spaces.update(returned=8, totalCount=8)
    spaces["records"][6]["projectId"] = None
    feed["truncated"] = True
    with open_app(root, p, listing) as c:
        v = edit(c, {"revision": 0}, "update")
        assert v["snapshot"]["areas"][6]["hidden"]
        (folder,) = [a for a in v["snapshot"]["areas"] if a["independent"]]
        v = edit(c, v, "select", action="include", areas=[folder["id"]])
        entries = feed["records"]
        feed["records"] = []
        bad = edit(c, v, "update")
        assert bad["issue"] == "incomplete" and bad["snapshot"] == v["snapshot"]
        assert bad["selected"] == [folder] and not bad["unavailable"]
        feed.update(records=entries, truncated=False)
        repos[2]["hidden"] = False
        fixed = edit(c, bad, "update")
        target = fixed["snapshot"]["areas"][6]
        assert not fixed["issue"] and not target["hidden"] and not target["independent"]
        chosen = edit(c, fixed, "select", action="include", areas=[target["id"]])
        assert chosen["selected"] == [folder, target]


@pytest.mark.parametrize("choice", ["select", "finish"])
@pytest.mark.parametrize("both", [False, True])
def test_lost_instance_never_creates_a_path_identity(tmp_path, monkeypatch, choice, both):
    clock(monkeypatch, "2026-12-24 16:30")
    root, p, listing = setup(tmp_path, monkeypatch)
    row, here = listing.data[2]["records"][0], listing.data[4]
    marker = row["instanceId"]
    with open_app(root, p, listing) as c:
        v = edit(c, {"revision": 0}, "update")
        key = v["snapshot"]["areas"][0]["id"]
        if choice == "select":
            v = edit(c, v, choice, action="include", areas=[key])
        else:
            v = edit(c, v, choice, area=key, status="finished", release="V7.5")
        row["instanceId"] = None
        if both:
            here["instanceId"] = None
        bad = edit(c, v, "update")
        assert bad == {**v, "issue": "incomplete", "revision": v["revision"] + 1}
        assert key not in bad["suggested"]
        edit(c, bad, "select", code=409, action="include", areas=[key])
    with open_app(root, p, listing) as c:
        assert request(c, "portfolio") == bad
        row["instanceId"] = here["instanceId"] = marker
        restored = edit(c, bad, "update")
        assert restored == {**v, "revision": bad["revision"] + 1}
        row["instanceId"] = here["instanceId"] = "another-instance"
        fresh = edit(c, restored, "update")
        new = fresh["snapshot"]["areas"][0]
        assert new["current"] and new["id"] != key and not fresh["issue"]
        assert new["id"] in fresh["suggested"] and fresh["milestones"] == v["milestones"]
        assert fresh["unavailable"] == ([key] if choice == "select" else [])
        answer = ask(c, fresh, "上线了吗？", new["id"])["answer"]
        assert "V7.5" not in answer and "尚未标为在做" in answer


def test_first_missing_instance_recovers_without_an_extra_candidate(tmp_path, monkeypatch):
    clock(monkeypatch, "2026-12-24 16:30")
    root, p, listing = setup(tmp_path, monkeypatch)
    row, here = listing.data[2]["records"][0], listing.data[4]
    marker = row["instanceId"]
    row["instanceId"] = here["instanceId"] = None
    with open_app(root, p, listing) as c:
        bad = edit(c, {"revision": 0}, "update")
        assert bad["issue"] == "incomplete" and not bad["snapshot"] and not bad["suggested"]
        assert refresh(c)["status"] == "candidate"
        row["instanceId"] = marker
        listed = edit(c, bad, "update")
        item = listed["snapshot"]["areas"][0]
        assert not listed["issue"] and not item["current"]
        chosen = edit(c, listed, "select", action="include", areas=[item["id"]])
        here["instanceId"] = marker
        restored = edit(c, chosen, "update")
        (only,) = restored["selected"]
        assert only["current"] and only["id"] == item["id"] and not restored["unavailable"]
        assert sum(a["independent"] for a in restored["snapshot"]["areas"]) == 1
        assert getcard(c)["status"] == "candidate"


def test_two_sources_fail_separately_then_recover_without_another_decision(tmp_path, monkeypatch):
    tm = clock(monkeypatch, "2026-12-24 16:30")
    monkeypatch.setattr(workspace, "now_ms", lambda: tm[0])
    root, p, listing = setup(tmp_path, monkeypatch)
    with open_app(root, p, listing) as c:
        active = decide(c, refresh(c), "follow")
        old = decide(c, active, "accept", "stage", "due", "next_step")
        old = decide(c, old, "ignore", "risk")
        v = edit(c, {"revision": 0}, "update")
        rain, leaf = [x["id"] for x in v["snapshot"]["areas"][1:3]]
        v = edit(c, v, "select", action="include", areas=[rain])
        v = edit(c, v, "finish", area=leaf, status="finished", release="V7.5")
        tm[0] = moment("2026-12-24 17:30")
        listing.data[2]["truncated"] = True
        bad = edit(c, v, "update")
        assert bad == {**v, "issue": "incomplete", "revision": v["revision"] + 1}
        assert getcard(c) == old
        for r in [ask(c, bad), ask(c, bad, "在做哪些？"), ask(c, bad, "上线了吗？", leaf)]:
            assert "上次保存" in r["answer"] and "2026-12-24 16:30" in r["evidence"]
        edit(c, bad, "finish", area=rain, code=409)
        p.fail = ReadIssue("unreadable")
        stale = refresh(c)
        assert stale["error"] == "unreadable" and stale["history"] == old["history"]
        q = reply(c, stale, "截止日期是什么？")
        assert "2026-08-20" in q["answer"] and "当前来源" not in q["evidence"]
        assert "2026-12-24 16:30" in q["evidence"]
        assert listing.calls == 2 and request(c, "portfolio") == bad
    tm[0] = moment("2026-12-25 00:02")
    with open_app(root, p, listing) as c:
        assert getcard(c) == stale
        partial = request(c, "portfolio")
        assert partial == {**bad, "suggested": []}
        assert "无法确认" in ask(c, partial)["answer"]
        listing.data[2]["truncated"] = False
        listing.data[2]["records"][1]["displayName"] = "雨线新版"
        latest = edit(c, partial, "update")
        assert not latest["issue"] and latest["selected"][0]["name"] == "雨线新版"
        assert latest["milestones"] == v["milestones"] and getcard(c) == stale
        p.fail = None
        set_source(p, 11, "- 截止日：未知。\n- 下一步：复核地图\n- 风险：待测量")
        recovered = refresh(c)
        assert not recovered["error"] and pending(recovered) == {"next_step"}
        assert recovered["saved"] == old["saved"] and recovered["history"] == old["history"]
        assert recovered["dismissed"] == ["risk"] and refresh(c) == recovered
        assert request(c, "portfolio") == latest and listing.calls == 3
