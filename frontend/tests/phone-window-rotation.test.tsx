import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  render,
  fireEvent,
  screen,
  within,
} from "@testing-library/react";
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
  for (let n = 1; n < count; n++) await reader.more();
  expect(reader.snapshot().feed).toHaveLength(count);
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
  vi.unstubAllGlobals();
});

// The fixture has exactly one item per page. All replies are immediate. Page
// zero is always the first. Older page indices start at one.
const cadence = (n: number) =>
  Math.max(4_500, Math.floor(18_000 / Math.max(1, n - 2)));
const switches = (n: number) => (n < 4 ? [1] : n === 4 ? [1, 3] : [2, 2, 1]);

async function timeWithdrawal(
  count: number,
  target: number,
  views: number[],
  flavor: Flavor = "extended",
) {
  const { reader, read, negotiate, withdraw, forbidden, storage, close } =
    await load(flavor, count);
  const started = Date.now();
  const trace: number[][] = [];
  withdraw(target);
  for (let i = 0; i < count && reader.snapshot().feed?.length === count; i++) {
    const selected = views[Math.min(i, views.length - 1)];
    reader.viewing(selected);
    const from = read.mock.calls.length;
    await vi.advanceTimersByTimeAsync(cadence(count));
    const calls = read.mock.calls
      .slice(from)
      .map((c) => c[2]?.news_offset ?? 0);
    expect(negotiate).toHaveBeenCalledTimes(i + 1);
    expect(calls[0]).toBe(0);
    if (selected > 0) expect(calls[1]).toBe(selected);
    expect(calls.length).toBeLessThanOrEqual(3);
    expect(new Set(calls).size).toBe(calls.length);
    trace.push(calls.slice(1));
  }
  const ms = Date.now() - started;
  expect(reader.snapshot().feed).toHaveLength(1);
  expect(JSON.stringify(reader.snapshot())).not.toContain(sample(target));
  expect(forbidden).not.toHaveBeenCalled();
  expect(close).not.toHaveBeenCalled();
  expect(storage.mock.calls.every((args) => args.length === 0)).toBe(true);
  reader.suspend();
  expect(vi.getTimerCount()).toBe(0);
  return { ms, trace };
}

describe("R7 rotation evidence with a synthetic local clock", () => {
  it.each(["extended", "excerpt", "feed"] as const)(
    "covers a switch between old articles within 18s on six %s windows",
    async (flavor) => {
      const run = await timeWithdrawal(6, 4, [2, 2, 1], flavor);
      console.info("six-page switch", flavor, JSON.stringify(run));
      expect(run.ms).toBeLessThanOrEqual(18_000);
    },
  );

  it("measures every withdrawn position with list, pinned and moving selections", async () => {
    const rows = [];
    for (const n of [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]) {
      const traces = [];
      for (const positions of [[-1], [1], switches(n)]) {
        const delays = [];
        for (let target = 1; target < n; target++) {
          const { ms } = await timeWithdrawal(n, target, positions);
          delays.push(ms);
        }
        traces.push({ positions, delays, maximum: Math.max(...delays) });
      }
      const [list, pinned, moving] = traces;
      const row = {
        n,
        step: cadence(n),
        list: list.maximum,
        pinned: pinned.maximum,
        moving: moving.maximum,
        witness: switches(n),
        slowest: moving.delays.indexOf(moving.maximum) + 1,
      };
      rows.push(row);
      console.info("Window timings", JSON.stringify(row));
      expect(row.list).toBe(Math.ceil((n - 1) / 2) * row.step);
      expect(row.pinned).toBe(Math.max(1, n - 2) * row.step);
      expect(row.moving).toBeLessThanOrEqual((n - 1) * row.step);
    }
    expect(rows.filter((x) => x.n <= 6 && x.moving > 18_000)).toEqual([]);
  }, 30_000);

  it("changes the open article with the rendered previous button before the third poll", async () => {
    const { reader, withdraw, read, negotiate, storage, close, forbidden } =
      await load("extended", 6);
    render(<Phone reader={reader} />);
    fireEvent.click(document.querySelectorAll(".stream-title")[2]);
    expect(document.querySelector(".room-full-text")).toHaveTextContent(
      sample(2),
    );
    const trace = [];
    const start = Date.now();
    withdraw(4);
    for (let i = 0; i < 6 && reader.snapshot().feed?.length === 6; i++) {
      if (i === 2) {
        const nav = screen.getByRole("navigation", { name: "文章导航" });
        fireEvent.click(within(nav).getByRole("button", { name: /^上一篇$/ }));
        expect(document.querySelector(".room-full-text")).toHaveTextContent(
          sample(1),
        );
      }
      const before = read.mock.calls.length;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(4500);
      });
      const sequence = read.mock.calls
        .slice(before)
        .map((c) => c[2]?.news_offset ?? 0);
      expect(sequence.slice(0, 2)).toEqual([0, i < 2 ? 2 : 1]);
      expect(sequence.length).toBeLessThanOrEqual(3);
      expect(negotiate).toHaveBeenCalledTimes(i + 1);
      trace.push(sequence);
    }
    const ms = Date.now() - start;
    console.info("mounted reader", JSON.stringify({ ms, trace }));
    expect(document.querySelectorAll(".stream-title")).toHaveLength(1);
    expect(document.querySelector(".room-full-text")).toBeNull();
    expect(document.body).not.toHaveTextContent(sample(4));
    expect(reader.snapshot().feed).toHaveLength(1);
    expect(JSON.stringify(reader.snapshot())).not.toContain(sample(4));
    expect(storage.mock.calls.every((args) => args.length === 0)).toBe(true);
    expect(forbidden).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
    act(() => reader.suspend());
    expect(ms).toBeLessThanOrEqual(18_000);
  });
});

