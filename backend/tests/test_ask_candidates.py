"""An expanded preview offers only current, in-scope leads. It never judges them."""

import pytest
from library_support import call, consent, project, upload
from sqlalchemy import delete, update
from test_project_topics import link
from test_research_replay import offline

from app.core.config import OWNER
from app.core.errors import AppError
from app.models.library import Entry, Origin, ProjectLink
from app.repositories.owned import writing
from app.schemas import library_ask as spec
from app.services import ask_candidates, library_ask

Q = "暮月台展品借展押金多少钱，几点结束？"
FEE = "暮月台展品借展押金为32元。"
WHEN = "暮月台展览十七点闭幕。"


def review(t, q=Q, *, project_id=None, previous=None):
    ask = spec.Ask(q=q, project_id=project_id)
    with t.client.app.state.db() as db:
        db.connection().exec_driver_sql("BEGIN")
        answer = previous or library_ask._answer(db, OWNER, ask)
        before = answer.model_copy(deep=True)
        expanded = ask_candidates.expand(db, OWNER, ask, answer)
        assert answer == before
    assert expanded.queries == answer.queries
    assert expanded.truncated == answer.truncated
    assert expanded.items[: len(answer.items)] == answer.items
    if expanded.items:
        assert expanded.status == "partial" and "没有逐项核对" in expanded.message
    assert len(expanded.items) <= 6
    for item in expanded.items:
        ref = library_ask.reference(t.client.app.state.db, OWNER, item)
        assert item.project_id == project_id
        assert ref.body[item.start : item.end] == item.quote
    return answer, expanded


def test_second_clause_recovered_before_a_judgment(user):
    upload(user, "预算.md", FEE)
    upload(user, "布展.md", WHEN)
    base, page = review(user)
    assert [it.quote for it in base.items] == [FEE]
    assert [it.quote for it in page.items] == [FEE, WHEN]
    assert not user.accounts.calls and not user.calls


def test_no_lead_means_no_payload(user):
    upload(user, "月刊.md", "海面上的小船。")
    before, page = review(user)
    assert page == before and not page.items and page.status == "empty"


def test_do_not_resolve_a_real_variant_choice(user):
    for edition, action in [("零售版", "允许"), ("团购版", "不允许")]:
        title = "银铃钱包" + edition
        upload(user, title + ".txt", title + action + "转移余额。")
    before, page = review(user, "这个版本是否允许转移余额？")
    assert page == before and page.status == "clarify" and not page.items


def test_colloquial_question_without_an_explicit_version_choice(user):
    upload(user, "时间.md", WHEN)
    before = spec.Answer(status="clarify", queries=[Q], items=[], message="请补充资料名。")
    _, page = review(user, previous=before)
    assert [it.quote for it in page.items] == [WHEN]


def test_same_file_another_section_and_emoji_offsets(paths):
    body = FEE + ("🍁春山。" * 500) + WHEN
    with offline(paths) as t:
        upload(t, "章程.md", body)
        _, page = review(t)
        assert {it.quote for it in page.items} == {FEE, WHEN}
        assert len({it.id for it in page.items}) == 1
        assert max(it.start for it in page.items) == body.index(WHEN)
    with offline(paths) as t:
        _, reopened = review(t)
        assert reopened == page


def test_no_overlapping_huge_paragraph_windows(user):
    body = "湖上早春🍀" * 400 + FEE + WHEN
    upload(user, "材料.md", body)
    _, page = review(user)
    assert any(WHEN in item.quote for item in page.items)
    assert any(FEE in item.quote for item in page.items)
    for n, item in enumerate(page.items):
        assert 0 < len(item.quote) <= 320
        assert all(item.end <= other.start or other.end <= item.start for other in page.items[n + 1 :])


def test_two_queues_get_a_turn_before_the_cap(user):
    upload(user, "小径.md", "荷塘栈桥的净宽是两米。")
    for n in range(14):
        upload(user, f"山路{n}.md", f"风铃山北坡第{n}号入口海拔高度为{90 + n}米。")
    q = "风铃山北坡入口海拔高度有几米？荷塘栈桥净宽几米？"
    before = spec.Answer(status="empty", queries=[q], items=[], message="没有资料。")
    _, page = review(user, q, previous=before)
    assert len(page.items) == 6
    assert any("山北坡" in c.quote for c in page.items[:3])
    assert any("荷塘" in c.quote for c in page.items[:3])


def test_keeps_first_six_and_does_not_drop_the_warning(user):
    for n in range(9):
        upload(user, f"账册{n}.md", f"暮月台展品借展押金为{32 + n}元。")
    before, page = review(user)
    assert page.truncated and len(page.items) == 6 and page.items == before.items


def test_project_filter_applies_before_sampling_and_when_reopened(user):
    first = project(user)
    second = project(user, "外地巡展")
    link(user, first, WHEN)
    link(user, second, FEE, "巡展.md")
    _, page = review(user, project_id=first["id"])
    (item,) = page.items
    assert item.quote == WHEN
    with writing(user.state.db) as db:
        db.execute(delete(ProjectLink).where(ProjectLink.entry_id == item.id))
    call(user, "library/ask/reference", "POST", 409, **item.model_dump())
    assert not review(user, project_id=first["id"])[1].items


@pytest.mark.parametrize("invalid", ["edited", "unowned", "origin", "missing"])
def test_missing_or_wrong_owner_never_reappears_as_lead(user, invalid):
    entry = upload(user, "时间.md", WHEN)["entry"]
    if invalid == "edited":
        call(user, "library/" + entry["id"], "PATCH", **consent(entry), body=FEE)
    else:
        with writing(user.state.db) as db:
            if invalid == "origin":
                db.execute(delete(Origin))
            elif invalid == "unowned":
                db.execute(update(Entry).values(owner_id="another-reader"))
            else:
                db.execute(update(Entry).values(missing="原件失效"))
    assert not review(user)[1].items


def test_stale_expanded_reference_cannot_be_reused(user):
    upload(user, "时间.md", WHEN)
    _, page = review(user)
    (item,) = page.items
    with writing(user.state.db) as db:
        db.execute(update(Entry).values(version=22))
    with pytest.raises(AppError) as err:
        library_ask.reference(user.state.db, OWNER, item)
    assert err.value.status == 409
