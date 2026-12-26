"""An equal filename, size and file clock do not identify a particular inbox."""

import pytest
from library_support import call, consent, grant
from test_library import sync_report
from test_research_replay import offline

from app.core.config import OWNER
from app.models.library import Source
from app.repositories.owned import writing

NAME = "记录.md"
A = "# 蓝松\n功率为 5 mW。"
B = "# 蓝松\n功率为 5 MW。"


def pair(user, tmp_path, reverse):
    boxes = [tmp_path / "east", tmp_path / "west"]
    for box in boxes:
        box.mkdir()
    grants = [grant(user, "reports", box) for box in boxes]
    files = [box / NAME for box in boxes]
    first, second = (1, 0) if reverse else (0, 1)
    sync_report(user, grants[first], files[first], 1, A, "added")
    sync_report(user, grants[second], files[second], 2, A, "duplicates")
    (card,) = call(user, "library")["items"]
    key = "library/" + card["id"]
    (old,) = call(user, key)["versions"]
    sync_report(user, grants[first], files[first], 2, B, "updated")
    return key, old["id"], grants[first], grants[second], files[second]


@pytest.mark.parametrize("reverse", [False, True])
def test_same_public_trace_cannot_label_a_specific_file_without_its_grant(paths, tmp_path, reverse):
    with offline(paths) as user:
        key, old, first, second, copy = pair(user, tmp_path, reverse)
        page = call(user, key)
        trace, other = page["sources"]
        assert trace == other and trace["locator"] == NAME
        assert page["body"] == B
        selected = call(user, key + "/evidence")
        assert all(r["relation"] == "unknown" for r in selected["sources"])
        assert len(selected["sources"]) == 2
        assert all(set(r) == {*trace, "relation"} for r in selected["sources"])
        assert all("east" not in str(r) and "west" not in str(r) for r in selected["sources"])

    with offline(paths) as user:
        route = key + "/evidence"
        for which, current, history in (
            (first, "supports", "historical"),
            (second, "historical", "supports"),
        ):
            options = {"source_id": which["id"], "version": page["version"]}
            now = call(user, route, **options)
            then = call(user, route, edition_id=old, **options)
            assert now["sources"] == [dict(trace, relation=current)]
            assert then["sources"] == [dict(trace, relation=history)]
            for view, expected in ((now, B), (then, A)):
                ref = view["body"]["edition_id"]
                assert call(user, key + "/versions/" + ref)["body"] == expected
            assert which["location"] not in str(now) and which["id"] not in str(now)

        restored = call(user, key, "PATCH", **consent(page), body=A)
        call(user, route, version=page["version"], source_id=first["id"], status=409)
        assert call(user, route, source_id=second["id"])["sources"] == [
            dict(trace, relation="supports")
        ]
        assert call(user, route, source_id=first["id"])["sources"] == [
            dict(trace, relation="historical")
        ]
        sync_report(user, second, copy, 3, "另一份独立报告。", "added")
        call(user, route, source_id=second["id"], status=404)
        remaining = call(user, key)
        assert remaining["version"] > restored["version"]
        assert remaining["body"] == A and len(remaining["sources"]) == 1
        assert call(user, route)["sources"] == [dict(trace, relation="historical")]
        call(user, key, "DELETE", **consent(remaining))
        call(user, route, source_id=first["id"], status=404)


def test_filter_is_owned_and_must_be_linked_to_this_entry(user, tmp_path):
    key, _, first, second, _ = pair(user, tmp_path, False)
    other = tmp_path / "unrelated"
    other.mkdir()
    unrelated = grant(user, "reports", other)
    route = key + "/evidence"
    call(user, route, source_id="bad", status=422)
    for value in ("0" * 32, unrelated["id"]):
        call(user, route, source_id=value, status=404)
    with writing(user.state.db) as db:
        src = db.get(Source, first["id"])
        assert src.owner_id == OWNER
        src.owner_id = "another"
    call(user, route, source_id=first["id"], status=404)
    (copy,) = call(user, route, source_id=second["id"])["sources"]
    assert copy["relation"] == "historical"
