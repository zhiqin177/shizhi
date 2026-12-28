import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DeviceKeys } from "@/phone/device";
import { pageFor } from "@/phone/route";
import { Reader } from "@/phone/session";
import { transport } from "@/phone/transport";
import { live } from "./journal-samples";

const phone = { id: "a".repeat(32) } as DeviceKeys;
const other = { id: "b".repeat(32) } as DeviceKeys;
const permissions = {
  paired: true,
  capabilities: ["phone.feed.v1", "phone.projects.v1"],
};
const feed = {
  schema_version: "phone.feed.v1",
  today: "2026-12-27",
  items: [
    {
      section: "news",
      day: null,
      time_info: {
        datetime: null,
        basis: "unknown",
        precision: "unknown",
        label: "时间未注明",
      },
      story: { ...live.news[0], stated_time: false, title: "虚构旧条目" },
    },
  ],
  next_page: null,
};
const projects = {
  schema_version: "phone.projects.v1",
  items: [
    {
      alias: "虚构旧项目",
      stage: "核对",
      latest: "仅在批准期间可见",
      due: "",
      next: "",
      updated: "",
      history: [],
    },
  ],
};

// Exercise the actual command, credential policy, response schema and session
// lifecycle. The browser primitives and HTTP replies are memory doubles. No
// cryptography, persistence, network or pairing is performed by this suite.
function setup(view = "#feed") {
  const commands: { operation: string }[] = [];
  const replies: unknown[] = [];
  const decode = new TextDecoder();
  const encode = new TextEncoder();
  const subtle = {
    encrypt: vi.fn(async (_algorithm, _key, bytes: Uint8Array) => {
      commands.push(JSON.parse(decode.decode(bytes)));
      return new ArrayBuffer(16);
    }),
    decrypt: vi.fn(async () =>
      encode.encode(JSON.stringify(await replies.shift())),
    ),
  };
  vi.stubGlobal("crypto", {
    getRandomValues: (bytes: Uint8Array) => bytes,
    subtle,
  });
  const post = vi.fn<(path: string, init: RequestInit) => Promise<Response>>(
    async () => {
      if (replies[0] instanceof Response) return replies.shift() as Response;
      if (replies[0] === 401) {
        replies.shift();
        return new Response(null, { status: 401 });
      }
      return Response.json({
        id: phone.id,
        iv: "a".repeat(16),
        encrypted: "a".repeat(22),
      });
    },
  );
  vi.stubGlobal("fetch", post);
  let current: DeviceKeys | undefined = phone;
  const storage = vi.fn(async (input?: DeviceKeys | string) => {
    const saved = current;
    if (typeof input === "string" && current?.id === input) current = undefined;
    if (typeof input === "object") throw Error("unexpected pairing");
    return saved;
  });
  const reader = new Reader(pageFor(view), transport, storage, true);
  const closed = vi.fn();
  return {
    start: () => reader.start(null, closed),
    reader,
    replies,
    commands,
    closed,
    post,
    storage,
    replace: () => {
      current = other;
    },
    device: () => current,
  };
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.clearAllTimers();
  vi.useRealTimers();
});

