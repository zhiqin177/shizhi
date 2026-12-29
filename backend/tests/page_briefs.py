"""Trace actual compact and full brief responses through publication and revocation."""

from types import SimpleNamespace

from conftest import PREFIX
from library_support import call, consent, grant, sync
from page_support import save_case
from test_brief_issues import EVENING, NOON
from test_evidence_continuity import NEW, OLD, PERSONAL, REPORT, change, save
from test_grok_daily import MINUTE, NINE, deliver
from test_news_versions import benchmark
from test_phone_continuity import counts, endpoints, project_clock
from test_progress import detail, legacy_pending, update
from test_reading_devices import approve, approve_migrated, packet, scanned, send
from test_research_replay import A, B, answer, export, question

from app.core.config import Paths


def desk(t, cutoff):
    return {
        "session/status": call(t, "session/status"),
        "workspace": call(t, "workspace"),
        "projects": call(t, "projects"),
        "library?limit=12&readable_only=true": call(t, "library", limit=12, readable_only=True),
        "jobs?limit=1": call(t, "jobs", limit=1),
        "briefs": call(t, "briefs"),
        f"briefs?cutoff={cutoff}&offset=0&news_offset=0": call(
            t, "briefs", cutoff=cutoff, offset=0, news_offset=0
        ),
        f"journal/briefs?cutoff={cutoff}&before={EVENING + 360 * MINUTE - 1}": call(
            t, "briefs", cutoff=cutoff, before=EVENING + 360 * MINUTE - 1
        ),
    }


def test_pending_at_cutoff_and_after_pause(paths, tmp_path, monkeypatch):
    clock = project_clock(monkeypatch)
    with endpoints(paths, clock, monkeypatch) as t:
        session = scanned(t)
        approve_migrated(t, session)
        restricted = scanned(t)
        approve(t, restricted)
        card, _, _ = legacy_pending(t, tmp_path, monkeypatch)
        live = send(t, session)
        assert send(t, restricted)["pending"] == 0
        clock.now = NOON
        assert t.state.scheduler.publish() == 1
        clock.now += 1
        update(t, detail(t, card), state="paused")
        paused = send(t, session)
        archive = send(t, session, cutoff=NOON)
        assert send(t, restricted, cutoff=NOON)["pending"] == 0
        assert (live["pending"], paused["pending"], archive["pending"]) == (2, 0, 2)
        save_case("pending", dict(live=live, paused=paused, archive=archive, desk=desk(t, NOON)))


def test_briefs_for_pages(paths, tmp_path, monkeypatch):
    clock = SimpleNamespace(now=NINE)
    monkeypatch.setattr("time.time_ns", lambda: clock.now * 1_000_000)
    with endpoints(paths, clock, monkeypatch) as t:
        session = scanned(t)
        approve_migrated(t, session)
        restricted = scanned(t)
        approve(t, restricted)
        report = deliver(tmp_path / "日报.md", REPORT)
        sync(t, grant(t, "grok_file", report))
        (row,) = call(t, "news")["groups"][0]["evidence"]
        save(t, row)
        clock.now = NOON
        assert t.state.scheduler.publish() == 1
        original = send(t, session, cutoff=NOON)
        assert OLD in original["news"][0]["title"]
        clock.now += MINUTE
        revised = change(t, row)
        corrected = send(t, session, cutoff=NOON)
        assert corrected["news"][0]["state"] == "corrected"
        sample = tmp_path / "questions.json"
        export(sample, question(), answer(8, A, "a"))
        source = grant(t, "orca_export", sample)
        sync(t, source)
        clock.now += MINUTE
        export(sample, question(), answer(8, B, "b"), mtime=110)
        sync(t, source, "partial")
        clock.now += MINUTE
        home = send(t, session)
        assert not send(t, restricted)["items"]
        assert home["items"][0]["missing"]
        assert all(value not in str(home) for value in (OLD, NEW, PERSONAL, A, B))
        clock.now = EVENING
        assert t.state.scheduler.publish() == 1
        page = desk(t, EVENING)
        phone = send(t, session, cutoff=EVENING)
        assert NEW in call(t, "briefs", cutoff=EVENING)["news"][0]["excerpt"]
        private = send(t, restricted, cutoff=EVENING)
        assert not private["items"] and all(v not in str(private) for v in (OLD, NEW, PERSONAL, A, B))
        assert phone["items"][0]["missing"] and not phone["items"][0]["excerpt"]
        assert all(value not in str(phone) for value in (OLD, NEW, PERSONAL, A, B))
        before = counts(t)
        assert send(t, session, cutoff=EVENING) == phone and counts(t) == before
        assert before[-1] == 0
        clock.now += MINUTE
        call(t, "news/" + row["id"], "DELETE", **consent(revised))
        removed = send(t, session, cutoff=EVENING)
        assert removed["news"][0]["state"] == "withdrawn"
        call(t, "phones/" + session.id, "DELETE", confirm=True)
        denied = t.phone.post(PREFIX + "reading", json=packet(session, "status"))
        assert denied.status_code == 401

    # Same issue times in an independent temporary instance, with a single old-version lead.
    monkeypatch.setenv("SHIZHI_INSTANCE_DIR", str(tmp_path / "second"))
    clock.now = NINE
    with endpoints(Paths.local(), clock, monkeypatch) as t:
        session = scanned(t)
        approve(t, session)
        report = deliver(tmp_path / "线索.md", benchmark("2.0", "只测试了旧版 1.9，新版尚未测试。"))
        sync(t, grant(t, "grok_file", report))
        clock.now = NOON
        assert t.state.scheduler.publish() == 1
        lead = send(t, session, cutoff=NOON)
        assert lead["news"][0]["kind"] == "lead"
        save_case(
            "briefs",
            dict(
                original=original,
                home=home,
                corrected=corrected,
                desk=page,
                evening=phone,
                removed=removed,
                denied=denied.status_code,
                lead=lead,
                leadDesk=desk(t, NOON),
            ),
        )
