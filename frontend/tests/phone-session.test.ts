import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DeviceKeys } from "@/phone/device";
import { StorageFailure } from "@/phone/device";
import { Reader } from "@/phone/session";
import { pageFor } from "@/phone/route";
import { ReaderFault } from "@/phone/transport";
import type { FeedQuery } from "@/phone/projection";
import type { Feed, Progress, Projects, Slot } from "@/phone/projection";

const card: Progress = {
  alias: "测量工具",
  stage: "校准",
  updated: "2026-12-31T23:59",
  latest: "样本已经去重。",
  next: "复核离群值",
  due: "2027-01-01",
  history: [
    ["12 月 30 日", "收齐记录。"],
    ["2026-12-31", "核对重复项。"],
  ],
};
const projectPage: Projects = {
  schema_version: "phone.projects.v1",
  items: [card],
};
const item: Slot = {
  section: "news",
  day: "2026-12-30",
  time_info: {
    basis: "original",
    precision: "day",
    datetime: "2026-12-30",
    label: "原文 · 2026 年 12 月 30 日",
  },
  story: {
    state: "available",
    title: "测量精度更新",
    topic: "测量",
    excerpt: "支持按来源筛选。",
    source: "每日摘录",
    kind: "lead",
    published_at: 1798560000000,
    received_at: null,
    late: false,
    stated_date: true,
    stated_time: false,
    url: "",
    method: "",
    step: "",
  },
};
const feed: Feed = {
  schema_version: "phone.feed.v1",
  today: "2027-01-01",
  items: [item],
  next_page: {
    before: null,
    offset: 0,
    cutoff: 1798689600000,
    news_offset: 12,
  },
};
const last: Feed = {
  ...feed,
  items: [
    {
      ...item,
      section: "product",
      story: { ...item.story, title: "怎样核对表格" },
    },
  ],
  next_page: null,
};

const device: DeviceKeys = {
  id: "a".repeat(32),
  outbound: {} as CryptoKey,
  inbound: {} as CryptoKey,
};
const second = { ...device, id: "b".repeat(32) };
const empty = { ...projectPage, items: [] };
const progress = pageFor("#projects");
const list = pageFor("#feed");
function delayed<T>() {
  let release!: (value: T) => void;
  let signal!: () => void;
  const request = new Promise<T>((resolve) => {
    release = resolve;
  });
  const called = new Promise<void>((resolve) => {
    signal = resolve;
  });
  return {
    release,
    called,
    run: () => {
      signal();
      return request;
    },
  };
}

function setup(page = progress) {
  let current: DeviceKeys | undefined = device;
  const storage = vi.fn(async (value?: string | DeviceKeys) => {
    const before = current;
    if (typeof value === "string") {
      if (current?.id === value) current = undefined;
    } else if (value) current = value;
    return before;
  });
  const api = {
    exchange: vi.fn(async () => ({
      session: second,
      challenge: { digits: "000000", expires_at: 1 },
    })),
    status: vi.fn(async () => true),
    negotiate: vi.fn(
      async (): Promise<{ paired: boolean; capabilities?: string[] }> => ({
        paired: true,
        capabilities: ["phone.feed.v1", "phone.projects.v1"],
      }),
    ),
    logout: vi.fn(async () => {}),
    read: vi.fn(async () => {
      throw new Error("not a brief");
    }),
    projects: vi.fn(
      async (_keys: DeviceKeys, signal: AbortSignal): Promise<Projects> => {
        signal.throwIfAborted();
        return projectPage;
      },
    ),
    feed: vi.fn(
      async (
        _keys: DeviceKeys,
        signal: AbortSignal,
        q?: FeedQuery,
      ): Promise<Feed> => {
        signal.throwIfAborted();
        return q?.news_offset ? last : feed;
      },
    ),
  };
  const reader = new Reader(page, api, storage);
  return {
    api,
    storage,
    reader,
    replace: (value?: DeviceKeys) => {
      current = value;
    },
    device: () => current,
  };
}
beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.clearAllTimers();
  vi.useRealTimers();
});

