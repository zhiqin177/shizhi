import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DeviceKeys } from "@/phone/device";
import { Phone } from "@/phone/phone";
import { newsSchema, type FeedQuery } from "@/phone/projection";
import { pageFor } from "@/phone/route";
import { Reader } from "@/phone/session";
import { responseFault } from "@/phone/transport";
import { live } from "./journal-samples";

// Only a synthetic session id, in-memory responses and a fake clock. Never
// invoke device storage, key operations, HTTP or production authentication.
const device = { id: "in-memory" } as DeviceKeys;
const status = {
  paired: true,
  capabilities: ["phone.news.v1", "phone.feed.v1"],
};
const conflict = {
  error: { code: "projection_changed", message: "不向界面转发这段响应" },
};
function changed() {
  return responseFault(Response.json(conflict, { status: 409 }), true);
}
function page(n: number, text: string, next = 0) {
  return newsSchema.parse({
    schema_version: "phone.news.v1",
    today: "2026-12-27",
    items: [
      {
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
          title: "虚构资讯 " + n,
          source: "虚构日报",
          excerpt: "摘录",
          url: "",
          stated_time: false,
        },
        original: {
          state: text ? "available" : "missing",
          text,
          source: text ? "虚构日报" : "",
          url: "",
          position: null,
        },
      },
    ],
    next_page: next
      ? { cutoff: null, before: null, news_offset: next, offset: 0 }
      : null,
  });
}
function setup(pages = [page(0, "虚构旧原文")]) {
  const forbidden = vi.fn(async () => {
    throw Error("unexpected operation");
  });
  const api = {
    negotiate: vi.fn(async () => status),
    news: vi.fn(
      async (_id: DeviceKeys, signal: AbortSignal, q: FeedQuery = {}) => {
        signal.throwIfAborted();
        return pages[q.news_offset ?? 0];
      },
    ),
    status: forbidden,
    read: forbidden,
    exchange: forbidden,
    logout: forbidden,
    feed: forbidden,
  };
  const storage = vi.fn(async (request?: DeviceKeys | string) => {
    if (typeof request === "object") throw Error("unexpected pairing");
    return device;
  });
  const closed = vi.fn();
  const reader = new Reader(pageFor("#feed"), api, storage, true);
  const offsets = () =>
    api.news.mock.calls.map((args) => args[2]?.news_offset ?? 0);
  return { reader, api, pages, closed, storage, forbidden, offsets };
}

beforeEach(() => {
  vi.useFakeTimers();
  history.replaceState(null, "", "#feed");
  vi.stubGlobal("scrollTo", vi.fn());
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      throw Error("unexpected HTTP");
    }),
  );
});
afterEach(() => {
  cleanup();
  expect(fetch).not.toHaveBeenCalled();
  vi.clearAllTimers();
  vi.useRealTimers();
});

