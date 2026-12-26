"""A current inventory can conflict with a completion scope without being stale."""

import pytest
from test_workspace_consistency import edit, open_app, request, setup


def prepare(c, listing, case):
    groups, repos, spaces, *_ = listing.data
    # Give the sibling an independent repository so it can move or be hidden.
    sibling = spaces["records"][2]
    sibling["repoId"] = "leaf"
    repos.append(dict(id="leaf", hidden=False))
    groups[0]["sourceRepoIds"].append("leaf")
    v = edit(c, {"revision": 0}, "update")
    _, rain, leaf, _, other, *_ = v["snapshot"]["areas"]
    v = edit(c, v, "select", action="include", areas=[rain["id"]])
    before = v
    v = edit(
        c,
        v,
        "finish",
        area=(other if case == "other" else leaf)["id"],
        status="settled" if case == "settled" else "finished",
        release="V7.5",
        note="仅供原记录",
    )
    if case == "resumed":
        v = edit(c, v, "resume", area=leaf["id"], confirmed_at=v["milestones"][0]["confirmed_at"])
    if case in ("archived", "hidden", "moved"):
        if case == "archived":
            sibling["isArchived"] = True
        elif case == "hidden":
            repos[-1]["hidden"] = True
        else:
            groups[0]["sourceRepoIds"].remove("leaf")
            groups[1]["sourceRepoIds"].append("leaf")
            sibling["projectId"] = groups[1]["id"]
        v = edit(c, v, "update")
    return before, v, rain["id"], leaf["id"]


@pytest.mark.parametrize("case", ["finished", "settled", "archived", "hidden"])
def test_current_overlap_reports_scope_without_exposing_sibling(tmp_path, monkeypatch, case):
    root, product, listing = setup(tmp_path, monkeypatch)
    with open_app(root, product, listing) as c:
        old, v, rain, leaf = prepare(c, listing, case)
        calls = listing.calls
        args = dict(area=rain, project_wide=True, status="finished")
        stale = edit(c, old, "finish", 409, **args)
        assert stale["error"]["code"] == "stale_preview"
        if case in ("archived", "hidden"):
            unavailable = edit(c, v, "finish", 409, area=leaf, project_wide=True)
            assert unavailable["error"]["code"] == "area_unavailable"
        for _ in range(2):
            fault = edit(c, v, "finish", 409, **args)["error"]
            assert fault["code"] == "completion_overlap"
            message = fault["message"]
            assert "完成记录" in message and "整组" in message and "不勾选" in message
            assert all(
                word not in message
                for word in (leaf, "叶片", "V7.5", "仅供原记录", "归档", "隐藏", "暂时完成", "刷新")
            )
            assert request(c, "portfolio") == v
    with open_app(root, product, listing) as c:
        assert request(c, "portfolio") == v
        single = edit(c, v, "finish", area=rain, project_wide=False, status="finished")
        assert single["milestones"][:-1] == v["milestones"]
        mark = single["milestones"][-1]
        assert mark["area"] == rain and mark["group"] is None
        assert not single["selected"] and single["revision"] == v["revision"] + 1
        # When both the target and a sibling are covered, no second single
        # completion is possible, regardless of the snapshot iteration order.
        targets = [rain, leaf] if case in ("finished", "settled") else [rain]
        for target in targets:
            for wide in (False, True):
                fault = edit(c, single, "finish", 409, area=target, project_wide=wide)["error"]
                assert fault["code"] == "completion_overlap" and "不勾选" not in fault["message"]
        assert request(c, "portfolio") == single
        assert listing.calls == calls and not product.calls


@pytest.mark.parametrize("case", ["resumed", "other", "moved"])
def test_unrelated_history_does_not_block_group_completion(tmp_path, monkeypatch, case):
    root, product, listing = setup(tmp_path, monkeypatch)
    with open_app(root, product, listing) as c:
        _, v, rain, _ = prepare(c, listing, case)
        done = edit(c, v, "finish", area=rain, project_wide=True, status="finished")
        assert not done["selected"] and done["milestones"][:-1] == v["milestones"]
        mark = done["milestones"][-1]
        assert mark["group"] == v["snapshot"]["areas"][1]["group"] and mark["area"] == rain
        assert done["revision"] == v["revision"] + 1
        blocked = edit(c, done, "finish", 409, area=rain, project_wide=True)["error"]
        assert blocked["code"] == "completion_overlap" and "不勾选" not in blocked["message"]
        assert request(c, "portfolio") == done
