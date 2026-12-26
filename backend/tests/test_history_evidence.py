"""Historical question evidence must survive later edits and source answers."""

import pytest
from library_support import call, consent, grant, sync
from test_research_replay import A, B, C, answer, export, offline, question


@pytest.mark.parametrize("kind", ["orca_export", "grok_export"])
@pytest.mark.parametrize("missing", ["no_answer", "ambiguous"])
def test_title_only_snapshot_preserves_missing_answer_after_personal_edit(
    paths, tmp_path, kind, missing
):
    path = tmp_path / "sample.json"
    tied = missing == "ambiguous"
    conflict = [answer(3, A), answer(3, B, ref="b")] if tied else []
    export(path, question(), *conflict)
    with offline(paths) as user:
        source = grant(user, kind, path)
        assert sync(user, source, "partial" if tied else "done")["missing"] == 1
        (card,) = call(user, "library")["items"]
        assert card["missing"] == missing
        route = "library/" + card["id"]
        versions = route + "/versions/"
        (initial,) = call(user, route)["versions"]
        titled = call(user, route, "PATCH", **consent(card), title="虚构砂样对照")
        (manual,) = [v for v in titled["versions"] if v["reason"] == "manual"]
        selected = call(user, versions + manual["id"])
        assert selected["title"] == titled["title"] and selected["body"] == ""

        def read_snapshot(client, current):
            proof = call(
                client, route + "/evidence", version=current["version"], edition_id=manual["id"]
            )
            assert proof["edition_id"] == manual["id"]
            assert call(client, versions + manual["id"]) == selected
            assert proof["title"] == {"kind": "manual", "edition_id": manual["id"]}
            assert call(client, versions + proof["title"]["edition_id"])["title"] == selected["title"]
            assert call(client, versions + proof["body"]["edition_id"])["body"] == ""
            (trace,) = proof["sources"]
            assert trace["relation"] == "unknown"
            return proof["body"]

        before = read_snapshot(user, titled)
        edited = call(user, route, "PATCH", **consent(titled), body=C)
        after = read_snapshot(user, edited)

    with offline(paths) as user:
        export(path, question(), answer(9, B), mtime=101)
        assert sync(user, source)["updated"] == 1
        latest = call(user, route)
        assert latest["body"] == C
        (received,) = [v for v in latest["versions"] if v["reason"] == "answer"]
        assert call(user, versions + received["id"])["body"] == B
        reopened = read_snapshot(user, latest)

    # Empty personal bodies are rejected. This field can only come from the unanswered source.
    assert before == {"kind": "missing", "edition_id": initial["id"]}
    assert after == reopened == before