describe("projection changes do not invalidate a live phone", () => {
  it("only recognizes the exact JSON error for a news conflict", async () => {
    expect((await changed()).detail).toBe("projection_changed");
    const invalid = [
      Response.json({ ...conflict, items: ["unexpected"] }, { status: 409 }),
      Response.json(
        { error: { code: "other", message: "x" } },
        { status: 409 },
      ),
      new Response(JSON.stringify(conflict), { status: 409 }),
      new Response("{", {
        status: 409,
        headers: { "content-type": "application/json" },
      }),
    ];
    for (const response of invalid) {
      const error = await responseFault(response, true);
      expect(error.kind).toBe("mismatch");
      expect(error.detail).toBeUndefined();
    }
    const other = Response.json(conflict, { status: 409 });
    expect((await responseFault(other, false)).detail).toBeUndefined();
  });

  it("clears all displayed text before renegotiating, then shows only the fresh page", async () => {
    const { reader, api, storage, closed, forbidden } = setup();
    await reader.start(null, closed);
    render(<Phone reader={reader} />);
    expect(document.body).toHaveTextContent("虚构旧原文");
    const pending = Promise.withResolvers<typeof status>();
    api.negotiate
      .mockResolvedValueOnce(status)
      .mockReturnValueOnce(pending.promise);
    api.news
      .mockRejectedValueOnce(await changed())
      .mockResolvedValueOnce(page(0, "核对后的新原文"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(18000);
    });
    expect(api.negotiate).toHaveBeenCalledTimes(3);
    expect(api.news).toHaveBeenCalledTimes(2);
    expect(reader.snapshot().feed).toBeUndefined();
    expect(document.body).not.toHaveTextContent("虚构旧原文");
    expect(document.body).not.toHaveTextContent(conflict.error.message);
    expect(document.body).toHaveTextContent("正在重新核对");
    await act(async () => {
      pending.resolve(status);
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(document.body).toHaveTextContent("核对后的新原文");
    expect(document.body).toHaveTextContent("已重新核对");
    expect(document.body).not.toHaveTextContent("虚构旧原文");
    expect(api.news).toHaveBeenCalledTimes(3);
    expect(closed).not.toHaveBeenCalled();
    expect(storage.mock.calls.every((args) => !args.length)).toBe(true);
    expect(forbidden).not.toHaveBeenCalled();
  });

  it("stops after one automatic renewal and allows a deliberate fresh read", async () => {
    const { reader, api, closed, storage } = setup();
    const error = await changed();
    api.news.mockRejectedValueOnce(error).mockRejectedValueOnce(error);
    await reader.start(null, closed);
    await vi.advanceTimersByTimeAsync(180000);
    expect(api.negotiate).toHaveBeenCalledTimes(2);
    expect(api.news).toHaveBeenCalledTimes(2);
    expect(reader.snapshot()).toMatchObject({
      screen: "changed",
      stopped: true,
    });
    expect(reader.snapshot().feed).toBeUndefined();
    expect(storage.mock.calls.every((args) => !args.length)).toBe(true);
    expect(closed).not.toHaveBeenCalled();
    render(<Phone reader={reader} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "重新核对" }));
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(reader.snapshot().screen).toBe("reading");
    expect(api.negotiate).toHaveBeenCalledTimes(3);
  });

  it.each([401, 403])(
    "still clears the session on %i during renewal",
    async (code) => {
      const { reader, api, closed, storage } = setup();
      const denied = await responseFault(
        Response.json(conflict, { status: code }),
        true,
      );
      api.news
        .mockRejectedValueOnce(await changed())
        .mockRejectedValueOnce(denied);
      await reader.start(null, closed);
      expect(reader.snapshot().screen).toBe("expired");
      expect(reader.snapshot().feed).toBeUndefined();
      expect(storage).toHaveBeenCalledWith(device.id);
      expect(closed).toHaveBeenCalledExactlyOnceWith(device.id);
      expect(vi.getTimerCount()).toBe(0);
    },
  );

  it("does not fall back to an older projection on a narrowed status", async () => {
    const { reader, api, forbidden } = setup();
    api.news.mockRejectedValueOnce(await changed());
    api.negotiate.mockResolvedValueOnce(status).mockResolvedValueOnce({
      paired: true,
      capabilities: ["phone.feed.v1"],
    });
    await reader.start(null);
    expect(reader.snapshot()).toMatchObject({
      screen: "changed",
      stopped: true,
    });
    expect(reader.snapshot().feed).toBeUndefined();
    expect(api.news).toHaveBeenCalledTimes(1);
    expect(forbidden).not.toHaveBeenCalled();
  });

  it("discards late news if the phone is hidden while renewing", async () => {
    const { reader, api, pages } = setup();
    await reader.start(null);
    const delayed = Promise.withResolvers<(typeof pages)[number]>();
    api.news
      .mockRejectedValueOnce(await changed())
      .mockReturnValueOnce(delayed.promise);
    await vi.advanceTimersByTimeAsync(18000);
    expect(reader.snapshot()).toMatchObject({ screen: "changed", busy: true });
    reader.hide();
    delayed.resolve(pages[0]);
    await vi.advanceTimersByTimeAsync(60000);
    expect(reader.snapshot().feed).toBeUndefined();
    expect(vi.getTimerCount()).toBe(0);
  });
});