describe("authenticated, in-memory phone command negotiation", () => {
  it.each(["#feed", "#projects"])(
    "falls back to read for old status on %s without probing new operations",
    async (view) => {
      const { start, replies, reader, commands, post } = setup(view);
      replies.push({ paired: true }, live);
      await start();
      expect(commands).toEqual([
        { operation: "status" },
        { operation: "read" },
      ]);
      expect(reader.snapshot()).toMatchObject({
        legacyFallback: true,
        supportsProjects: false,
        supportsFeed: false,
        data: live,
        page: pageFor("#home"),
      });
      expect(post.mock.calls[0][1].headers).toHaveProperty(
        "X-Shizhi-Reader-Features",
        "1",
      );
      expect(post.mock.calls[1][1].headers).not.toHaveProperty(
        "X-Shizhi-Reader-Features",
      );
    },
  );

  it("uses only the explicitly offered feed and drops all rows after a 401 on recheck", async () => {
    const { start, replies, reader, commands, post, closed, device } = setup();
    replies.push(permissions, feed, permissions, 401);
    await start();
    expect(reader.snapshot().feed).toEqual([feed]);
    await vi.advanceTimersByTimeAsync(18000);
    expect(reader.snapshot().screen).toBe("expired");
    expect(reader.snapshot().feed).toBeUndefined();
    expect(closed).toHaveBeenCalledExactlyOnceWith(phone.id);
    expect(device()).toBeUndefined();
    await vi.advanceTimersByTimeAsync(60000);
    expect(commands.map((c) => c.operation)).toEqual([
      "status",
      "feed",
      "status",
      "feed",
    ]);
    for (const [path, init] of post.mock.calls) {
      expect(path).toBe("/api/v1/reading");
      expect(init).toMatchObject({
        credentials: "omit",
        redirect: "error",
        cache: "no-store",
        referrerPolicy: "no-referrer",
        method: "POST",
      });
      expect(Object.keys(JSON.parse(String(init.body))).sort()).toEqual([
        "encrypted",
        "id",
        "iv",
      ]);
    }
  });

  it("removes an approved project if the next authorized response is empty", async () => {
    const { start, replies, reader, commands } = setup("#projects");
    const empty = { ...projects, items: [] };
    replies.push(permissions, projects, permissions, empty);
    await start();
    expect(reader.snapshot().projects).toEqual(projects);
    await vi.advanceTimersByTimeAsync(18000);
    expect(reader.snapshot().projects).toEqual(empty);
    expect(JSON.stringify(reader.snapshot())).not.toContain("虚构旧项目");
    expect(commands.map((c) => c.operation)).toEqual([
      "status",
      "projects",
      "status",
      "projects",
    ]);
  });

  it("clears a revoked view while an old-server fallback is still outstanding", async () => {
    const { start, replies, reader, commands } = setup();
    const hold = Promise.withResolvers<unknown>();
    replies.push(permissions, feed, { paired: true }, hold.promise);
    await start();
    await vi.advanceTimersByTimeAsync(18000);
    expect(commands.at(-1)).toEqual({ operation: "read" });
    expect(reader.snapshot().feed).toBeUndefined();
    hold.resolve(live);
    await vi.advanceTimersByTimeAsync(1);
    expect(reader.snapshot().data).toEqual(live);
  });

  it("discards content as soon as the pairing goes back to unconfirmed", async () => {
    const { start, replies, reader, commands } = setup();
    replies.push(permissions, feed, { paired: false });
    await start();
    await vi.advanceTimersByTimeAsync(18000);
    expect(reader.snapshot().screen).toBe("waiting");
    expect(reader.snapshot().feed).toBeUndefined();
    expect(commands.map((c) => c.operation)).toEqual([
      "status",
      "feed",
      "status",
    ]);
  });

  it.each(["status", "feed"])(
    "discards a late %s response on device replacement, preserving the new device",
    async (op) => {
      const { start, replies, reader, replace, device, commands } = setup();
      const hold = Promise.withResolvers<unknown>();
      replies.push(permissions, feed);
      await start();
      if (op === "status") replies.push(hold.promise, feed);
      else replies.push(permissions, hold.promise);
      await vi.advanceTimersByTimeAsync(18000);
      expect(commands.at(-1)?.operation).toBe(op);
      replace();
      hold.resolve(op === "status" ? permissions : feed);
      await vi.advanceTimersByTimeAsync(1);
      expect(commands.at(-1)?.operation).toBe(op);
      expect(reader.snapshot().screen).toBe("expired");
      expect(reader.snapshot().feed).toBeUndefined();
      expect(device()).toBe(other);
      expect(vi.getTimerCount()).toBe(0);
    },
  );

  it("does not accept an unvalidated capability response", async () => {
    const { start, reader, commands, replies } = setup();
    replies.push({ ...permissions, extra: "unexpected" });
    await start();
    expect(reader.snapshot()).toMatchObject({
      fault: "invalid",
      stopped: true,
    });
    expect(commands).toEqual([{ operation: "status" }]);
  });
});

