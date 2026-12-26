"""Only the local ledger is exercised. Authentication and route validation are separate."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.task_receipts import TaskReceipt
from app.services.task_receipts import accept, detail, dispute, progress, resolve

SCOPE = ("owner-a", "fictional")
OTHER = ("owner-b", "fictional")


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    TaskReceipt.__table__.create(engine)
    with Session(engine, autoflush=False) as session:
        yield session
    engine.dispose()


def test_out_of_order_late_total_duplicate_and_unmodified_text(db):
    empty = progress(db, *SCOPE)
    assert empty["total"] is None and empty["missing"] == [] and not empty["complete"]
    third = accept(db, *SCOPE, 3, None, "  甲\n乙  ", "原件 03")
    assert third["missing"] == [1, 2] and third["total"] is None
    assert detail(db, *SCOPE, 3) == {"part": 3, "quote": "  甲\n乙  ", "locator": "原件 03"}
    accept(db, *SCOPE, 1, None, "一", "1")
    unknown = accept(db, *SCOPE, 2, None, "二", "2")
    assert unknown["missing_count"] == 0 and not unknown["complete"]
    done = accept(db, *SCOPE, 2, 3, "二", "2")
    assert done["received"] == 3 and done["complete"] and not done["duplicate"]
    assert done["version"] > unknown["version"]
    for total in [3, None]:
        assert accept(db, *SCOPE, 2, total, "二", "2") == dict(done, duplicate=True)


def test_page_covers_holes_and_outside_conflicts_without_leaking_content(db):
    first = accept(db, *SCOPE, 201, 201, "第 201 片", "原件 201")
    assert first["missing_count"] == 200 and first["missing"] == list(range(1, 101))
    later = accept(db, *SCOPE, 10000, 10000, "第 10000 片", "原件末")
    assert later["conflicts"] == 1 and later["conflict_parts"] == []
    cursor = 0
    missing, conflicts = [], []
    while cursor is not None:
        page = progress(db, *SCOPE, cursor, 97)
        assert page["version"] == later["version"] and page["received"] == 1
        assert len(page["missing"]) <= 97 and "原件" not in str(page)
        conflicts.extend(page["conflict_parts"])
        missing.extend(page["missing"])
        cursor = page["next_after"]
    assert missing == list(range(1, 201)) and conflicts == [10000]
    assert progress(db, *SCOPE, 10000)["next_after"] is None


def test_scope_uniqueness_and_isolation(db):
    accept(db, *SCOPE, 1, 1, "甲", "甲处")
    accept(db, *OTHER, 1, 2, "乙", "乙处")
    accept(db, SCOPE[0], "different", 1, 1, "丙", "丙处")
    accept(db, *SCOPE, 1, 1, "甲二", "甲处")
    assert detail(db, *OTHER, 1)["quote"] == "乙"
    assert detail(db, SCOPE[0], "different", 1)["quote"] == "丙"
    assert progress(db, *OTHER)["conflicts"] == 0
    with pytest.raises(AppError) as caught:
        dispute(db, *OTHER, 1)
    assert caught.value.status == 404
    db.add(TaskReceipt(owner_id=SCOPE[0], task_id=SCOPE[1], part=1, quote="重复号", locator="1"))
    with pytest.raises(IntegrityError):
        db.flush()


@pytest.mark.parametrize(
    ("new", "location", "choice"),
    [("修订", "原址", "original"), ("原话", "新址", "incoming"), ("修订", "新址", "incoming")],
)
def test_competing_content_or_location_stops_entire_task(db, new, location, choice):
    accept(db, *SCOPE, 1, 2, "原话", "原址")
    accept(db, *SCOPE, 2, 2, "无争议", "2")
    update = accept(db, *SCOPE, 1, 2, new, location)
    assert update["conflict"] and not update["complete"] and update["received"] == 2
    with pytest.raises(AppError) as caught:
        detail(db, *SCOPE, 2)
    assert caught.value.status == 409
    expected = dispute(db, *SCOPE, 1)
    assert expected["original"] == dict(total=2, quote="原话", locator="原址")
    assert expected["incoming"] == dict(total=2, quote=new, locator=location)
    assert accept(db, *SCOPE, 1, 2, new, location)["duplicate"]
    assert accept(db, *SCOPE, 1, 2, "原话", "原址")["duplicate"]
    with pytest.raises(AppError) as caught:
        accept(db, *SCOPE, 1, 2, "第三版", "三")
    assert caught.value.status == 409 and dispute(db, *SCOPE, 1) == expected
    answer = resolve(db, *SCOPE, 1, choice, expected["version"])
    assert answer["complete"] and not answer["conflict"] and answer["version"] > expected["version"]
    assert detail(db, *SCOPE, 1) == {
        "part": 1,
        "quote": expected[choice]["quote"],
        "locator": expected[choice]["locator"],
    }
    for candidate in [expected["original"], expected["incoming"]]:
        assert accept(db, *SCOPE, 1, **candidate) == dict(answer, duplicate=True)


def test_task_wide_revision_rejects_stale_and_invalid_decisions(db):
    accept(db, *SCOPE, 1, 2, "首版", "1")
    before = accept(db, *SCOPE, 1, 2, "次版", "1")
    accept(db, *SCOPE, 2, 2, "另一片", "2")
    page = accept(db, *SCOPE, 2, 2, "另一片修订", "2")
    assert page["conflicts"] == 2 and page["conflict_parts"] == [1, 2]
    for version in [before["version"], True, None]:
        with pytest.raises(AppError) as caught:
            resolve(db, *SCOPE, 1, "incoming", version)
        assert caught.value.code == "stale_preview"
    with pytest.raises(AppError) as caught:
        resolve(db, *SCOPE, 1, "maybe", page["version"])
    assert caught.value.status == 400
    current = resolve(db, *SCOPE, 1, "original", page["version"])
    assert current["conflicts"] == 1 and not current["complete"]
    with pytest.raises(AppError) as caught:
        resolve(db, *SCOPE, 2, "incoming", page["version"])
    assert caught.value.status == 409
    assert resolve(db, *SCOPE, 2, "incoming", current["version"])["complete"]


def test_reject_extra_without_creating_an_accepted_part_then_recover(db):
    accept(db, *SCOPE, 1, 1, "一", "甲")
    extra = accept(db, *SCOPE, 2, None, "错误追加", "乙")
    assert extra["conflict"] and extra["received"] == 1 and not extra["complete"]
    assert dispute(db, *SCOPE, 2)["original"] is None
    with pytest.raises(AppError) as caught:
        resolve(db, *SCOPE, 2, "incoming", extra["version"])
    assert caught.value.code == "receipt_total_conflict"
    kept = resolve(db, *SCOPE, 2, "original", extra["version"])
    assert kept["complete"] and kept["total"] == kept["received"] == 1
    assert accept(db, *SCOPE, 2, None, "错误追加", "乙") == dict(kept, duplicate=True)
    with pytest.raises(AppError) as caught:
        detail(db, *SCOPE, 2)
    assert caught.value.status == 404
    fixed = accept(db, *SCOPE, 2, 2, "经核对的追加", "乙")
    updated = resolve(db, *SCOPE, 2, "incoming", fixed["version"])
    assert updated["complete"] and updated["total"] == updated["received"] == 2


@pytest.mark.parametrize("initial", [None, 4])
def test_total_cannot_silently_drop_accepted_part(db, initial):
    accept(db, *SCOPE, 4, initial, "末片", "4")
    disputed = accept(db, *SCOPE, 1, 3, "首片", "1")
    assert disputed["conflict"] and disputed["missing"] == [1, 2, 3]
    with pytest.raises(AppError) as caught:
        resolve(db, *SCOPE, 1, "incoming", disputed["version"])
    assert caught.value.status == 409
    resolve(db, *SCOPE, 1, "original", disputed["version"])
    assert detail(db, *SCOPE, 4)["quote"] == "末片"
    corrected = accept(db, *SCOPE, 1, 4, "首片", "1")
    assert corrected["missing"] == [2, 3] and not corrected["conflict"]


def test_total_revision_does_not_reopen_on_previous_exact_replay(db):
    accept(db, *SCOPE, 1, 2, "一", "1")
    accept(db, *SCOPE, 2, 2, "二", "2")
    extra = accept(db, *SCOPE, 3, 3, "三", "3")
    completed = resolve(db, *SCOPE, 3, "incoming", extra["version"])
    assert completed["complete"] and completed["total"] == 3
    for part, quote in [(1, "一"), (2, "二")]:
        assert accept(db, *SCOPE, part, 2, quote, str(part)) == dict(completed, duplicate=True)


def test_restart_preserves_conflict_rejection_and_rollbacks(tmp_path):
    url = f"sqlite:///{tmp_path / 'ledger.db'}"
    engine = create_engine(url)
    TaskReceipt.__table__.create(engine)
    with Session(engine) as db:
        accept(db, *SCOPE, 1, 1, "一", "甲")
        pending = accept(db, *SCOPE, 1, 1, "二", "乙")
        db.commit()
    engine.dispose()
    engine = create_engine(url)
    with Session(engine) as db:
        assert dispute(db, *SCOPE, 1)["version"] == pending["version"]
        resolve(db, *SCOPE, 1, "original", pending["version"])
        db.rollback()
        assert dispute(db, *SCOPE, 1)["incoming"]["locator"] == "乙"
        saved = resolve(db, *SCOPE, 1, "incoming", pending["version"])
        db.commit()
    engine.dispose()
    engine = create_engine(url)
    with Session(engine) as db:
        assert detail(db, *SCOPE, 1)["quote"] == "二"
        assert accept(db, *SCOPE, 1, 1, "一", "甲") == dict(saved, duplicate=True)
    engine.dispose()


def test_validation_and_exact_boundaries(db):
    for part, total in [(0, 1), (True, 1), (1, False), (2, 1), (1, 10001), (10001, None), ("1", 1)]:
        with pytest.raises(AppError):
            accept(db, *SCOPE, part, total, "原句", "位置")
    for after, limit in [(-1, 10), (10001, 10), (0, 101), (False, 3), (1, 0)]:
        with pytest.raises(AppError):
            progress(db, *SCOPE, after, limit)
    for quote, locator in [
        (" ", "1"),
        ("甲\0", "1"),
        ("甲\udfff", "1"),
        ("甲", "\n1"),
        ("甲", ""),
        ("甲", "段" * 513),
        ("句" * 65537, "1"),
    ]:
        with pytest.raises(AppError):
            accept(db, *SCOPE, 1, 1, quote, locator)
    assert progress(db, *SCOPE)["version"] == 0
    answer = accept(db, *SCOPE, 10000, 10000, "句" * 65536, "段" * 512)
    assert answer["missing_count"] == 9999


def _extend(db, n):
    extra = accept(db, *SCOPE, n, n, f"第{n}片", str(n))
    assert extra["conflict"] and not extra["complete"]
    done = resolve(db, *SCOPE, n, "incoming", extra["version"])
    assert done["complete"] and done["received"] == done["total"] == n
    return done


def test_late_declaration_for_unchanged_part_survives_restart_and_expansion(tmp_path):
    url = f"sqlite:///{tmp_path / 'old-count.db'}"
    engine = create_engine(url)
    TaskReceipt.__table__.create(engine)
    with Session(engine, autoflush=False) as db:
        accept(db, *SCOPE, 1, None, "甲", "1")
        two = accept(db, *SCOPE, 2, 2, "二", "2")
        # The count is known for the task, but this is the first declaration on slot 1.
        for _ in range(3):
            assert accept(db, *SCOPE, 1, 2, "甲", "1") == dict(two, duplicate=True)
        done = _extend(db, 3)
        db.commit()
    engine.dispose()
    engine = create_engine(url)
    with Session(engine, autoflush=False) as db:
        assert accept(db, *SCOPE, 1, 2, "甲", "1") == dict(done, duplicate=True)
        assert detail(db, *SCOPE, 3)["quote"] == "第3片"
    engine.dispose()


@pytest.mark.parametrize("replace", [False, True])
def test_intermediate_count_replays_only_for_the_exact_edition(db, replace):
    accept(db, *SCOPE, 1, 2, "甲", "1")
    accept(db, *SCOPE, 2, 2, "二", "2")
    three = _extend(db, 3)
    assert accept(db, *SCOPE, 1, 3, "甲", "1") == dict(three, duplicate=True)
    done = _extend(db, 4)
    if replace:
        change = accept(db, *SCOPE, 1, 4, "乙", "1")
        done = resolve(db, *SCOPE, 1, "incoming", change["version"])
    for total in [2, 3]:
        assert accept(db, *SCOPE, 1, total, "甲", "1") == dict(done, duplicate=True)
    assert detail(db, *SCOPE, 1)["quote"] == ("乙" if replace else "甲")


@pytest.mark.parametrize(("quote", "locator"), [("甲", "新位置"), ("另一份", "1"), ("乙", "1")])
def test_unseen_declaration_must_not_inherit_a_prior_edition_count(db, quote, locator):
    accept(db, *SCOPE, 1, 2, "甲", "1")
    accept(db, *SCOPE, 2, 2, "二", "2")
    _extend(db, 3)
    accept(db, *SCOPE, 1, 3, "甲", "1")
    _extend(db, 4)
    change = accept(db, *SCOPE, 1, 4, "乙", "1")
    resolve(db, *SCOPE, 1, "incoming", change["version"])
    row = accept(db, *SCOPE, 1, 3, quote, locator)
    assert row["conflict"] and not row["complete"] and not row["duplicate"]
    assert dispute(db, *SCOPE, 1)["incoming"] == dict(quote=quote, locator=locator, total=3)
    with pytest.raises(AppError, match="receipt_pending"):
        detail(db, *SCOPE, 4)


def test_rolled_back_declaration_not_inferred_from_other_part(db):
    accept(db, *SCOPE, 1, None, "首片", "1")
    accept(db, *SCOPE, 2, 2, "二", "2")
    db.commit()
    assert accept(db, *SCOPE, 1, 2, "首片", "1")["duplicate"]
    db.rollback()
    _extend(db, 3)
    row = accept(db, *SCOPE, 1, 2, "首片", "1")
    assert row["conflict"] and not row["complete"]
