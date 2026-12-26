"""One synthetic current workspace, with independent portfolio and progress decisions."""

from contextlib import contextmanager
from itertools import pairwise

import pytest
from sqlalchemy import event, func, select
from test_portfolio import Fake
from test_workspace import LOCALE, PREFIX, FakeProduct, login
from test_workspace_flow import api, reply
from test_workspace_origins import triple

from app.models.library import Project, ProjectEvent
from app.models.workspace import WorkspaceLink
from app.services import projects
from app.tools.documents import ReadIssue
from app.tools.workspace import parse_facts, summarize_sessions

CONTENT = "- 下一步：绘制地形\n- 截止日：2026-08-20\n- 风险：待测量"


def set_source(product, day, text=CONTENT, stage="2-6"):
    summary, flow, events = triple(day, text, stage=stage)
    facts = parse_facts(
        product.scope.name, summary.replace(LOCALE, product.scope.name, 1), flow, events
    )
    product.transform = lambda c: c.model_copy(update={"facts": facts})


def request(c, path, code=200, **kw):
    res = c.post(PREFIX + path, json=kw) if kw else c.get(PREFIX + path)
    assert res.status_code == code, (path, res.status_code, code)
    return res.json()


def getcard(c):
    return request(c, "state")["cards"][0]


def refresh(c):
    return request(c, "refresh", mode="current", confirm=True)["cards"][0]


def decide(c, card, action, *fields, code=200):
    params = dict(id=card["id"], version=card["version"], action=action, confirm=True)
    if fields:
        params["changes"] = [item["id"] for item in card["pending"] if item["field"] in fields]
    r = request(c, "review" if fields else "decide", code, **params)
    if code == 200:
        return r["cards"][0]


def edit(c, v, path, code=200, **kw):
    return request(c, "portfolio/" + path, code, revision=v["revision"], confirm=True, **kw)


@contextmanager
def open_app(root, product, listing):
    with api(product, root) as c:
        c.app.state.catalog.reader = listing
        login(c)
        yield c


def setup(tmp_path, monkeypatch):
    monkeypatch.delenv("SHIZHI_INSTANCE_DIR", raising=False)
    p = FakeProduct(name="晴页")
    set_source(p, 10)
    return tmp_path.resolve() / "review", p, Fake()


def pending(card):
    return {item["field"] for item in card["pending"]}


def assert_one_candidate(c):
    with c.app.state.db() as db:
        for model in (WorkspaceLink, Project):
            assert db.scalar(select(func.count()).select_from(model)) == 1


def test_same_millisecond_decisions_stay_in_order_before_history_limits(tmp_path, monkeypatch):
    root, p, listing = setup(tmp_path, monkeypatch)
    written = []

    def tie_events(mapper, connection, row):
        # Force the random key order to disagree with the actual decisions.
        row.created_at = 1_780_000_000_000
        row.id = f"{1000 - len(written):032x}"
        written.append((row.id, row.action))

    def check_history(c, card):
        with c.app.state.db() as db:
            link = db.get(WorkspaceLink, card["id"])
            events = projects.detail(db, link.owner_id, link.project_id).events
        latest = written[::-1]
        assert [(e.id, e.action) for e in events] == latest[:100]
        assert all(a.previous == b.current for a, b in pairwise(events))
        history = card["history"]
        assert [h["action"] for h in history] == [action for _, action in latest[:32]]
        assert history[0]["after"] == card["saved"]
        assert all(a["before"] == b["after"] for a, b in pairwise(history))

    event.listen(ProjectEvent, "before_insert", tie_events)
    try:
        with open_app(root, p, listing) as c:
            fields = ["stage", "next_step", "due", "risk"]
            card = decide(c, refresh(c), "follow")
            card = decide(c, card, "accept", *fields)
            check_history(c, card)
            assert [h["fields"] for h in card["history"][:4]] == [[f] for f in reversed(fields)]
            for _ in range(48):
                card = decide(c, decide(c, card, "pause"), "resume")
                if len(written) in (8, 34):
                    check_history(c, card)
            assert len(written) == 102
    finally:
        event.remove(ProjectEvent, "before_insert", tie_events)
    with open_app(root, p, listing) as c:
        assert getcard(c) == card
        check_history(c, card)


