"""Moving a synthetic worktree never transfers its former project's decisions."""

import pytest
import test_portfolio as cases
from test_portfolio import OWNER, ask, choose, finish, update

from app.core.errors import AppError
from app.models.workspace import PortfolioRecord
from app.schemas.portfolio import Resume
from app.services.portfolio import Catalog, completed

service = cases.service


def separate(listing, *, entering=False):
    groups, repos, spaces, *_ = listing.data
    index, group = (4, 1) if entering else (1, 0)
    repos.append({"id": "e", "hidden": False})
    groups[group]["sourceRepoIds"].append("e")
    moving = spaces["records"][index]
    moving["repoId"] = "e"

    def move(destination):
        for item in groups:
            if "e" in item["sourceRepoIds"]:
                item["sourceRepoIds"].remove("e")
        if destination is not None:
            groups[destination]["sourceRepoIds"].append("e")
        moving["projectId"] = groups[destination]["id"] if destination is not None else None

    return move


def resume(c, view, a, mark):
    return c.resume(
        OWNER, Resume(revision=view.revision, confirm=True, area=a.id, confirmed_at=mark.confirmed_at)
    )


def reject(fn, *args):
    with pytest.raises(AppError) as failure:
        fn(*args)
    assert failure.value.status in (404, 409)


@pytest.mark.parametrize("target", [None, 1])
@pytest.mark.parametrize("wide", [True, False])
@pytest.mark.parametrize("same_name", [True, False])
def test_identity_after_leaving_project(service, target, wide, same_name):
    c = service
    move = separate(c.reader)
    if same_name:
        c.reader.data[0][1]["displayName"] = "工具箱"
    v = update(c)
    a, b = v.snapshot.areas[1:3]
    v = finish(
        c, choose(c, v, a, b), a, project_wide=wide, release="V8.5", released=True, note="原始记录"
    )
    mark = v.milestones[0]
    move(target)
    current = update(c)
    moved, peer = current.snapshot.areas[1:3]
    assert moved.id == a.id and moved.group != a.group
    assert current.milestones == [mark]
    reject(resume, c, v, a, mark)
    expected, unrelated = (peer, moved) if wide else (moved, peer)
    assert completed(current, expected) == mark and not completed(current, unrelated)
    assert ("V8.5" in ask(c, current, "上线了吗？", moved)) == (not wide)
    reject(resume, c, current, unrelated, mark)
    assert c.index(OWNER) == current
    if wide:
        current = choose(c, current, moved)
        assert current.milestones == [mark]
        assert [x.id for x in current.selected] == [moved.id]
        current = finish(c, current, moved, release="V1.2")
        assert [m.release for m in current.milestones] == ["V8.5", "V1.2"]
    result = resume(c, current, expected, mark)
    assert result.milestones[0].model_dump(exclude={"resumed_at"}) == mark.model_dump(
        exclude={"resumed_at"}
    )
    assert result.milestones[0].resumed_at
    assert "V8.5" in ask(c, result, "上次版本？", expected)
    assert "V8.5" not in ask(c, result, "上次版本？", unrelated)
    assert Catalog(c.db, None, c.reader).index(OWNER) == result and c.reader.calls == 2


def enter_finished(c):
    move = separate(c.reader, entering=True)
    v = update(c)
    a, b = v.snapshot.areas[4], v.snapshot.areas[2]
    saved = finish(c, choose(c, v, a, b), b, project_wide=True, status="finished", release="V8.5")
    move(0)
    moved = update(c)
    return moved, moved.snapshot.areas[4], saved.milestones[0], move


def test_already_selected_workspace_enters_finished_project(service):
    c = service
    v, a, m, _ = enter_finished(c)
    assert not v.selected and completed(v, a) == m
    assert "还没有确认" in ask(c, v, "在做哪些？")
    reject(choose, c, v, a)
    result = resume(c, v, a, m)
    assert result.selected == [a] and "有 1 项" in ask(c, result, "在做哪些？")
    assert "V8.5" in ask(c, result, "上次版本？", a)
    reject(resume, c, result, a, m)
    assert update(c).selected == [a]


def test_unrelated_updates_keep_original_work_choice_without_resuming_project(service):
    c = service
    v, a, m, move = enter_finished(c)
    other = v.snapshot.areas[5]
    v = choose(c, v, other)
    v = finish(c, v, other)
    assert not v.selected and v.milestones[0] == m
    move(1)
    v = update(c)
    assert v.selected == [v.snapshot.areas[4]] and v.selected[0].id == a.id
    assert v.milestones[0] == m and completed(v, v.snapshot.areas[2]) == m


@pytest.mark.parametrize("missing", [True, False])
def test_legacy_duplicate_selection_is_read_once_without_writing_on_open(service, missing):
    c = service
    v, a, m, _ = enter_finished(c)
    fresh = resume(c, v, a, m)
    if missing:
        c.reader.data[2]["records"][4]["instanceId"] = "different"
        fresh = update(c)
    with c.db() as db:
        row = db.get(PortfolioRecord, OWNER)
        row.selected = [a.model_dump(), a.model_dump()]
        db.commit()
    reopened = Catalog(c.db, None, c.reader)
    result = reopened.index(OWNER)
    assert result.revision == fresh.revision and result.milestones == fresh.milestones
    assert result.selected == [a] and result.unavailable == ([a.id] if missing else [])
    assert "有 1 项" in ask(reopened, result, "在做哪些？")
    assert "有 1 项" in ask(reopened, result, "全部项目")
    with c.db() as db:
        assert len(db.get(PortfolioRecord, OWNER).selected) == 2
    assert not choose(reopened, result, a, remove=True).selected


@pytest.mark.parametrize("same_time", [True, False])
def test_moving_a_locally_finished_area_into_a_finished_group_never_reopens_both(
    service, monkeypatch, same_time
):
    c = service
    move = separate(c.reader, entering=True)
    v = update(c)
    a, peer = v.snapshot.areas[4], v.snapshot.areas[2]
    group = finish(c, v, peer, project_wide=True, release="V8")
    stamp = group.milestones[0].confirmed_at
    monkeypatch.setattr("app.services.portfolio.now_ms", lambda: stamp + int(not same_time))
    local = finish(c, group, a, release="V2")
    move(0)
    view = update(c)
    answer = ask(c, view, "现在的版本是什么？", a)
    assert "V2" in answer and "V8" in answer and "工作区" in answer and "项目" in answer
    assert "V2" not in ask(c, view, "现在的版本是什么？", peer)
    for m in local.milestones:
        reject(resume, c, view, a, m)
    assert c.index(OWNER) == view
    one = resume(c, view, peer, local.milestones[0])
    assert [x.id for x in one.selected] == [peer.id] and completed(
        one, one.snapshot.areas[4]
    ) == local.milestones[1]
    both = resume(c, one, a, local.milestones[1])
    assert [x.id for x in both.selected] == [peer.id, a.id]
