import "@testing-library/jest-dom/vitest";
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DeviceKeys } from "@/phone/device";
import { Phone } from "@/phone/phone";
import { newsSchema, feedSchema, type FeedQuery } from "@/phone/projection";
import { pageFor } from "@/phone/route";
import { Reader } from "@/phone/session";
import { live } from "./journal-samples";

type Flavor = "extended" | "excerpt" | "feed";
const device = { id: "in-memory-only" } as DeviceKeys;
const sample = (n: number) => "虚构分页第" + n + "条";
function fixture(n: number, flavor: Flavor, count: number, missing = false) {
  const text = sample(n) + "核准正文";
  const source = "虚构资讯";
  const slot = {
    section: "news",
    day: null,
    time_info: {
      datetime: null,
      precision: "unknown",
      basis: "unknown",
      label: "时间未注明",
    },
    story: {
      ...live.news[0],
      title: sample(n),
      excerpt: "虚构公开摘录",
      source,
      url: "",
      stated_time: false,
    },
  };
  const original = {
    state: "available",
    text,
    source,
    url: "",
    position: null,
  };
  const rows = flavor === "extended" ? [{ ...slot, original }] : [slot];
  const page = {
    today: "2026-12-27",
    items: missing ? [] : rows,
    next_page:
      n + 1 < count
        ? { cutoff: null, before: null, news_offset: n + 1, offset: 0 }
        : null,
  };
  return flavor === "feed"
    ? feedSchema.parse({ ...page, schema_version: "phone.feed.v1" })
    : newsSchema.parse({ ...page, schema_version: "phone.news.v1" });
}

async function load(flavor: Flavor, count = 6) {
  const pages = Array.from({ length: count }, (_, i) =>
    fixture(i, flavor, count),
  );
  const forbidden = vi.fn(async () => {
    throw Error("no device operations in this test");
  });
  const read = vi.fn(
    async (_id: DeviceKeys, signal: AbortSignal, q: FeedQuery = {}) => {
      signal.throwIfAborted();
      return pages[q.news_offset ?? 0];
    },
  );
  const negotiate = vi.fn(async () => ({
    paired: true,
    capabilities: [pages[0].schema_version],
  }));
  const api = {
    negotiate,
    status: forbidden,
    exchange: forbidden,
    logout: forbidden,
    read: forbidden,
    news: async (...args: Parameters<typeof read>) =>
      newsSchema.parse(await read(...args)),
    feed: async (...args: Parameters<typeof read>) =>
      feedSchema.parse(await read(...args)),
  };
  const close = vi.fn();
  const storage = vi.fn(async (input?: DeviceKeys | string) => {
    if (input !== undefined) throw Error("unexpected device write");
    return device;
  });
  const reader = new Reader(pageFor("#feed"), api, storage, true);
  await reader.start(null, close);
  for (let n = 1; n < Math.min(count, 6); n++) await reader.more();
  expect(reader.snapshot().feed).toHaveLength(Math.min(count, 6));
  read.mockClear();
  negotiate.mockClear();
  const withdraw = (n: number) => {
    pages[n] = fixture(n, flavor, count, true);
  };
  return {
    reader,
    pages,
    read,
    negotiate,
    close,
    storage,
    forbidden,
    withdraw,
  };
}

beforeEach(() => {
  history.replaceState(null, "", "#feed");
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      throw Error("unexpected HTTP");
    }),
  );
  vi.stubGlobal("scrollTo", vi.fn());
});
afterEach(() => {
  cleanup();
  expect(fetch).not.toHaveBeenCalled();
  vi.clearAllTimers();
  vi.useRealTimers();
});

describe("withdrawal across six loaded windows, without network or keys", () => {
  it.each(["extended", "excerpt", "feed"] as const)(
    "limits %s retention across every older position",
    async (flavor) => {
      const delays: number[] = [];
      for (let n = 1; n <= 5; n++) {
        const { reader, storage, close, forbidden, withdraw, read, negotiate } =
          await load(flavor);
        const start = Date.now();
        withdraw(n);
        for (
          let tick = 0;
          tick < 10 && reader.snapshot().feed?.length === 6;
          tick++
        ) {
          const calls = read.mock.calls.length;
          const statuses = negotiate.mock.calls.length;
          await vi.advanceTimersToNextTimerAsync();
          expect(negotiate.mock.calls.length - statuses).toBe(1);
          expect(read.mock.calls.length - calls).toBeLessThanOrEqual(3);
        }
        delays.push(Date.now() - start);
        expect(reader.snapshot().feed).toHaveLength(1);
        expect(JSON.stringify(reader.snapshot())).not.toContain(sample(n));
        expect(close).not.toHaveBeenCalled();
        expect(forbidden).not.toHaveBeenCalled();
        expect(storage.mock.calls.every((args) => args.length === 0)).toBe(
          true,
        );
        reader.suspend();
        expect(vi.getTimerCount()).toBe(0);
      }
      console.info("synthetic six-window withdrawal (ms)", flavor, delays);
      expect(Math.max(...delays)).toBeLessThanOrEqual(18000);
    },
  );

  it("clears the slowest withdrawn original from a rendered list without reload", async () => {
    const { reader, withdraw, close } = await load("extended");
    render(<Phone reader={reader} />);
    expect(document.body).toHaveTextContent(sample(4) + "核准正文");
    withdraw(4);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(18000);
    });
    expect(document.body).not.toHaveTextContent(sample(4));
    expect(document.body).toHaveTextContent(sample(0));
    expect(close).not.toHaveBeenCalled();
  });
  it("keeps the open article first and still revisits every other window", async () => {
    const { reader, read, negotiate, withdraw } = await load("extended");
    reader.viewing(1);
    withdraw(5);
    await vi.advanceTimersByTimeAsync(18000);
    expect(reader.snapshot().feed).toHaveLength(1);
    expect(negotiate.mock.calls.length).toBeLessThanOrEqual(5);
    const calls = read.mock.calls.map((a) => a[2]?.news_offset ?? 0);
    expect(calls[0]).toBe(0);
    expect(calls[1]).toBe(1);
    expect(calls).toContain(5);
    expect(calls.length).toBeLessThanOrEqual(15);
  });
  it("hiding the reader aborts a pending older confirmation and rejects a late reply", async () => {
    const { reader, pages, read, close } = await load("extended");
    const hold = Promise.withResolvers<(typeof pages)[number]>();
    read.mockResolvedValueOnce(pages[0]).mockReturnValueOnce(hold.promise);
    await vi.advanceTimersToNextTimerAsync();
    expect(read).toHaveBeenCalledTimes(2);
    reader.hide();
    hold.resolve(pages[1]);
    await vi.advanceTimersByTimeAsync(90000);
    expect(reader.snapshot().feed).toBeUndefined();
    expect(close).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });
});