def test_session_evidence_is_current_without_expiring_preview(tmp_path, monkeypatch):
    root, p, listing = setup(tmp_path, monkeypatch)
    a = ("codex", "fictional-a", True)
    b = ("codex", "fictional-b", False)
    direct = ("codex", "fictional-b", True)
    activity = summarize_sessions([a])
    progress = p.transform
    p.transform = lambda capture: progress(capture).model_copy(update={"activity": activity})
    with open_app(root, p, listing) as c:
        preview = decide(c, refresh(c), "follow")

        def ask_from_first_page():
            latest = refresh(c)
            assert latest["version"] == preview["version"]
            assert latest["pending"] == preview["pending"]
            reads = p.calls
            res = reply(c, preview, "怎么识别的？")
            assert res["activity"] == latest["activity"] == activity.model_dump()
            assert res["observed_at"] == latest["observed_at"]
            assert "fictional-" not in str(res)
            assert getcard(c) == latest and p.calls == reads and not listing.calls
            return res["answer"]

        assert "Codex 1 个" in ask_from_first_page()
        activity = summarize_sessions([a, b], notices=["index_busy"])
        busy = ask_from_first_page()
        assert "已落盘" in busy and "Codex 2 个" in busy
        assert "1 个定位到当前产品" in busy and "1 个只定位到工作区" in busy
        activity = summarize_sessions([a, b])
        complete = ask_from_first_page()
        assert "已落盘" not in complete and "1 个只定位到工作区" in complete
        activity = summarize_sessions([a, direct])
        both = ask_from_first_page()
        assert "2 个定位到当前产品" in both and "只定位到工作区" not in both
        activity = summarize_sessions([b, a, direct, a])
        assert ask_from_first_page() == both
        activity = summarize_sessions(("codex", str(i), True) for i in range(10002))
        partial = ask_from_first_page()
        assert "10000" in partial and "不完整" in partial
        assert set(reply(c, preview, "下一步呢？")) == {"answer", "evidence"}
    with open_app(root, p, listing) as c:
        assert reply(c, preview, "会话依据")["answer"] == partial
        accepted = decide(c, preview, "accept", "next_step")
        assert accepted["saved"]["next_step"] == "绘制地形"
        paused = decide(c, accepted, "pause")
        reads = p.calls
        activity = summarize_sessions([])
        assert refresh(c) == paused and "上次核对" in reply(c, paused, "怎么识别的？")["answer"]
        assert p.calls == reads and not listing.calls


@pytest.mark.parametrize(
    "notices,words",
    [
        ([], ["未找到"]),
        (["index_off"], ["未开启"]),
        (["no_index"], ["没有可核对"]),
        (["unavailable"], ["无法核实"]),
        (["index_busy", "partial"], ["已落盘", "不完整", "已读部分"]),
    ],
)
def test_no_session_evidence_is_not_always_zero(tmp_path, monkeypatch, notices, words):
    root, p, listing = setup(tmp_path, monkeypatch)
    activity = summarize_sessions([], notices=notices)
    p.transform = lambda c: c.model_copy(update={"activity": activity})
    with open_app(root, p, listing) as c:
        text = reply(c, refresh(c), "识别依据")["answer"]
        assert all(word in text for word in words)
        if notices:
            assert "0 个" not in text and "本次索引中未找到" not in text


def test_same_workspace_independent_decisions_across_restarts(tmp_path, monkeypatch):
    root, p, listing = setup(tmp_path, monkeypatch)
    with open_app(root, p, listing) as c:
        assert request(c, "portfolio")["snapshot"] is None
        candidate = refresh(c)
        assert candidate["status"] == "candidate" and not candidate["pending"]
        assert not listing.calls
        hidden = decide(c, candidate, "hide")
        reads = p.calls
        listed = edit(c, {"revision": 0}, "update")
        area = next(a for a in listed["snapshot"]["areas"] if a["current"])
        assert area["name"] == candidate["name"]
        chosen = edit(c, listed, "select", action="include", areas=[area["id"]])
        assert refresh(c) == hidden and p.calls == reads
        candidate = decide(c, hidden, "restore")
        assert candidate["status"] == "candidate" and not candidate["pending"]
        assert request(c, "portfolio") == chosen
        reads = p.calls
        finished = edit(
            c, chosen, "finish", area=area["id"], status="finished", release="V5.2", released=True
        )
        assert getcard(c) == candidate and p.calls == reads and not finished["selected"]
        active = decide(c, candidate, "follow")
        decide(c, candidate, "follow", code=409)
        assert active["id"] == candidate["id"] and not any(active["saved"].values())
        assert pending(active) == {"stage", "risk", "due", "next_step"}
        adopted = decide(c, active, "accept", "next_step")
        ignored = decide(c, adopted, "ignore", "risk", "due")
        assert pending(ignored) == {"stage"} and ignored["saved"]["next_step"] == "绘制地形"
        assert not ignored["saved"]["risk"] and not ignored["saved"]["due"]
        assert request(c, "portfolio") == finished
        paused = decide(c, ignored, "pause")
        assert paused["status"] == "paused" and not paused["pending"]
        assert_one_candidate(c)
        reads = p.calls
    with open_app(root, p, listing) as c:
        assert getcard(c) == paused and request(c, "portfolio") == finished
        mark = finished["milestones"][0]
        renewed = edit(c, finished, "resume", area=area["id"], confirmed_at=mark["confirmed_at"])
        edit(c, finished, "resume", 409, area=area["id"], confirmed_at=mark["confirmed_at"])
        assert renewed["selected"] == [area] and renewed["milestones"][0]["resumed_at"]
        assert refresh(c) == paused
        decide(c, active, "accept", "due", code=409)
        assert p.calls == reads and listing.calls == 1
        resumed = decide(c, paused, "resume")
        assert resumed["saved"] == ignored["saved"] and pending(resumed) == {"stage"}
        assert resumed["dismissed"] == ignored["dismissed"]
        # Only the progress decision can make the ignored suggestions reviewable.
        reopened = decide(c, resumed, "reopen")
        assert pending(reopened) == {"stage", "risk", "due"} and not reopened["dismissed"]
        decide(c, active, "accept", "due", code=409)
        assert request(c, "portfolio") == renewed and listing.calls == 1
        assert_one_candidate(c)
    with open_app(root, p, listing) as c:
        assert getcard(c) == reopened
        assert request(c, "portfolio") == renewed
        assert_one_candidate(c)


