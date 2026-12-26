"""Synthetic portfolio volume probes. Times are observations, never pass criteria."""

from statistics import median
from time import perf_counter

import pytest

from app.models.workspace import CaptureBase, PortfolioRecord
from app.repositories.database import database
from app.repositories.owned import writing
from app.schemas.portfolio import Milestone, PortfolioQuestion, Resume
from app.services import portfolio
from app.tools.orca_catalog import LIMIT

NOW = 1782626400000
OWNER = "synthetic-test"


def no_source(*args):
    raise AssertionError("reading or asking must use only the stored inventory")


def sample(n, mode):
    groups = [dict(id=f"{j + 100:064x}", name=f"绘图组{j}") for j in range((n + 3) // 4)]
    areas = []
    marks = []
    expected = []
    for i in range(n):
        parent = groups[i // 4]
        area = dict(
            id=f"{n + i:064x}",
            name=f"分区{i}",
            group=parent["id"],
            parent=parent["name"],
            last=NOW - 60000,
        )
        areas.append(area)
        if i % 2 and mode != "empty":
            entry = dict(
                area=area["id"],
                name=area["name"],
                confirmed_at=NOW - n + i,
                release="V3.2",
                status="finished",
                released=True,
            )
            if mode == "resumed":
                entry["resumed_at"] = NOW
            marks.append(entry)
            if mode == "active":
                continue
        expected.append(area["id"])
    return dict(groups=groups, areas=areas, observed=NOW), marks, expected


@pytest.mark.parametrize("mode", ["empty", "active", "resumed"])
def test_reopened_scale(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(portfolio, "now_ms", lambda: NOW)
    n = LIMIT
    snap, marks, expected = sample(n, mode)
    db_path = tmp_path.resolve()
    with database(db_path) as factory:
        CaptureBase.metadata.create_all(factory.kw["bind"])
        with writing(factory) as db:
            db.add(
                PortfolioRecord(
                    owner_id=OWNER,
                    revision=13,
                    snapshot=snap,
                    milestones=marks,
                    selected=[],
                    dismissed=[],
                )
            )
    query = PortfolioQuestion(
        revision=13, area=snap["areas"][1]["id"], question="这个工作区当前状态是什么？"
    )
    reads, asks = [], []
    with database(db_path) as factory:
        catalog = portfolio.Catalog(factory, None, no_source)
        for _ in range(3):
            start = perf_counter()
            view = catalog.index(OWNER)
            reads.append(round((perf_counter() - start) * 1000, 2))
            start = perf_counter()
            answer = catalog.ask(OWNER, query).answer
            asks.append(round((perf_counter() - start) * 1000, 2))
            assert view.revision == 13 and not view.selected and not view.unavailable
            assert view.suggested == expected
            assert view.snapshot.model_dump(exclude_unset=True) == snap
            assert len(view.milestones) == len(marks)
            assert [m.model_dump(exclude_unset=True) for m in view.milestones] == marks
            if mode == "active":
                assert "已完成" in answer and "V3.2" in answer
            else:
                assert "尚未标为在做" in answer and "V3.2" not in answer
        print(
            mode,
            n,
            len(marks),
            len(expected),
            "index",
            reads,
            "ask",
            asks,
            "median",
            median(reads),
            median(asks),
            flush=True,
        )
        if mode == "resumed":
            old = catalog.ask(OWNER, query.model_copy(update={"question": "上次版本是什么？"}))
            assert "V3.2" in old.answer and "已重新开始" in old.answer


def test_mixed_snapshot_preserves_order_decisions_and_separate_id_spaces(monkeypatch):
    monkeypatch.setattr(portfolio, "now_ms", lambda: NOW)
    snap, _, _ = sample(80, "empty")
    areas = snap["areas"]
    # A workspace key may equal an unrelated project key. The original
    # entry point (12) has moved, and workspace 1 has two active scopes.
    assert areas[20]["id"] == areas[0]["group"]
    marks = [
        dict(area=areas[12]["id"], group=areas[0]["group"], name="旧项目名", confirmed_at=1),
        dict(area=areas[1]["id"], name="旧工作区", confirmed_at=2, release="V2"),
        dict(area=areas[4]["id"], name="初始", confirmed_at=0, resumed_at=0),
        dict(area=areas[6]["id"], name="保留", confirmed_at=4),
        dict(area=areas[6]["id"], name="其他旧版", confirmed_at=5, resumed_at=6),
    ]
    areas[7]["hidden"] = True
    areas[9]["archived"] = True
    areas[10].update(independent=True, group=None, parent=None)
    areas[14]["last"] = 0
    areas[15]["last"] = NOW - 86400000
    missing = dict(areas[0], id="f" * 64)
    selected = [areas[1], areas[12], areas[7], areas[12], missing, areas[5]]
    ignored = [areas[i]["id"] for i in (19, 13, 11)]
    row = PortfolioRecord(
        owner_id=OWNER,
        revision=8,
        snapshot=snap,
        issue="offline",
        milestones=marks,
        selected=selected,
        dismissed=ignored,
    )
    view = portfolio.view_of(row)
    assert view.issue == "offline" and view.revision == 8
    assert [a.id for a in view.selected] == [
        areas[12]["id"],
        areas[7]["id"],
        missing["id"],
        areas[5]["id"],
    ]
    assert view.unavailable == [areas[7]["id"], missing["id"]]
    assert view.suggested == [areas[i]["id"] for i in (4, 8, 16, 17, 18, *range(20, 80))]
    assert [m.model_dump(exclude_unset=True) for m in view.milestones] == marks
    assert view.snapshot.model_dump(exclude_unset=True) == snap
    assert row.selected == selected and row.dismissed == ignored
    index = portfolio._CompletionIndex(view.milestones)
    for area in view.snapshot.areas:
        assert index.holds(area) == (portfolio.completed(view, area) is not None)


def test_owner_and_revision_do_not_share_completion_state(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio, "now_ms", lambda: NOW)
    snap, marks, expected = sample(8, "active")
    with database(tmp_path.resolve()) as factory:
        CaptureBase.metadata.create_all(factory.kw["bind"])
        with writing(factory) as db:
            for owner, history in ((OWNER, marks), ("peer", [])):
                db.add(
                    PortfolioRecord(
                        owner_id=owner,
                        revision=13,
                        snapshot=snap,
                        milestones=history,
                        selected=[],
                        dismissed=[],
                    )
                )
        catalog = portfolio.Catalog(factory, None, no_source)
        all_ids = [a["id"] for a in snap["areas"]]
        assert catalog.index(OWNER).suggested == expected
        assert catalog.index("peer").suggested == all_ids
        assert catalog.index(OWNER).suggested == expected
        card = catalog.resume(
            OWNER,
            Resume(
                revision=13, confirm=True, area=marks[0]["area"], confirmed_at=marks[0]["confirmed_at"]
            ),
        )
        assert card.revision == 14 and card.selected[0].id == marks[0]["area"]
        assert card.milestones[0].resumed_at and len(card.milestones) == len(marks)
        assert catalog.index(OWNER) == card and catalog.index("peer").suggested == all_ids


def test_view_does_not_scan_history_for_each_workspace(monkeypatch):
    monkeypatch.setattr(portfolio, "now_ms", lambda: NOW)
    snap, marks, expected = sample(1000, "resumed")
    row = PortfolioRecord(
        owner_id=OWNER, revision=13, snapshot=snap, milestones=marks, selected=[], dismissed=[]
    )
    calls = 0
    original = Milestone.holds

    def count(mark, area):
        nonlocal calls
        calls += 1
        return original(mark, area)

    monkeypatch.setattr(Milestone, "holds", count)
    assert portfolio.view_of(row).suggested == expected
    # Guard against a nested scan without depending on the computer's speed.
    assert calls <= len(snap["areas"]) + len(marks)