async function loadOlder() {
  const pages = ["", "原文甲", "", "原文乙", "当前原文", ""].map((text, n) =>
    page(n, text, n === 5 ? 0 : n + 1),
  );
  const lab = setup(pages);
  await lab.reader.start(null);
  for (let n = 1; n < pages.length; n++) {
    lab.api.news.mockClear();
    await lab.reader.more();
    expect(lab.offsets().length).toBeLessThanOrEqual(3);
    expect(lab.offsets().at(-1)).toBe(n);
  }
  lab.api.news.mockClear();
  return lab;
}

describe("bounded old-window rechecks", () => {
  it("rechecks the open article before the rotating windows, removing a withdrawn original", async () => {
    const { reader, pages, offsets } = await loadOlder();
    render(<Phone reader={reader} />);
    fireEvent.click(document.querySelectorAll(".stream-title")[4]);
    expect(document.querySelector(".room-full-text")).toHaveTextContent(
      "当前原文",
    );
    pages[4] = page(4, "", 5);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(18000);
    });
    expect(offsets()).toEqual([0, 4]);
    expect(reader.snapshot().feed).toEqual([pages[0]]);
    expect(document.body).not.toHaveTextContent("当前原文");
  });

  it("checks at most two old windows per tick without starving ordinary windows", async () => {
    const { reader, api, offsets } = await loadOlder();
    reader.viewing(4);
    const seen = new Set<number>();
    const start = Date.now();
    const before = api.negotiate.mock.calls.length;
    for (let i = 0; i < 4; i++) {
      // An 18-second cycle used to check one old slot plus the open story.
      // The tighter deadline must cover all four slots within that cycle.
      await vi.advanceTimersByTimeAsync(4500);
      expect(api.negotiate).toHaveBeenCalledTimes(before + i + 1);
      const reads = offsets();
      expect(reads).toHaveLength(3);
      expect(reads.slice(0, 2)).toEqual([0, 4]);
      seen.add(reads[2]);
      api.news.mockClear();
    }
    expect(seen).toEqual(new Set([1, 2, 3, 5]));
    expect(Date.now() - start).toBe(18000);
  });
});

