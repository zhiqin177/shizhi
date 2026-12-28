"""A personal answer may support an exact local note without becoming an original answer."""

import pytest
from library_support import call, consent
from sqlalchemy import select
from test_organizer import seed
from test_reading import ROOT, save
from test_reading_feed import detail
from test_reading_notes import add, show

from app.models.library import Edition, Entry
from app.repositories.owned import writing

TEXT = "虚构示例。\n🪴本人复核了声母。"
QUOTE = "本人复核了声母。"


def change(user, row, **updates):
    return call(user, "library/" + row["id"], "PATCH", **consent(row), **updates)


def reference(opened):
    item = opened["item"]
    return {
        "id": item["id"],
        "version": item["version"],
        "edition_id": opened["entry_evidence"]["body"]["edition_id"],
        "start": TEXT.index(QUOTE),
        "end": len(TEXT),
    }


def reject(user, ref):
    call(user, ROOT, "POST", 409, confirm=True, reference=ref, expected_quote=QUOTE)


def test_manual_fill_in_pins_only_the_current_verified_edition_and_never_changes_the_gap(user):
    row = seed(user, question=True, text="")
    key = "entry:" + row["id"]
    original = detail(user, key)
    assert original["body_kind"] == "missing" and original["item"]["missing"]
    old = reference(original)
    reject(user, old)
    corrected = change(user, row, body=TEXT)
    opened = detail(user, key, version=corrected["version"])
    assert opened["body_kind"] == "manual" and not opened["item"]["missing"]
    assert not any(s["relation"] == "supports" for s in opened["entry_evidence"]["sources"])
    ref = reference(opened)
    assert ref["edition_id"] != old["edition_id"]
    reject(user, old)
    reject(user, ref | {"edition_id": old["edition_id"]})
    pin = save(user, ref, expected_quote=QUOTE)
    result = call(user, pin, version=1)
    assert result["kind"] == "manual" and result["span"]["quote"] == QUOTE
    assert result["reference"] == ref and result["span"]["utf16_start"] == ref["start"] + 1
    note = add(user, pin, thought="后续核实条件。")
    assert show(user, note)["pin"] == result
    saved = change(user, corrected, favorite=True)
    assert show(user, note)["pin"]["current_version"] == saved["version"]
    reject(user, ref)
    with user.state.db() as db:
        entry = db.get(Entry, row["id"])
        assert entry.missing == "no_answer" and not entry.body
        assert not db.get(Edition, old["edition_id"]).body
    change(user, saved, body=TEXT + "条件已更新。")
    call(user, pin, version=1, status=409)
    unavailable = show(user, note)
    assert unavailable["status"] == "unavailable" and unavailable["pin"] is None
    assert unavailable["thought"] == "后续核实条件。" and QUOTE not in str(unavailable)
    assert not user.calls and not user.accounts.calls


@pytest.mark.parametrize(
    "fault", ["title_only", "lost_edition", "edition_mismatch", "blank", "not_question", "other_owner"]
)
def test_invalid_fill_ins_never_authorize_a_selection(user, fault):
    row = seed(user, question=True, text="")
    change(
        user, row, **({"title": "为什么语音识别会漏字？"} if fault == "title_only" else {"body": TEXT})
    )
    ref = reference(detail(user, "entry:" + row["id"]))
    with writing(user.state.db) as db:
        entry = db.get(Entry, row["id"])
        edition = db.get(Edition, ref["edition_id"])
        if fault == "lost_edition":
            db.delete(edition)
        elif fault == "edition_mismatch":
            edition.body = TEXT + "另一版本。"
        elif fault == "blank":
            entry.edits = {"body": "   "}
            edition.body = "   "
        elif fault == "not_question":
            entry.category = "report"
        elif fault == "other_owner":
            edition.owner_id = "another"
    reject(user, ref)
    assert not call(user, ROOT)
    with user.state.db() as db:
        assert db.scalar(select(Entry.missing)) == "no_answer"