@pytest.mark.parametrize("action", ["follow", "accept", "ignore"])
@pytest.mark.parametrize("change", ["new", "conflict", "failed"])
def test_source_rechecked_before_each_progress_decision(tmp_path, monkeypatch, action, change):
    root, p, listing = setup(tmp_path, monkeypatch)
    with open_app(root, p, listing) as c:
        first = refresh(c)
        v = edit(c, {"revision": 0}, "update")
        first = first if action == "follow" else decide(c, first, "follow")
        fields = [] if action == "follow" else ["next_step", "due"]
        if change == "failed":
            p.fail = ReadIssue("unreadable")
        else:
            set_source(
                p, 11, CONTENT.replace("08-20", "08-21"), stage="2-5" if change == "conflict" else "2-6"
            )
        decide(c, first, action, *fields, code=409)
        kept = getcard(c)
        assert kept["version"] > first["version"] and kept["status"] == first["status"]
        assert kept["history"] == first["history"] and kept["saved"] == first["saved"]
        assert not kept["dismissed"] and request(c, "portfolio") == v and listing.calls == 1
        if change != "new":
            assert not kept["pending"] and (kept["facts"]["conflicts"] or kept["error"])
    with open_app(root, p, listing) as c:
        assert getcard(c) == kept
        p.fail = None
        set_source(p, 12)
        recovered = refresh(c)
        assert recovered["id"] == first["id"] and recovered["history"] == first["history"]
        decide(c, first, action, *fields, code=409)
        assert_one_candidate(c)


@pytest.mark.parametrize("interruption", ["conflict", "unavailable", "pause"])
def test_interrupted_sources_cannot_reopen_ignored_fields(tmp_path, monkeypatch, interruption):
    root, p, listing = setup(tmp_path, monkeypatch)
    with open_app(root, p, listing) as c:
        active = decide(c, refresh(c), "follow")
        saved = decide(c, active, "accept", "stage")
        ignored = decide(c, saved, "ignore", "risk", "next_step", "due")
        if interruption == "conflict":
            # An incomplete report for another stage has no authority to retire
            # the user's earlier decisions, including the fields it omits.
            set_source(p, 11, "- 截止日：2026-08-21", stage="2-4")
        elif interruption == "unavailable":
            p.fail = ReadIssue("unreadable")
        else:
            decide(c, ignored, "pause")
        blocked = refresh(c)
        assert not blocked["pending"] and blocked["dismissed"] == ignored["dismissed"]
        decide(c, blocked, "reopen", code=409)
        # Rechecking a source may update the observation time only.
        checked = getcard(c)
        assert checked == {**blocked, "observed_at": checked["observed_at"]}
    with open_app(root, p, listing) as c:
        assert getcard(c) == checked
        p.fail = None
        set_source(p, 12)
        back = decide(c, blocked, "resume") if interruption == "pause" else refresh(c)
        assert not back["pending"] and back["dismissed"] == ignored["dismissed"]
        assert back["saved"] == saved["saved"]
        set_source(p, 13, CONTENT.replace("待测量", "道路封闭"))
        changed = refresh(c)
        assert pending(changed) == {"risk"} and set(changed["dismissed"]) == {"due", "next_step"}
        assert_one_candidate(c)
