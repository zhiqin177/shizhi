"""Only a view of the current conflicting proposals authorizes a decision."""

import pytest
from library_support import call, grant, sync
from test_progress import (
    decide,
    detail,
    legacy_pending,
    progress_inputs,
    propose,
    stored_changes,
    supporting,
)
from test_reading_index import timeline
from test_research_replay import offline


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("action", ["accept", "edit", "ignore"])
def test_unseen_conflict_blocks_old_form_but_fresh_decision_works(user, tmp_path, reverse, action):
    p, main, drop = progress_inputs(user, tmp_path)
    left, right = (drop, main) if reverse else (main, drop)
    propose(user, left, 12, "截止日：2026-08-22", "阶段：打样")
    old = detail(user, p)
    [seen] = old["changes"]
    propose(user, right, 13, "截止日：未定", "风险：缺稿")
    current = detail(user, p)
    assert current["version"] == old["version"]
    assert current["due"] == p["due"] and current["pending"] == 2
    patch = {"progress": {"due": "2026-08-28"}} if action == "edit" else {}
    response = decide(user, old, action, change=seen, status=409, **patch)
    assert response["error"]["code"] == "stale_version" and detail(user, p) == current
    view = timeline(user, p)
    assert view["changes"] == current["changes"]
    assert view["changes"][0]["evidence"][0]["kind"] == "progress_file"
    picked = supporting(current, **seen["fields"])
    assert seen["id"] == picked["id"] and seen["version"] != picked["version"]
    assert 0 < picked["version"] < 2**53
    result = decide(user, current, action, change=picked, **patch)
    assert result["due"] == {"accept": "2026-08-22", "edit": "2026-08-28", "ignore": p["due"]}[action]
    assert result["pending"] == 1
    kept = decide(user, result, "ignore")
    assert not kept["pending"] and kept["due"] == result["due"]


def test_change_to_rival_or_its_evidence_and_disappearance(paths, tmp_path):
    with offline(paths) as user:
        p, main, drop = progress_inputs(user, tmp_path)
        propose(user, main, 12, "截止日：2026-08-22")
        propose(user, drop, 13, "截止日：2026-08-23")
        first = detail(user, p)
        propose(user, drop, 14, "截止日：2026-08-23")
        refreshed = detail(user, p)
        assert refreshed["changes"][0]["evidence"] == first["changes"][0]["evidence"]
        decide(user, first, status=409)
        propose(user, drop, 15, "截止日：2026-08-24")
        altered = detail(user, p)
        decide(user, refreshed, status=409)
    with offline(paths) as user:
        assert timeline(user, p)["changes"] == altered["changes"]
        propose(user, drop, 16, "截止日：2026-08-20")
        alone = detail(user, p)
        assert alone["pending"] == 1
        decide(user, alone, change=altered["changes"][0], status=409)
        assert decide(user, alone)["due"] == "2026-08-22"


def test_unrelated_field_and_other_projects_do_not_block(user, tmp_path):
    p, main, drop = progress_inputs(user, tmp_path)
    propose(user, main, 12, "截止日：2026-08-22")
    old = detail(user, p)
    propose(user, drop, 13, "风险：待走访")
    path = tmp_path / "无关项目"
    path.mkdir()
    _, other, _ = progress_inputs(user, path)
    propose(user, other, 14, "截止日：2026-08-24")
    assert old["changes"][0] == supporting(detail(user, p), due="2026-08-22")
    saved = decide(user, old)
    assert saved["due"] == "2026-08-22" and saved["pending"] == 1
    assert supporting(saved, risk="待走访")


def test_legacy_combined_sources_require_current_conflict_view(user, tmp_path, monkeypatch):
    p, _, _ = legacy_pending(user, tmp_path, monkeypatch)
    old = detail(user, p)
    path = tmp_path / "另一处.md"
    path.write_text("更新日期：2026-05-16\n风险：要改期")
    sync(user, grant(user, "progress_file", path, p["id"]))
    rows = stored_changes(user, p)
    current = detail(user, p)
    assert current["pending"] == 3
    target = supporting(current, risk="等回访")
    assert len(target["evidence"]) == 2
    decide(user, old, change=supporting(old, risk="等回访"), status=409)
    assert rows == stored_changes(user, p)
    after = decide(user, current, change=target)
    assert after["risk"] == "等回访" and after["provenance"]["risk"] == target["evidence"]
    assert len(after["changes"]) == 2 and call(user, "projects")["projects"][0]["pending"] == 2
