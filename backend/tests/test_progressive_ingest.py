"""Exercise the native daily reader, persisted library and paged news using synthetic deliveries."""

import pytest
from library_support import call, grant, launch, sync, wait
from test_grok_daily import MINUTE, NINE
from test_native_deliveries import direct, fixture_blob

from app.tools import conversations, daily

HEADER = "AI 产品经理日报 2026-12-31"


def title(n):
    return f"虚构图文检索复测样本 {n:03}"


def url(n):
    return f"https://paper.example.org/fixture/{n:03}"


def line(n):
    return (
        f"【独立评测】{title(n)}｜发布日期：2026-12-30｜可按图注查找｜范围：桌面端｜"
        f"条件：同一片段｜对照：上版仅文字｜结果：可查图注｜局限：无字图片未测｜建议核对原图｜{url(n)}"
    )


def report(first, last, batch=None):
    heading = HEADER
    if batch is not None:
        heading += f" · 模型能力与实测 · 快讯 · 第{batch}批/共3批"
    return "\n".join([heading, *(line(n) for n in range(first, last + 1))])


@pytest.fixture
def source(t, monkeypatch):
    monkeypatch.setattr(conversations, "local_location", lambda kind: t.folder)
    t.now = NINE
    fixture_blob(t.folder, "sample.1", {"entries": []})
    return grant(t, "grok_daily")


def publish(t, *texts):
    # Delivery IDs differ even when the provider retries a batch on the same request.
    entries = [
        direct(text, id=f"event-{seq}", seq=seq, timestampMs=NINE + seq * MINUTE)
        for seq, text in enumerate(texts, 1)
    ]
    fixture_blob(t.folder, "sample.1", {"entries": entries})
    t.now += len(entries) * MINUTE


def verify_all(t, expected):
    # These reports use distinct, unversioned headlines. Each must have one live evidence group.
    page = call(t, "news")
    count = len(expected)
    assert page["total"] == count
    origins = {}
    seen = set()
    while True:
        assert page["groups"]
        for group in page["groups"]:
            (item,) = group["evidence"]
            assert not item["archived"]
            (origin,) = item["origin_ids"]
            if origin not in origins:
                origins[origin] = call(t, "library/" + origin)["body"]
            n = int(item["url"].rsplit("/", 1)[1])
            assert n not in seen
            seen.add(n)
            assert item["title"] == title(n) and item["url"] == url(n)
            assert origins[origin] == expected[n]
        offset = page["offset"] + len(page["groups"])
        if offset >= page["total"]:
            break
        page = call(t, "news", offset=offset)
    assert seen == set(expected)
    assert len(origins) == len(set(expected.values()))
    assert set(origins.values()) == set(expected.values())
    assert call(t, "library", source="grok_daily")["total"] == len(origins)


def test_single_daily_retains_searchable_evidence_after_hundredth_row(t, source):
    text = report(1, 101)
    publish(t, text)
    assert sync(t, source)["added"] == 1
    assert call(t, "news", q=title(101))["total"] == 1
    verify_all(t, dict.fromkeys(range(1, 102), text))


def test_structured_daily_does_not_reject_a_valid_101st_item():
    rows = [
        {"type": "benchmark", "title": title(n), "url": url(n), "result": "可查图注"}
        for n in range(1, 102)
    ]
    parsed = daily.structured({"date": "2026-12-31", "items": rows}, NINE, "synthetic")
    items = daily.parts(parsed.text, parsed.at, NINE)
    assert [(item.title, item.url) for item in items] == [(r["title"], r["url"]) for r in rows]


@pytest.mark.parametrize("nested", [False, True])
def test_four_digit_daily_numbers_start_new_evidence(nested):
    def point(n):
        if nested:
            return f"{n}. **{title(n)}**\n   - 来源：{url(n)}"
        return f"{n}. {title(n)}｜{url(n)}"

    numbers = (999, 1000, 1001)
    text = "\n".join([HEADER, *(point(n) for n in numbers)])
    items = daily.parts(text, NINE, NINE)
    assert [(item.title, item.url) for item in items] == [(title(n), url(n)) for n in numbers]


def test_same_request_out_of_order_batches_and_replay_keep_all_origins(t, source):
    first, second, third = report(1, 100, 1), report(101, 200, 2), report(201, 205, 3)
    received = []
    runs = []
    for text in (third, first, first, second):
        received.append(text)
        publish(t, *received)
        run = wait(t, launch(t, source))
        runs.append(run)
        if len(received) == 4:
            assert run["state"] == "done", run
        else:
            assert run["state"] in {"partial", "done"}, run
    expected = dict.fromkeys(range(1, 101), first)
    expected.update(dict.fromkeys(range(101, 201), second))
    expected.update(dict.fromkeys(range(201, 206), third))
    verify_all(t, expected)
    replay = runs[2]["stats"]
    assert replay["added"] == replay["updated"] == 0
    for n in (1, 100, 101, 200, 201, 205):
        assert call(t, "news", q=title(n))["total"] == 1
    assert sync(t, source)["checked"] == 0


def test_legacy_unbatched_revision_remains_one_report_with_history(t, source):
    initial, revised = report(1, 1), report(2, 2)
    publish(t, initial)
    assert sync(t, source)["added"] == 1
    old = call(t, "news", q=title(1))["groups"][0]["evidence"][0]
    (entry,) = old["origin_ids"]
    publish(t, initial, revised)
    assert sync(t, source)["updated"] == 1
    assert call(t, "news", q=title(1))["total"] == 0
    assert call(t, "news/" + old["id"], status=409)["error"]["code"] == "archived"
    verify_all(t, {2: revised})
    route = "library/" + entry
    current = call(t, route)
    assert current["body"] == revised
    assert len(current["versions"]) == 2
    earlier = next(v for v in current["versions"] if v["reason"] == "import")
    assert call(t, route + "/versions/" + earlier["id"])["body"] == initial
