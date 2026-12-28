"""One fictional report through the local library, saves, methods and two readers."""

from types import SimpleNamespace

import pytest
from library_support import call, consent, grant, project, sync
from test_brief_issues import EVENING, NOON
from test_grok_daily import MINUTE, NINE, B, E, F, deliver
from test_insights import accept
from test_phone_continuity import assert_previous_issue, counts, endpoints, project_clock
from test_reading_devices import approve_migrated, scanned, send

OLD = "220 毫秒"
NEW = "315 毫秒"
REPORT = B.replace("弦音 2.0｜", "弦音 2.0 平均 220 毫秒｜")
PERSONAL = "仅限内部机型记录"
RECIPE = dict(
    title="旧稿盲评步骤",
    applies="旧版字幕评估",
    limit="只限旧版",
    steps=["选样本", "匿名打分"],
    example="个人字幕样本",
    template="任务、样本、打分、局限",
)


def save(t, row, **kwargs):
    return call(
        t,
        "bookmarks/" + row["id"],
        "PUT",
        version=0,
        confirm=True,
        article_version=row["version"],
        project_id=None,
        **kwargs,
    )


def change(t, row, result=NEW):
    return call(
        t,
        "news/" + row["id"] + "/evidence",
        "PUT",
        **consent(row),
        kind="benchmark",
        topic="弦音 2.0",
        facts={**row["facts"], "result": result, "limitation": PERSONAL},
    )


def preview(t, row, status=200):
    return call(
        t,
        "organizer/preview",
        "POST",
        status,
        items=[{"source": "article", "id": row["id"], "version": row["version"]}],
    )


@pytest.mark.parametrize("surface", ["news", "home", "bookmarks", "briefs", "preview"])
def test_personal_correction_replaces_current_claim_only(t, surface):
    accept(t, REPORT)
    (row,) = call(t, "news", q=OLD)["groups"][0]["evidence"]
    save(t, row)
    prior = preview(t, row)
    assert OLD in prior["materials"][0]["text"]
    updated = change(t, row)
    origin = call(t, "library/" + row["origin_ids"][0])
    assert OLD in origin["body"] and NEW not in origin["body"]
    assert not call(t, "organizer/" + prior["id"])["materials"]
    if surface == "preview":
        # A personal correction is not a public excerpt.
        assert preview(t, updated, 409)["error"]["code"] == "source_changed"
        return
    if surface in ("bookmarks", "news"):
        assert not call(t, surface, q=OLD)["total"]
        assert call(t, surface, q=NEW)["total"] == 1
        assert call(t, surface, q="220")["total"] == 0
        assert call(t, surface, q="315")["total"] == 1
        assert call(t, "library", source="grok_daily", q="220")["total"] == 1
    result = call(t, surface)
    assert OLD not in str(result) and NEW in str(result)
    if surface == "home":
        (story,) = result["daily"]
        assert NEW in story["summary"] and NEW in story["takeaway"] and not story["note"]
    if surface == "news":
        assert call(t, "news/" + row["id"])["evidence"] == [updated]
    assert not t.state.accounts.calls