describe("active device and session lifecycle", () => {
  it("keeps the new projects operation separate from editions and does not retain project data on leaving", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    expect(reader.snapshot().projects).toEqual(projectPage);
    expect(api.projects).toHaveBeenCalledExactlyOnceWith(
      device,
      expect.any(AbortSignal),
    );
    expect(api.feed).not.toHaveBeenCalled();
    expect(api.read).not.toHaveBeenCalled();
    const next = reader.navigate(list);
    expect(reader.snapshot().projects).toBeUndefined();
    await next;
    expect(reader.snapshot().feed).toEqual([feed]);
    await reader.navigate(pageFor("#connection"));
    expect(reader.snapshot().feed).toBeUndefined();
    expect(api.read).not.toHaveBeenCalled();
    expect(api.negotiate).toHaveBeenCalledTimes(3);
  });
  it("refreshes the scoped page even when device status remains paired", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    api.projects.mockResolvedValue(empty);
    await vi.advanceTimersByTimeAsync(18000);
    expect(reader.snapshot().projects).toEqual(empty);
    expect(JSON.stringify(reader.snapshot())).not.toContain(card.alias);
    expect(api.projects).toHaveBeenCalledTimes(2);
  });
  it("does not restore a slow project response after a newer empty response", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    const older = delayed<Projects>();
    api.projects.mockImplementationOnce(older.run).mockResolvedValueOnce(empty);
    const pending = reader.refresh();
    await older.called;
    expect(reader.snapshot().projects).toBeUndefined();
    const signal = api.projects.mock.calls.at(-1)![1];
    await reader.refresh();
    expect(signal.aborted).toBe(true);
    older.release(projectPage);
    await pending;
    expect(reader.snapshot().projects).toEqual(empty);
  });
  it.each(["hide", "suspend", "offline", "invalidate", "logout"] as const)(
    "rejects a late background response after %s",
    async (action) => {
      const { reader, api } = setup();
      await reader.start(null);
      const slow = delayed<Projects>();
      api.projects.mockImplementationOnce(slow.run);
      await vi.advanceTimersByTimeAsync(18000);
      await slow.called;
      if (action === "invalidate") reader.invalidate(device.id);
      else await reader[action]();
      slow.release(projectPage);
      await vi.advanceTimersByTimeAsync(65000);
      expect(reader.snapshot().projects).toBeUndefined();
      expect(reader.snapshot().feed).toBeUndefined();
      expect(vi.getTimerCount()).toBe(0);
    },
  );
  it.each(["offline", "mismatch", "rate", "missing", "denied"] as const)(
    "immediately hides previous project rows on %s",
    async (kind) => {
      const { api, reader } = setup();
      await reader.start(null);
      api.projects.mockRejectedValueOnce(new ReaderFault(kind));
      await vi.advanceTimersByTimeAsync(18000);
      expect(reader.snapshot().screen).not.toBe("reading");
      expect(reader.snapshot().projects).toBeUndefined();
      expect(JSON.stringify(reader.snapshot())).not.toContain(card.latest);
      if (kind === "denied") expect(reader.snapshot().screen).toBe("expired");
    },
  );
  it("drops cards and stops reading when the device store disappears", async () => {
    const { reader, storage } = setup();
    await reader.start(null);
    storage.mockRejectedValueOnce(new StorageFailure());
    await reader.refresh();
    expect(reader.snapshot().screen).toBe("storage");
    expect(reader.snapshot().projects).toBeUndefined();
  });
  it("fails closed on same-tab device replacement without a broadcast", async () => {
    const { reader, api, replace, device: now } = setup();
    await reader.start(null);
    const slow = delayed<Projects>();
    api.projects.mockImplementationOnce(slow.run);
    const active = reader.refresh();
    await slow.called;
    replace(second);
    slow.release(projectPage);
    await active;
    expect(reader.snapshot().screen).toBe("expired");
    expect(reader.snapshot().projects).toBeUndefined();
    expect(now()).toBe(second);
  });
  it("never restores a stale read over a newer device or after expiry", async () => {
    const { reader, api, replace } = setup();
    await reader.start(null);
    replace();
    await reader.refresh();
    expect(api.projects).toHaveBeenCalledOnce();
    expect(reader.snapshot().screen).toBe("expired");
    expect(reader.snapshot().projects).toBeUndefined();
    await reader.navigate(list);
    expect(api.feed).not.toHaveBeenCalled();
  });
  it("notifies the other tab of the superseded device, without a second pairing POST", async () => {
    const { reader, api, device: now } = setup();
    const broadcast = vi.fn();
    await reader.start({ id: second.id, publicKey: "local" }, broadcast);
    expect(broadcast).toHaveBeenCalledExactlyOnceWith(device.id);
    expect(now()).toBe(second);
    expect(reader.snapshot().screen).toBe("waiting");
    await vi.advanceTimersByTimeAsync(2000);
    expect(api.exchange).toHaveBeenCalledOnce();
    expect(reader.snapshot().projects).toEqual(projectPage);
  });
  it("discards the first read when the tab becomes hidden while loading", async () => {
    const { reader, api } = setup();
    const pending = delayed<Projects>();
    api.projects.mockImplementationOnce(pending.run);
    const start = reader.start(null);
    await pending.called;
    reader.hide();
    pending.release(projectPage);
    await start;
    expect(reader.snapshot().projects).toBeUndefined();
    expect(vi.getTimerCount()).toBe(0);
    api.projects.mockResolvedValueOnce(empty);
    await reader.resume();
    expect(reader.snapshot().projects).toEqual(empty);
  });
  it("does not overwrite navigation while the first phone data request is outstanding", async () => {
    const { reader, api } = setup(list);
    const pending = delayed<Feed>();
    api.feed.mockImplementationOnce(pending.run);
    const start = reader.start(null);
    await pending.called;
    await reader.navigate(progress);
    pending.release(feed);
    await start;
    expect(reader.snapshot().feed).toBeUndefined();
    expect(reader.snapshot().projects).toEqual(projectPage);
  });
  it("clears a reading on loss of connectivity and checks the active device before resuming", async () => {
    const { reader, replace, api } = setup(list);
    await reader.start(null);
    reader.offline();
    expect(reader.snapshot()).toMatchObject({
      fault: "offline",
      stopped: true,
    });
    expect(reader.snapshot().feed).toBeUndefined();
    replace(second);
    await reader.resume();
    expect(reader.snapshot().screen).toBe("expired");
    expect(api.feed).toHaveBeenCalledOnce();
  });
});

