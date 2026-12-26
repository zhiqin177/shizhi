"""Only temporary exports and isolated, in-process clients. No local application access."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from conftest import FakeAccounts, open_client, sign_in
from library_support import call, consent, grant, launch, sync, wait, write_export
from test_app_discovery import allow, choice, connect, sandbox, signed, turns
from test_daily_progress import delivery, snapshot, write
from test_grok_daily import DAY, NINE

from app.main import create_app
from app.services import scheduler
from app.services.research import digest
from app.tools import daily, documents, transcripts
from app.tools.documents import ReadIssue


@contextmanager
def reopened(paths, now=NINE):
    def forbidden(*_):
        pytest.fail("Reading local files must not call a model")

    app = create_app(paths, clock=lambda: now, accounts=FakeAccounts(), generate=forbidden)
    with open_client(app) as client:
        sign_in(client)
        yield SimpleNamespace(client=client, state=app.state)


def folder_items(tmp_path, kind, count):
    folder = tmp_path / "inbox"
    folder.mkdir()
    suffix = ".jsonl" if kind == "grok_folder" else ".txt"
    for n in range(count):
        (folder / f"fiction-{n:03d}{suffix}").touch()
    # Derive the position from the actual bounded folder iterator, not lexical order.
    return folder, list(documents.direct_files(folder))


def fill(item, kind, n):
    if kind == "grok_folder":
        write(item, delivery(1, total=1, request=f"fiction-{n}", caption=f"虚构样品编号{n:03d}"))
    else:
        item.write_text(f"虚构样品编号{n:03d}。", encoding="utf-8")


@pytest.mark.parametrize("kind", ["reports", "grok_folder"])
def test_failed_files_cannot_consume_every_future_budget(paths, tmp_path, kind, monkeypatch):
    folder, items = folder_items(tmp_path, kind, 101)
    fill(items[-1], kind, 100)
    reader = daily if kind == "grok_folder" else scheduler
    read = reader.read_bytes
    calls = []

    def count(item, *args):
        calls.append(item)
        return read(item, *args)

    monkeypatch.setattr(reader, "read_bytes", count)
    with reopened(paths) as t:
        src = grant(t, kind, folder)
        stats = sync(t, src, "failed")
        assert calls == items[:100]
        assert stats["failed"] == 100 and stats["checked"] == stats["added"] == 0
        assert {"empty", "scan_limit"} <= set(stats["issues"])
        assert "fiction-" not in json.dumps(snapshot(t, src))
        assert not call(t, "sources")[0]["last_success"]

    with reopened(paths) as t:
        calls.clear()
        stats = sync(t, src, "partial")
        assert calls[0] == items[-1] and len(calls) == 100
        assert stats["added"] == 1 and stats["failed"] == 99
        assert {"empty", "scan_limit"} <= set(stats["issues"])
        assert call(t, "library", q="虚构样品编号100")["total"] == 1
        assert not call(t, "sources")[0]["last_success"]
    for n, item in enumerate(items[:-1]):
        fill(item, kind, n)
    with reopened(paths) as t:
        calls.clear()
        stats = sync(t, src)
        assert len(calls) == stats["added"] == stats["checked"] == 100
        assert stats["duplicates"] == 0 and items[-1] not in calls
        assert call(t, "library")["total"] == 101
        assert sync(t, src)["checked"] == 0 and len(calls) == 100


def test_one_daily_file_over_parser_limit_cannot_block_its_neighbor(paths, tmp_path):
    folder, (large, other) = folder_items(tmp_path, "grok_folder", 2)
    # Still below the byte cap. 15,001 recognized rows exceed the non-streaming parser limit.
    filler = '{"role":"user","text":"x"}\n'
    first = json.dumps(delivery(1), ensure_ascii=False)
    large.write_text(filler * 15_000 + first, encoding="utf-8")
    assert large.stat().st_size < 1024 * 1024
    write(other, delivery(1, total=1, request="unrelated", caption="另一条独立消息"))
    with reopened(paths) as t:
        src = grant(t, "grok_folder", folder)
        result = sync(t, src, "partial")
        assert result["added"] == result["failed"] == 1
        assert "too_large" in result["issues"]
        assert digest("daily", large.name) not in snapshot(t, src)
        assert call(t, "news", q="另一条独立消息")["total"] == 1
    with reopened(paths) as t:
        assert sync(t, src, "failed")["checked"] == 0
        large.write_text(filler * 14_999 + first, encoding="utf-8")
        result = sync(t, src, "partial")
        assert result["added"] == 1 and result["missing"] == 2
        assert "incomplete" in result["issues"]
        write(large, delivery(3), delivery(1), delivery(2), delivery(1))
        result = sync(t, src)
        assert result["added"] == 2 and result["duplicates"] == 2
        assert call(t, "news")["total"] == call(t, "library")["total"] == 4


def test_retry_order_rotates_after_more_than_one_budget_and_rechecks_grant(
    paths, tmp_path, monkeypatch
):
    folder, items = folder_items(tmp_path, "reports", 5)
    monkeypatch.setattr(scheduler, "MAX_FILES", 2)
    read = scheduler.read_bytes
    calls = []

    def count(item, *args):
        calls.append(item)
        return read(item, *args)

    monkeypatch.setattr(scheduler, "read_bytes", count)
    with reopened(paths) as t:
        src = grant(t, "reports", folder)
        for _ in range(3):
            assert sync(t, src, "failed")["failed"] == 2
        assert calls == items + items[:1]
        route = "sources/" + src["id"]
        off = call(t, route, "PATCH", enabled=False, **consent(src))
        assert launch(t, off, 409)["error"]["code"] == "paused"
        on = call(t, route, "PATCH", enabled=True, **consent(off))
        assert launch(t, src, 409)["error"]["code"] == "stale_version"
        fill(items[0], "reports", 0)
        assert sync(t, on, "partial")["added"] == 1
        assert calls[6:] == items[:2]


def test_future_files_keep_their_retry_without_blocking_today(paths, tmp_path):
    folder, items = folder_items(tmp_path, "grok_folder", 101)
    for n, item in enumerate(items[:-1]):
        write(item, delivery(1, total=1, request=str(n), at=NINE + DAY, caption=f"明日样本{n}"))
    fill(items[-1], "grok_folder", 100)
    with reopened(paths) as t:
        src = grant(t, "grok_folder", folder)
        first = sync(t, src, "partial")
        assert first["added"] == 0 and "scan_limit" in first["issues"]
    with reopened(paths) as t:
        assert sync(t, src, "partial")["added"] == 1
        assert call(t, "news", q="虚构样品编号100")["total"] == 1
        assert call(t, "news", q="明日样本")["total"] == 0
    with reopened(paths, NINE + DAY) as t:
        assert sync(t, src)["added"] == 100
        assert call(t, "library")["total"] == 101
        assert sync(t, src)["checked"] == 0


def test_failed_daily_parse_does_not_transfer_gap_to_good_file(paths, tmp_path):
    folder, (bad, good) = folder_items(tmp_path, "grok_folder", 2)
    bad.write_text("broken\n" + '{"role":"user","text":"x"}\n' * 15001, encoding="utf-8")
    fill(good, "grok_folder", 1)
    with reopened(paths) as t:
        src = grant(t, "grok_folder", folder)
        first = sync(t, src, "partial")
        assert "invalid_text" in first["issues"] and first["added"] == 1
        assert digest("daily", good.name) not in snapshot(t, src).get("gaps", {})
    fill(bad, "grok_folder", 2)
    with reopened(paths) as t:
        assert sync(t, src)["added"] == 1
        assert call(t, "news")["total"] == 2


def test_ai_folder_row_limit_is_local_but_deadline_is_global(paths, tmp_path, monkeypatch):
    folder = tmp_path / "inbox"
    folder.mkdir()
    for n in range(2):
        (folder / f"piece{n}.json").touch()
    large, good = list(documents.direct_files(folder))
    # Exercise all 120 raw windows with a smaller test page. Neither input exceeds the byte cap.
    monkeypatch.setattr(transcripts, "TRANSCRIPT_ROWS", 2)
    write_export(large, [{"role": "tool"}] * 241)
    write_export(good, turns())
    with signed(sandbox(paths, lambda _: ({"kimi": "Kimi"}, False))) as t:
        allow(t)
        src = connect(t, choice(folder), automatic=False)["sources"][0]
        first = wait(t, src["recent"])
        assert first["state"] == "partial" and first["stats"]["added"] == 1
        assert first["stats"]["issues"] == ["too_large"]
        assert call(t, "library")["total"] == 1
        write_export(large, turns("哪种虚构材料耐热？", "甲样品耐热。"))
        parse = scheduler.export_messages

        def timed_out(*args, active):
            active.__self__.expires = 0
            return parse(*args, active=active)

        with monkeypatch.context() as patch:
            patch.setattr(scheduler, "export_messages", timed_out)
            assert sync(t, src, "partial")["issues"] == ["scan_limit"]
        assert sync(t, src)["added"] == 1
        assert call(t, "library")["total"] == 2


@pytest.mark.parametrize("abort_at", [1, 2])
def test_interrupted_flush_never_counts_an_uncommitted_receipt(paths, tmp_path, monkeypatch, abort_at):
    folder, items = folder_items(tmp_path, "reports", 3)
    for n, item in enumerate(items):
        fill(item, "reports", n)
    checkpoint = scheduler.Collector.checkpoint

    def before_commit(self, *args, **kwargs):
        checkpoint(self, *args, **kwargs)
        if self.stats.checked == abort_at:
            raise ReadIssue("interrupted")

    with reopened(paths) as t:
        src = grant(t, "reports", folder)
        with monkeypatch.context() as patch:
            patch.setattr(scheduler.Collector, "checkpoint", before_commit)
            result = sync(t, src, "interrupted")
        assert result["added"] == result["checked"] == abort_at - 1
        assert call(t, "library")["total"] == abort_at - 1
        assert digest(items[abort_at - 1].name) not in snapshot(t, src)
    with reopened(paths) as t:
        assert call(t, "sources")[0]["recent"]["stats"] == result
        resumed = sync(t, src)
        assert resumed["added"] == resumed["checked"] == 4 - abort_at
        assert not resumed["duplicates"] and call(t, "library")["total"] == 3


@pytest.mark.parametrize("kind", ["reports", "grok_folder"])
def test_deadline_stops_the_run_but_slow_item_does_not_monopolize_retries(
    paths, tmp_path, monkeypatch, kind
):
    folder, items = folder_items(tmp_path, kind, 2)
    for n, item in enumerate(items):
        fill(item, kind, n)
    reader = daily if kind == "grok_folder" else scheduler
    read = reader.read_bytes
    active = scheduler.Collector.active
    attempts = []

    def slow(item, *args):
        attempts.append(item)
        return read(item, *args)

    def clock(self, *, force=False):
        if attempts and attempts[-1] == items[0]:
            self.expires = 0
        return active(self, force=force)

    with monkeypatch.context() as patch:
        patch.setattr(reader, "read_bytes", slow)
        patch.setattr(scheduler.Collector, "active", clock)
        with reopened(paths) as t:
            src = grant(t, kind, folder)
            assert sync(t, src, "partial")["issues"] == ["scan_limit"]
            assert attempts == items[:1] and call(t, "library")["total"] == 0
        attempts.clear()
        with reopened(paths) as t:
            assert sync(t, src, "partial")["added"] == 1
            assert attempts == items[::-1]
            assert call(t, "library", q="虚构样品编号001")["total"] == 1
    with reopened(paths) as t:
        assert sync(t, src)["added"] == 1
        assert call(t, "library")["total"] == 2