def test_personal_review_between_editions_keeps_source_without_sending_edits(
    paths, tmp_path, monkeypatch
):
    time = SimpleNamespace(now=NINE)
    with endpoints(paths, time, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        path = deliver(tmp_path / "日报.md", REPORT)
        src = grant(t, "grok_file", path)
        sync(t, src)
        (row,) = call(t, "news")["groups"][0]["evidence"]
        save(t, row)
        time.now = NOON
        assert t.state.scheduler.publish() == 1
        assert OLD in send(t, phone, cutoff=NOON)["news"][0]["title"]
        time.now += MINUTE
        revised = change(t, row)
        assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "corrected"
        assert_previous_issue(t, send(t, phone, cutoff=NOON), NOON, sample="personal-corrected")
        assert sync(t, src)["added"] == 0
        time.now = EVENING
        assert t.state.scheduler.publish() == 1
        assert counts(t)[:2] == (2, 2)
    with endpoints(paths, time, monkeypatch) as t:
        for _ in range(2):
            desk = call(t, "briefs", cutoff=EVENING)
            mobile = send(t, phone, cutoff=EVENING)
            assert OLD not in str(desk) + str(mobile)
            assert NEW in desk["news"][0]["excerpt"] and PERSONAL not in str(desk)
            assert NEW not in str(mobile) and PERSONAL not in str(mobile)
            assert "核对" in mobile["news"][0]["excerpt"] and mobile["news"][0]["url"] == row["url"]
            # This is a personal edit. The prior public fields must not
            # reveal who reviewed it or leak the desktop replacement.
            delivered = mobile["news"][0]
            assert "本人核对" not in str(mobile)
            assert delivered["source"] == "Grok Bot 日报"
            assert delivered["method"] == delivered["step"] == ""
            assert delivered["title"] == delivered["topic"] == "弦音-2.0"
            assert "stated_time" not in delivered
            assert call(t, "news/" + row["id"])["evidence"][0]["version"] == revised["version"]
        assert t.state.scheduler.publish() == 0 and counts(t)[:2] == (2, 2)
        call(t, "news/" + row["id"], "DELETE", **consent(revised))
        assert call(t, "bookmarks")["total"] == 0
        for cutoff in (NOON, EVENING):
            phone_view = send(t, phone, cutoff=cutoff)
            assert_previous_issue(t, phone_view, cutoff, sample="personal-withdrawn")
            assert phone_view["news"][0]["state"] == "withdrawn"
            assert all(word not in str(phone_view) for word in (OLD, NEW, row["url"], PERSONAL))


def test_saved_method_changes_status_only_after_last_current_source(t):
    t.now = NINE
    a = deliver(t.folder / "每日资讯.md", F, B)
    b = deliver(t.folder / "每日新闻.md", F, E)
    src = grant(t, "grok_folder", t.folder)
    sync(t, src)
    (row,) = call(t, "news", channel="practice")["groups"][0]["evidence"]
    assert len(row["origin_ids"]) == 2
    mark = save(t, row, recipe=RECIPE)
    old = mark["method"]
    for file in (a, b):
        t.now += MINUTE
        deliver(file, E, at=t.now)
        sync(t, src)
        (saved,) = call(t, "bookmarks")["items"]
        archived = file == b
        assert saved["evidence"]["archived"] is archived
        (method,) = call(t, "methods", q=RECIPE["title"])["items"]
        assert ("旧版" in method["source"]) is archived
        assert method == saved["method"] and saved["version"] == mark["version"]
        assert all(method[k] == old[k] for k in RECIPE)
    t.now += MINUTE
    deliver(b, F, E, at=t.now)
    sync(t, src)
    (restored,) = call(t, "methods", q=RECIPE["title"])["items"]
    assert restored["source"] == old["source"]
    assert restored["article_version"] > old["article_version"]
    assert not call(t, "bookmarks")["items"][0]["evidence"]["archived"]


def test_practice_replacement_preserves_personal_copy_without_endorsing_old_method(
    paths, tmp_path, monkeypatch
):
    # The 0006 reference uses the same clock for the project event and the issue.
    time = project_clock(monkeypatch)
    with endpoints(paths, time, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        item = project(t, "虚构字幕", next_step="复核时间")
        prior = call(t, "projects/" + item["id"])
        path = deliver(tmp_path / "日报.md", F)
        src = grant(t, "grok_file", path)
        sync(t, src)
        (row,) = call(t, "news")["groups"][0]["evidence"]
        saved = call(
            t,
            "bookmarks/" + row["id"],
            "PUT",
            confirm=True,
            version=0,
            project_id=item["id"],
            article_version=row["version"],
            recipe=RECIPE,
        )
        time.now = NOON
        assert t.state.scheduler.publish() == 1
        assert send(t, phone, cutoff=NOON)["news"][0]["method"]
        time.now += MINUTE
        deliver(path, E, at=time.now)
        sync(t, src)
        time.now = EVENING
        assert t.state.scheduler.publish() == 1
        for cutoff, state in ((NOON, "corrected"), (EVENING, "available")):
            page = send(t, phone, cutoff=cutoff)
            assert_previous_issue(t, page, cutoff, sample="practice-editions")
            (entry,) = page["news"]
            assert entry["state"] == state and not entry["method"] and not entry["step"]
            assert RECIPE["example"] not in str(page) and row["url"] not in str(page)
        assert call(t, "projects/" + item["id"]) == prior
        (old,) = call(t, "bookmarks", project_id=item["id"])["items"]
        assert old["evidence"]["archived"] and old["method"]["example"] == RECIPE["example"]
        assert old["version"] == saved["version"]
        assert "旧版" in call(t, "methods", q=RECIPE["title"])["items"][0]["source"]
        call(t, "bookmarks/" + row["id"], "DELETE", **consent(old))
        assert not call(t, "methods", q=RECIPE["title"])["items"]


def test_replaced_source_retires_earlier_selection_and_keeps_new_version_independent(
    paths, tmp_path, monkeypatch
):
    time = SimpleNamespace(now=NINE)
    with endpoints(paths, time, monkeypatch) as t:
        session = scanned(t)
        approve_migrated(t, session)
        path = deliver(tmp_path / "日报.md", REPORT)
        src = grant(t, "grok_file", path)
        sync(t, src)
        (first,) = call(t, "news")["groups"][0]["evidence"]
        save(t, first)
        selection = preview(t, first)
        time.now = NOON
        assert t.state.scheduler.publish() == 1
        time.now += MINUTE
        replacement = REPORT.replace("2.0", "2.1").replace(OLD, NEW)
        deliver(path, replacement, at=time.now)
        assert sync(t, src)["updated"] == 1
        assert not call(t, "news", q="弦音 2.0")["total"]
        assert not call(t, "news", q=OLD)["total"]
        (second,) = call(t, "news", q="弦音 2.1")["groups"][0]["evidence"]
        assert second["id"] != first["id"] and not second["saved_version"] and not second["reviewed"]
        assert first["origin_ids"] == second["origin_ids"]
        assert call(t, "bookmarks")["items"][0]["evidence"]["archived"]
        assert call(t, "organizer/" + selection["id"])["error"]["code"] == "source_changed"
        assert OLD not in str(call(t, "home"))
        live = call(t, "briefs")
        assert live["news_total"] == 1 and OLD not in str(live)
        assert NEW in live["news"][0]["excerpt"]
        time.now = EVENING
        assert t.state.scheduler.publish() == 1
        for cutoff in (NOON, EVENING):
            page = send(t, session, cutoff=cutoff)
            assert_previous_issue(t, page, cutoff, sample="replacement-editions")
            assert OLD not in str(page)
            (entry,) = page["news"]
            if cutoff == NOON:
                assert entry["state"] == "corrected" and not entry["method"]
            else:
                assert entry["state"] == "available" and entry["topic"] == "弦音-2.1"
        assert counts(t) == (2, 2, 2, 0)


def test_reviewed_user_supplied_label_and_free_text_stay_on_desktop(paths, tmp_path, monkeypatch):
    time = SimpleNamespace(now=NINE)
    with endpoints(paths, time, monkeypatch) as t:
        phone = scanned(t)
        approve_migrated(t, phone)
        report = REPORT.replace("弦音 2.0 平均", "某模型平均")
        sync(t, grant(t, "grok_file", deliver(tmp_path / "日报.md", report)))
        (row,) = call(t, "news")["groups"][0]["evidence"]
        assert not row["topic"]
        user_label = "个人试用组 9.1"
        updated = call(
            t,
            "news/" + row["id"] + "/evidence",
            "PUT",
            **consent(row),
            kind="benchmark",
            topic=user_label,
            facts={"task": "转写", "result": PERSONAL},
        )
        assert call(t, "briefs")["news"][0]["excerpt"] == PERSONAL
        assert preview(t, updated, 409)["error"]["code"] == "source_changed"
        for cutoff in (None, NOON):
            if cutoff:
                time.now = cutoff
                t.state.scheduler.publish()
            mobile = send(t, phone, **({"cutoff": cutoff} if cutoff else {}))
            assert not any(value in str(mobile) for value in (OLD, user_label, PERSONAL))
            assert not mobile["news"][0]["topic"] and mobile["news"][0]["url"] == row["url"]
            assert "本人核对" not in str(mobile)
            assert "已核对" not in mobile["news"][0]["title"]


def test_public_unchanged_facts_and_grant_do_not_follow_personal_edits(t):
    accept(t, REPORT)
    (row,) = call(t, "news")["groups"][0]["evidence"]
    verified = call(
        t,
        "news/" + row["id"] + "/evidence",
        "PUT",
        **consent(row),
        kind="benchmark",
        topic=row["topic"],
        facts=row["facts"],
    )
    fresh = preview(t, verified)
    assert OLD in fresh["materials"][0]["text"]
    change(t, verified)
    assert not call(t, "organizer/" + fresh["id"])["can_confirm"]
    call(
        t,
        "organizer/" + fresh["id"] + "/confirm",
        "POST",
        409,
        confirm=True,
        revision=fresh["revision"],
    )
    assert not t.state.accounts.calls


def test_completed_summary_cannot_replace_a_later_personal_review(t, monkeypatch):
    from test_organizer import response, result
    from test_organizer import send as confirm_fixture

    from app.tools import providers

    attempts = []

    def reply(request, *args, **kwargs):
        attempts.append([item.text for item in request.materials])
        return response(request, *args, **kwargs)

    monkeypatch.setattr(providers, "chatgpt", reply)
    accept(t, REPORT)
    (row,) = call(t, "news")["groups"][0]["evidence"]
    run = preview(t, row)
    confirm_fixture(t, run)
    assert result(t, run)["state"] == "done"
    assert OLD in call(t, "home")["daily"][0]["note"]["summary"]
    change(t, row)
    old_run = call(t, "organizer/" + run["id"])
    assert old_run["state"] == "fallback" and not old_run["summary"] and not old_run["materials"]
    for _ in range(2):
        home = call(t, "home")
        assert not home["daily"][0]["note"] and not home["prepared"]
        assert OLD not in str(home) and NEW in home["daily"][0]["summary"]
    assert attempts == [[row["excerpt"]]]


def test_historical_reference_must_still_have_a_current_source(t):
    # Exercise the same detached-source state as test_organizer, including
    # a legacy pointer whose numeric revision still matches the published line.
    from sqlalchemy import select

    from app.models.insights import ArticleOrigin
    from app.repositories.owned import writing

    accept(t, REPORT)
    t.now = NOON
    assert t.state.scheduler.publish() == 1
    assert call(t, "briefs", cutoff=NOON)["news"][0]["state"] == "available"
    with writing(t.state.db) as db:
        db.scalar(select(ArticleOrigin)).current = False
    assert not call(t, "news")["groups"]
    (historical,) = call(t, "briefs", cutoff=NOON)["news"]
    assert historical["state"] == "corrected"
    assert not any(historical[f] for f in ("title", "excerpt", "method", "step", "url"))