describe("phone feed continuation", () => {
  it("follows the exact public cursor once, with no before or search properties", async () => {
    const { reader, api } = setup(list);
    await reader.start(null);
    const first = reader.more();
    await reader.more();
    await first;
    expect(reader.snapshot().feed).toEqual([feed, last]);
    expect(api.feed.mock.calls.at(-1)?.[2]).toEqual({
      cutoff: 1798689600000,
      offset: 0,
      news_offset: 12,
    });
    await reader.more();
    expect(api.feed).toHaveBeenCalledTimes(3);
  });
  it("clears the whole stream on a changed grant before pagination", async () => {
    const { reader, api } = setup(list);
    await reader.start(null);
    api.feed.mockResolvedValueOnce({ ...feed, items: [], next_page: null });
    await reader.more();
    expect(reader.snapshot().feed?.flatMap((p) => p.items)).toEqual([]);
    expect(api.feed).toHaveBeenCalledTimes(2);
  });
  it("checks older pages too and drops them if a previously delivered story was withdrawn", async () => {
    const { reader, api } = setup(list);
    await reader.start(null);
    await reader.more();
    api.feed
      .mockResolvedValueOnce(feed)
      .mockResolvedValueOnce({ ...last, items: [] });
    await vi.advanceTimersByTimeAsync(18000);
    expect(reader.snapshot().feed).toEqual([feed]);
    expect(JSON.stringify(reader.snapshot())).not.toContain(
      last.items[0].story.title,
    );
  });
  it("drops the entire feed when an older request fails", async () => {
    const { reader, api } = setup(list);
    await reader.start(null);
    api.feed
      .mockResolvedValueOnce(feed)
      .mockRejectedValueOnce(new ReaderFault("denied"));
    await reader.more();
    expect(reader.snapshot().screen).toBe("expired");
    expect(reader.snapshot().feed).toBeUndefined();
  });
  it("does not append older stories after changing to projects", async () => {
    const { reader, api } = setup(list);
    await reader.start(null);
    const pending = delayed<Feed>();
    api.feed.mockResolvedValueOnce(feed).mockImplementationOnce(pending.run);
    const next = reader.more();
    await pending.called;
    await reader.navigate(progress);
    pending.release(last);
    await next;
    expect(reader.snapshot().feed).toBeUndefined();
    expect(reader.snapshot().projects).toEqual(projectPage);
  });
  it("fails closed on a repeated cursor", async () => {
    const { reader, api } = setup(list);
    await reader.start(null);
    api.feed.mockResolvedValue(feed);
    await reader.more();
    expect(reader.snapshot().fault).toBe("invalid");
    expect(reader.snapshot().feed).toBeUndefined();
  });
});
