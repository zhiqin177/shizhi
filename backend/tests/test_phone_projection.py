"""Device-specific summaries must be opt-in, bounded and independent of desktop data."""

from itertools import product
from types import SimpleNamespace

import pytest

from app.schemas.briefs import Action, IssueTime, Reading, ReadingItem
from app.schemas.insights import PressItem
from app.services.phone_projection import project

PUBLIC = "公开的评测结果。"
APPROVED = "获准转述的摘要。"
WORK = "获准转述的进度。"
LOCAL = "只留本机"


def study(excerpt):
    return ReadingItem(
        state="available",
        category="report",
        title=LOCAL,
        excerpt=excerpt,
        sources=["orca"],
        received_at=1111,
        late=True,
        revision="manual",
        published_at=555,
    )


def job(stage):
    return Action(
        name=LOCAL,
        stage=stage,
        next_step=LOCAL,
        risk=LOCAL,
        due="2026-12-31",
        changed=True,
        near=True,
        confirmed_at=777,
    )


def permissions(news=True, research=True, projects=True):
    return SimpleNamespace(
        public_news=news,
        research=research,
        projects=projects,
        research_items=[study(APPROVED)],
        project_items=[job(WORK)],
    )


def desk():
    issue = IssueTime(kind="noon", start_at=20, cutoff=30, created_at=8765, catch_up=True)
    story = PressItem(
        state="available",
        title="公开标题",
        source="Grok Bot 日报",
        excerpt=PUBLIC,
        topic="公开产品",
        kind="benchmark",
        published_at=37,
        received_at=2345,
        late=True,
        url="https://news.example/one",
        method=LOCAL,
        step=LOCAL,
    )
    return Reading(
        as_of=40,
        start_at=30,
        next_at=60,
        latest=issue,
        issue=None,
        history=[issue],
        more_history=True,
        generating=True,
        last_success=9876,
        synced_at=8765,
        incomplete=42,
        pending=22,
        actions=[job(LOCAL)],
        items=[study(LOCAL)],
        total=153,
        offset=0,
        news=[story],
        news_total=9,
    )


@pytest.mark.parametrize(("news", "research", "projects"), list(product([False, True], repeat=3)))
def test_three_independent_controls_do_not_copy_private_fields(news, research, projects):
    source = desk()
    before = source.model_dump_json()
    allowed = permissions(news, research, projects)
    result = project(source, allowed)
    text = result.model_dump_json()
    assert (PUBLIC in text, APPROVED in text, WORK in text) == (news, research, projects)
    assert all(
        token not in text
        for token in (LOCAL, "orca", "manual", "2026-12-31", "9876", "8765", "2345", "1111")
    )
    assert result.pending == result.incomplete == result.offset == 0
    assert not result.generating and result.synced_at is result.last_success is None
    assert len(result.items) == result.total == int(research)
    assert len(result.actions) == int(projects)
    if research:
        row = result.items[0]
        assert (
            row.title == "研究摘要" and row.published_at == 555 and not row.late and row.sources == []
        )
        row.excerpt = LOCAL
        assert allowed.research_items[0].excerpt == APPROVED
    if projects:
        action = result.actions[0]
        assert action.confirmed_at == 777 and not action.near and not action.changed
        assert action.name == "项目摘要" and not action.next_step and not action.risk and not action.due
    if news:
        assert result.news_total == 9 and result.more_history
        assert (
            result.latest == result.history[0]
            and result.latest.created_at == 30
            and not result.latest.catch_up
        )
        item = result.news[0]
        assert item.url == "https://news.example/one" and item.published_at == 37
        assert item.received_at is None and not item.late and not item.step and not item.method
        item.excerpt = LOCAL
    else:
        assert not result.history and not result.latest and not result.more_history
        assert result.news_total == result.news_offset == 0 and not result.news
    assert before == source.model_dump_json()


@pytest.mark.parametrize("other", ["issue", "offset", "news_offset"])
def test_only_live_first_screen_can_show_summaries(other):
    source = desk()
    setattr(source, other, source.latest if other == "issue" else 2)
    result = project(source, permissions())
    assert result.total == result.offset == 0 and not result.items and not result.actions
    assert result.news_offset == source.news_offset and result.news_total == 9
    if other == "issue":
        assert result.issue == result.latest
        assert project(source, permissions(False)).issue is None


def test_no_fallback_when_scope_lists_are_empty_or_disabled():
    scope = permissions()
    scope.research_items = scope.project_items = []
    out = project(desk(), scope)
    assert not out.items and not out.actions and out.total == 0
    assert out.news
    empty = project(desk(), permissions(1, "false", None))
    assert not empty.news and not empty.items and not empty.actions


@pytest.mark.parametrize("state", ["corrected", "withdrawn"])
def test_unavailable_public_story_keeps_its_slot_but_drops_old_text(state):
    source = desk()
    source.news[0].state = state
    result = project(source, permissions())
    assert result.news_total == 9 and result.news == [PressItem(state=state)]


@pytest.mark.parametrize("source", ["Grok Bot 日报 · 本人核对", "个人摘记", ""])
def test_reviewed_or_untrusted_source_cannot_supply_private_content(source):
    raw = desk()
    raw.news[0].source = source
    raw.news[0].excerpt = LOCAL
    out = project(raw, permissions())
    assert out.news[0].state != "available" and LOCAL not in out.model_dump_json()


@pytest.mark.parametrize(
    "url",
    [
        "file:///notes",
        "https://box.local/path",
        "https://news.example/path?private=yes",
        "https://news.example/%55sers/local/notes",
    ],
)
def test_untrusted_links_removed_without_affecting_the_public_copy(url):
    raw = desk()
    raw.news[0].url = url
    story = project(raw, permissions()).news[0]
    assert story.url == "" and story.excerpt == PUBLIC


def test_reject_unsafe_text_in_each_channel():
    scope = permissions()
    scope.research_items += [
        study("person@example.test"),
        study("旧摘要").model_copy(update={"state": "withdrawn"}),
    ]
    scope.project_items.append(job("file:///notes"))
    raw = desk()
    raw.news[0].title = "person@example.test"
    out = project(raw, scope)
    assert [row.excerpt for row in out.items] == [APPROVED]
    assert [a.stage for a in out.actions] == [WORK]
    assert out.news == [PressItem(state="withdrawn")]


def test_verified_public_article_from_real_reader_page(paths, monkeypatch):
    from library_support import call
    from library_support import project as create_project
    from test_organizer import seed
    from test_phone_continuity import endpoints, project_clock

    moment = project_clock(monkeypatch)
    with endpoints(paths, moment, monkeypatch) as client:
        seed(client, question=True, text=LOCAL)
        seed(client)
        create_project(client, name=LOCAL, next_step=LOCAL)
        desktop = Reading.model_validate(call(client, "briefs"))
        assert len(desktop.news) == len(desktop.items) == len(desktop.actions) == 1
        assert LOCAL in desktop.model_dump_json()
        safe = project(desktop, permissions(True, False, False))
        assert safe.news[0].title == desktop.news[0].title and safe.news[0].title
        assert safe.news[0].excerpt == desktop.news[0].excerpt and safe.news[0].excerpt
        assert not safe.actions and not safe.items and safe.total == 0
        assert LOCAL not in safe.model_dump_json()
        assert not client.state.accounts.calls