// Each 0 means no priority old page. A path includes every old page or a
// withdrawal there could survive until the next poll. A real difference
// short-circuits immediately, so use unchanged replies to enumerate coverage.
it("covers all old positions for every 18-second selection sequence at fixed depth 2–6", async () => {
  const misses = [];
  for (let n = 2; n <= 6; n++) {
    const steps = Math.max(1, n - 2);
    const paths = n ** steps;
    let incomplete = 0;
    let firstMiss: unknown;
    for (let code = 0; code < paths; code++) {
      const { reader, read, negotiate, forbidden, close, storage } = await load(
        "extended",
        n,
      );
      const seen = new Set<number>();
      const views = [];
      const calls = [];
      for (let tick = 0; tick < steps; tick++) {
        const selected = Math.floor(code / n ** tick) % n;
        views.push(selected);
        reader.viewing(selected || -1);
        const before = read.mock.calls.length;
        await vi.advanceTimersByTimeAsync(cadence(n));
        const indices = read.mock.calls
          .slice(before)
          .map((c) => c[2]?.news_offset ?? 0);
        expect(indices[0]).toBe(0);
        if (selected) expect(indices[1]).toBe(selected);
        expect(indices).toHaveLength(Math.min(3, n));
        expect(new Set(indices).size).toBe(indices.length);
        indices.forEach((v) => seen.add(v));
        calls.push(indices);
      }
      expect(negotiate).toHaveBeenCalledTimes(steps);
      expect(forbidden).not.toHaveBeenCalled();
      expect(close).not.toHaveBeenCalled();
      expect(storage.mock.calls.every((args) => args.length === 0)).toBe(true);
      if (seen.size !== n) {
        incomplete++;
        firstMiss ??= {
          views,
          calls,
          missing: Array.from({ length: n }, (_, x) => x).filter(
            (v) => !seen.has(v),
          ),
        };
      }
      reader.suspend();
    }
    const summary = { n, paths, incomplete, firstMiss };
    console.info("Window coverage", JSON.stringify(summary));
    if (incomplete) misses.push(summary);
  }
  expect(misses).toEqual([]);
}, 60_000);

it("also removes a withdrawn first-page item on the first scheduled check", async () => {
  const { reader, read, withdraw, negotiate } = await load("extended", 1);
  expect(reader.snapshot().feed?.[0].items).toHaveLength(1);
  withdraw(0);
  await vi.advanceTimersByTimeAsync(17999);
  expect(reader.snapshot().feed?.[0].items).toHaveLength(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(reader.snapshot().feed?.[0].items).toEqual([]);
  expect(negotiate).toHaveBeenCalledOnce();
  expect(read).toHaveBeenCalledOnce();
  reader.suspend();
});

it.each([0, 100, 500])(
  "reports time in the presence of %i ms per synthetic reply",
  async (lag) => {
    const {
      reader,
      pages,
      withdraw,
      read,
      negotiate,
      storage,
      close,
      forbidden,
    } = await load("extended", 6);
    const pause = () =>
      lag
        ? new Promise<void>((resolve) => setTimeout(resolve, lag))
        : Promise.resolve();
    negotiate.mockImplementation(async () => {
      await pause();
      return { paired: true, capabilities: [pages[0].schema_version] };
    });
    read.mockImplementation(
      async (_id: DeviceKeys, signal: AbortSignal, q: FeedQuery = {}) => {
        await pause();
        signal.throwIfAborted();
        return pages[q.news_offset ?? 0];
      },
    );
    const start = Date.now();
    let removedAt = 0;
    const unsubscribe = reader.subscribe(() => {
      if (reader.snapshot().feed?.length === 1) removedAt = Date.now() - start;
    });
    withdraw(4);
    for (let round = 0; round < 4; round++) {
      reader.viewing(round < 2 ? 2 : 1);
      await vi.advanceTimersByTimeAsync(4500 + 4 * lag);
    }
    unsubscribe();
    expect(reader.snapshot().feed).toHaveLength(1);
    expect(negotiate).toHaveBeenCalledTimes(4);
    expect(read).toHaveBeenCalledTimes(12);
    expect(removedAt).toBe(18000 + 16 * lag);
    console.info(
      "delayed six-page renewal",
      JSON.stringify({ lag, removedAt, operations: 16 }),
    );
    expect(storage.mock.calls.every((args) => args.length === 0)).toBe(true);
    expect(forbidden).not.toHaveBeenCalled();
    expect(close).not.toHaveBeenCalled();
    reader.suspend();
  },
);