const optedIn = {
  paired: true,
  capabilities: [...permissions.capabilities, "phone.news.v1"],
};
const current = {
  schema_version: "phone.news.v1",
  today: feed.today,
  items: [
    {
      ...feed.items[0],
      story: { ...feed.items[0].story, url: "" },
      original: {
        state: "available",
        text: "虚构报道的原文，未向其他设备授权。",
        position: 1,
        source: feed.items[0].story.source,
        url: "",
      },
    },
  ],
  next_page: null,
};
describe("independent public news capability", () => {
  it("only requests originals with an explicit grant, including on older windows", async () => {
    const { start, reader, replies, commands, post } = setup();
    const first = {
      ...current,
      next_page: { cutoff: 123, before: null, offset: 0, news_offset: 2 },
    };
    replies.push(optedIn, first, optedIn, first, { ...current, items: [] });
    await start();
    await reader.more();
    expect(reader.snapshot().feed).toEqual([first, { ...current, items: [] }]);
    expect(commands).toEqual([
      { operation: "status" },
      { operation: "news" },
      { operation: "status" },
      { operation: "news" },
      { operation: "news", cutoff: 123, offset: 0, news_offset: 2 },
    ]);
    for (const [i, [, init]] of post.mock.calls.entries()) {
      const status = commands[i].operation === "status";
      expect(init.headers).toEqual({
        "X-Shizhi-Action": "1",
        "Content-Type": "application/json",
        ...(status
          ? { "X-Shizhi-Reader-Features": "1", "X-Shizhi-Reader-News": "1" }
          : {}),
      });
      expect(init).toMatchObject({
        credentials: "omit",
        cache: "no-store",
        redirect: "error",
        referrerPolicy: "no-referrer",
      });
    }
  });
  it("immediately drops full text on a downgrade, even if the feed request hangs", async () => {
    const { start, reader, replies, commands } = setup();
    const hold = Promise.withResolvers<unknown>();
    replies.push(optedIn, current, permissions, hold.promise);
    await start();
    expect(reader.snapshot().feed).toEqual([current]);
    await vi.advanceTimersByTimeAsync(18000);
    expect(commands.map((c) => c.operation)).toEqual([
      "status",
      "news",
      "status",
      "feed",
    ]);
    expect(reader.snapshot().feed).toBeUndefined();
    hold.resolve(feed);
    await vi.advanceTimersByTimeAsync(1);
    expect(reader.snapshot().feed).toEqual([feed]);
    expect(reader.snapshot().supportsNews).toBe(false);
  });
  it("does not promote project-only access when the new protocol is available", async () => {
    const { start, reader, replies, commands } = setup("#projects");
    replies.push(optedIn, projects);
    await start();
    expect(reader.snapshot().projects).toEqual(projects);
    expect(commands.map((c) => c.operation)).toEqual(["status", "projects"]);
  });
  it.each([
    401,
    feed,
    {
      ...current,
      next_page: { cutoff: null, before: null, offset: 0, news_offset: 0 },
    },
  ])(
    "never retries news errors as a less restricted operation %#",
    async (bad) => {
      const { start, reader, replies, commands } = setup();
      replies.push(optedIn, current, optedIn, bad);
      await start();
      await vi.advanceTimersByTimeAsync(18000);
      expect(reader.snapshot().feed).toBeUndefined();
      expect(reader.snapshot().screen).not.toBe("reading");
      expect(commands.map((c) => c.operation)).toEqual([
        "status",
        "news",
        "status",
        "news",
      ]);
    },
  );
});

function withdrawn() {
  return Response.json(
    { error: { code: "projection_changed", message: "虚构单项已撤回" } },
    { status: 409 },
  );
}

