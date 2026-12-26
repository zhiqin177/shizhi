"""The stream must stay a subset of the existing, revocable phone projection."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

from conftest import PREFIX
from library_support import call, grant, sync
from test_brief_issues import EVENING, HOUR, NOON
from test_grok_daily import NINE, A, B, E, deliver
from test_phone_continuity import counts, endpoints
from test_reading_devices import approve, packet, scanned, send

from app.services import phones, press


def test_paired_mobile_continuity_has_only_already_approved_items(paths, tmp_path, monkeypatch):
    moment = SimpleNamespace(now=NINE)
    with endpoints(paths, moment, monkeypatch) as t:
        dev = scanned(t)
        send(t, dev, "feed", 401)
        approve(t, dev)
        assert send(t, dev, "feed")["items"] == []
        file = deliver(tmp_path / "日报.md", A, B)
        source = grant(t, "grok_file", file)
        sync(t, source)
        moment.now = NOON
        t.state.scheduler.publish()
        moment.now += HOUR
        deliver(file, A, B, E, at=moment.now)
        sync(t, source)
        moment.now = EVENING
        t.state.scheduler.publish()
        prior = counts(t)
        page = send(t, dev, "feed")
        assert page["schema_version"] == "phone.feed.v1" and not page["next_page"]
        actual = [r["story"] for r in page["items"]]
        assert len(actual) == 3 and all(r["day"] for r in page["items"])
        expected = send(t, dev, cutoff=EVENING)["news"] + send(t, dev, cutoff=NOON)["news"]
        assert all(i in actual for i in expected)
        # Force a split inside an issue. The returned cursor must continue the
        # same authorized projection without repeating a story at the boundary.
        monkeypatch.setattr(press, "PAGE", 1)
        first = send(t, dev, "feed")
        assert first["next_page"]["cutoff"] == NOON
        assert first["next_page"]["news_offset"] == 1
        last = send(t, dev, "feed", **first["next_page"])
        assert last["next_page"] is None
        assert [r["story"] for r in first["items"] + last["items"]] == actual
        assert counts(t) == prior
        for kw in [{"owner": "other"}, {"q": "私人资料"}, {"before": 1}, {"confirm": True}]:
            send(t, dev, "feed", 401, **kw)
        call(t, "phones/" + dev.id, "DELETE", confirm=True)
        send(t, dev, "feed", 401)


def test_inflight_revocation_applies_to_phone_stream(paths, monkeypatch):
    moment = SimpleNamespace(now=NINE)
    with endpoints(paths, moment, monkeypatch) as t:
        dev = scanned(t)
        approve(t, dev)
        seen, release = Event(), Event()
        read = phones.feed

        def pause(*args):
            r = read(*args)
            seen.set()
            assert release.wait(8)
            return r

        monkeypatch.setattr(phones, "feed", pause)
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(t.phone.post, PREFIX + "reading", json=packet(dev, "feed"))
            try:
                assert seen.wait(5)
                call(t, "phones/" + dev.id, "DELETE", confirm=True)
            finally:
                release.set()
            assert fut.result().json()["error"]["code"] == "reader_denied"