describe("automatic verification with a mounted phone reader", () => {
  it.each([401, 403])(
    "removes an open article on %i headers even when the body and cancellation stall",
    async (code) => {
      const { reader, api, storage, closed } = setup();
      await reader.start(null, closed);
      render(<Phone reader={reader} />);
      fireEvent.click(screen.getByRole("button", { name: "虚构资讯 0" }));
      expect(document.querySelector(".room-full-text")).toHaveTextContent(
        "虚构旧原文",
      );
      const stalled = Promise.withResolvers<void>();
      const cancel = vi.fn(() => stalled.promise);
      const result = new Response(new ReadableStream({ cancel }), {
        status: code,
      });
      const text = vi.spyOn(result, "text");
      const deny = async () => {
        throw await responseFault(result, code === 403);
      };
      if (code === 401) api.negotiate.mockImplementationOnce(deny);
      else api.news.mockImplementationOnce(deny);
      try {
        await act(async () => {
          await vi.advanceTimersByTimeAsync(18_000);
        });
        expect(reader.snapshot().screen).toBe("expired");
        expect(reader.snapshot().feed).toBeUndefined();
        expect(document.body).not.toHaveTextContent("虚构旧原文");
        expect(document.body).toHaveTextContent("配对已失效或被撤销");
        expect(
          document.querySelector(".room-full-text, .phone-nav"),
        ).toBeNull();
        expect(text).not.toHaveBeenCalled();
        expect(cancel).toHaveBeenCalledOnce();
        expect(closed).toHaveBeenCalledExactlyOnceWith(device.id);
        expect(storage).toHaveBeenCalledWith(device.id);
        // Let jsdom finish focus repair after unmount. Keep the cancellation
        // pending across several verification deadlines and prove no reread.
        await act(async () => {
          await vi.advanceTimersByTimeAsync(60_000);
        });
        expect(api.negotiate).toHaveBeenCalledTimes(2);
        expect(api.news).toHaveBeenCalledTimes(code === 401 ? 1 : 2);
        expect(vi.getTimerCount()).toBe(0);
      } finally {
        stalled.resolve();
      }
    },
  );

  for (const reason of ["repeat conflict", "narrower grant"] as const) {
    it.each(["visibility", "pageshow", "online", "navigation"])(
      "keeps " + reason + " paused through %s until a deliberate recheck",
      async (event) => {
        const { reader, api, storage, closed, forbidden } = setup();
        await reader.start(null, closed);
        render(<Phone reader={reader} />);
        expect(document.body).toHaveTextContent("虚构旧原文");
        const error = await changed();
        api.news.mockRejectedValueOnce(error);
        if (reason === "repeat conflict") api.news.mockRejectedValueOnce(error);
        else
          api.negotiate.mockResolvedValueOnce(status).mockResolvedValueOnce({
            paired: true,
            capabilities: ["phone.feed.v1"],
          });
        await act(async () => {
          await vi.advanceTimersByTimeAsync(18_000);
        });
        const held = { screen: "changed", stopped: true, busy: false };
        expect(reader.snapshot()).toMatchObject(held);
        expect(document.body).not.toHaveTextContent("虚构旧原文");
        expect(api.negotiate).toHaveBeenCalledTimes(3);
        expect(api.news).toHaveBeenCalledTimes(
          reason === "repeat conflict" ? 3 : 2,
        );
        const checks = storage.mock.calls.length;
        await act(async () => {
          if (event === "navigation") {
            await reader.navigate(pageFor("#projects"));
            await reader.navigate(pageFor("#feed"));
          } else {
            if (event === "visibility") reader.hide();
            if (event === "pageshow") reader.suspend();
            if (event === "online") reader.offline();
            await reader.resume();
          }
          await vi.advanceTimersByTimeAsync(60_000);
        });
        expect(reader.snapshot()).toMatchObject(held);
        expect(reader.snapshot().feed).toBeUndefined();
        expect(document.body).not.toHaveTextContent("虚构旧原文");
        expect(api.negotiate).toHaveBeenCalledTimes(3);
        expect(storage).toHaveBeenCalledTimes(checks);
        expect(vi.getTimerCount()).toBe(0);
        api.news.mockResolvedValueOnce(page(0, "手动核对后的虚构内容"));
        await act(async () => {
          fireEvent.click(screen.getByRole("button", { name: "重新核对" }));
          await vi.advanceTimersByTimeAsync(1);
        });
        expect(reader.snapshot().screen).toBe("reading");
        expect(document.body).toHaveTextContent("手动核对后的虚构内容");
        expect(document.body).not.toHaveTextContent("虚构旧原文");
        expect(api.negotiate).toHaveBeenCalledTimes(4);
        expect(closed).not.toHaveBeenCalled();
        expect(storage.mock.calls.every((args) => !args.length)).toBe(true);
        expect(forbidden).not.toHaveBeenCalled();
      },
    );
  }

  it("preserves revocation while waiting for a manual recheck", async () => {
    const { reader, api, storage, closed } = setup();
    await reader.start(null, closed);
    const error = await changed();
    api.news.mockRejectedValueOnce(error).mockRejectedValueOnce(error);
    await vi.advanceTimersByTimeAsync(18_000);
    expect(reader.snapshot()).toMatchObject({
      screen: "changed",
      stopped: true,
    });
    reader.invalidate(device.id);
    reader.suspend();
    await reader.resume();
    await reader.refresh();
    expect(reader.snapshot().screen).toBe("expired");
    expect(api.negotiate).toHaveBeenCalledTimes(3);
    expect(storage).toHaveBeenCalledWith(device.id);
    expect(closed).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("still reconnects after an ordinary offline stop with a fresh status and read", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    reader.offline();
    expect(reader.snapshot()).toMatchObject({
      fault: "offline",
      stopped: true,
    });
    expect(reader.snapshot().feed).toBeUndefined();
    const fresh = page(0, "普通离线恢复后的虚构内容");
    api.news.mockResolvedValueOnce(fresh);
    await reader.resume();
    expect(reader.snapshot().feed).toEqual([fresh]);
    expect(api.negotiate).toHaveBeenCalledTimes(2);
    expect(api.news).toHaveBeenCalledTimes(2);
  });
});