describe("conditional refresh for individually withdrawn content", () => {
  it.each([
    ["#feed", "feed", feed, { ...feed, items: [] }],
    ["#projects", "projects", projects, { ...projects, items: [] }],
    ["#live", "read", live, { ...live, news: [], news_total: 0 }],
  ] as const)(
    "clears %s before renegotiating the same projection",
    async (route, operation, first, fresh) => {
      const {
        start,
        reader,
        replies,
        commands,
        post,
        closed,
        storage,
        device,
      } = setup(route);
      const hold = Promise.withResolvers<typeof permissions>();
      replies.push(
        permissions,
        first,
        permissions,
        withdrawn(),
        hold.promise,
        fresh,
      );
      await start();
      expect(reader.snapshot().screen).toBe("reading");
      await vi.advanceTimersByTimeAsync(18000);
      expect(reader.snapshot()).toMatchObject({
        screen: "changed",
        busy: true,
      });
      expect(reader.snapshot().projects).toBeUndefined();
      expect(reader.snapshot().data).toBeUndefined();
      expect(reader.snapshot().feed).toBeUndefined();
      expect(commands.map((x) => x.operation)).toEqual([
        "status",
        operation,
        "status",
        operation,
        "status",
      ]);
      hold.resolve(permissions);
      await vi.advanceTimersByTimeAsync(1);
      expect(reader.snapshot()).toMatchObject({
        screen: "reading",
        rechecked: true,
      });
      expect(commands.map((x) => x.operation)).toEqual([
        "status",
        operation,
        "status",
        operation,
        "status",
        operation,
      ]);
      for (const [i, [, init]] of post.mock.calls.entries()) {
        expect(new Headers(init.headers).get("X-Shizhi-Reader-Refresh")).toBe(
          i % 2 === 0 ? null : "1",
        );
      }
      expect(
        reader.snapshot().projects?.items ??
          reader.snapshot().feed?.[0]?.items ??
          reader.snapshot().data?.news,
      ).toEqual([]);
      expect(closed).not.toHaveBeenCalled();
      expect(device()).toBe(phone);
      expect(storage.mock.calls.every((args) => args.length === 0)).toBe(true);
    },
  );

  it.each(["#feed", "#projects", "#live"])(
    "does not probe another operation on a %s downgrade",
    async (view) => {
      const { start, reader, replies, commands, closed, device } = setup(view);
      replies.push(permissions, withdrawn(), { paired: true });
      await start();
      expect(reader.snapshot()).toMatchObject({
        screen: "changed",
        stopped: true,
      });
      expect(commands).toHaveLength(3);
      expect(commands.at(-1)).toEqual({ operation: "status" });
      expect(closed).not.toHaveBeenCalled();
      expect(device()).toBe(phone);
      expect(vi.getTimerCount()).toBe(0);
    },
  );

  it.each([401, 403])(
    "still terminates a %i during recheck of approved projects",
    async (code) => {
      const { start, reader, replies, closed, device } = setup("#projects");
      replies.push(
        permissions,
        withdrawn(),
        permissions,
        Response.json(
          { error: { code: "projection_changed", message: "不能冒充变更" } },
          { status: code },
        ),
      );
      await start();
      expect(reader.snapshot().screen).toBe("expired");
      expect(closed).toHaveBeenCalledExactlyOnceWith(phone.id);
      expect(device()).toBeUndefined();
      expect(vi.getTimerCount()).toBe(0);
    },
  );
  it("a malformed conflict never causes a retry or exposes the previous item", async () => {
    const { start, reader, replies, commands, closed, device } =
      setup("#projects");
    replies.push(
      permissions,
      projects,
      permissions,
      Response.json(
        { error: { code: "projection_changed", message: "虚构" }, extra: 1 },
        { status: 409 },
      ),
    );
    await start();
    await vi.advanceTimersByTimeAsync(90000);
    expect(reader.snapshot().projects).toBeUndefined();
    expect(reader.snapshot()).toMatchObject({
      fault: "invalid",
      stopped: true,
    });
    expect(closed).not.toHaveBeenCalled();
    expect(commands).toHaveLength(4);
    expect(device()).toBe(phone);
  });
});
