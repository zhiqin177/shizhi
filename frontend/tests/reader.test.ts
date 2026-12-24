import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { DeviceKeys } from "@/phone/device";
import { StorageFailure } from "@/phone/device";
import { pageFor, phoneLink } from "@/phone/route";
import { Reader } from "@/phone/session";
import { ReaderFault, readerHeaders, type Offer } from "@/phone/transport";
import { forIssue } from "@/lib/editions";
import { live, key, other, noon, issue } from "./journal-samples";

const keys: DeviceKeys = {
  id: key,
  outbound: {} as CryptoKey,
  inbound: {} as CryptoKey,
};
const offer: Offer = { id: key, publicKey: "fictional" };
const challenge = { digits: "000000", expires_at: noon };
const home = pageFor("#home");
function setup() {
  const api = {
    exchange: vi.fn(async () => ({ session: keys, challenge })),
    read: vi.fn(async () => live),
    status: vi.fn(async () => true),
    logout: vi.fn(async () => {}),
  };
  const storage = vi
    .fn<
      (_: DeviceKeys | string | undefined) => Promise<DeviceKeys | undefined>
    >()
    .mockResolvedValue(keys);
  const reader = new Reader(home, api, storage);
  return { api, storage, reader };
}
beforeEach(() => vi.useFakeTimers());
afterEach(() => {
  vi.clearAllTimers();
  vi.useRealTimers();
});

describe("relay requests for the isolated reader", () => {
  const base = { "X-Shizhi-Action": "1", "Content-Type": "application/json" };
  it.each([
    "a.pinggy.link",
    "free.pinggy.link",
    "free.pinggy.net",
    "run.pinggy-free.link",
    "a.pinggy-free.link",
    "pinggy.link",
    "pinggy-free.link",
  ])("identifies JSON requests to the HTTPS viewer at %s", (suffix) => {
    const hostname = "fictional-123." + suffix;
    expect(readerHeaders({ protocol: "https:", hostname })).toEqual({
      ...base,
      "X-Pinggy-No-Screen": "1",
    });
    expect(readerHeaders({ protocol: "http:", hostname })).toEqual(base);
  });

  it.each([
    "localhost",
    "127.0.0.1",
    "my-reader.example",
    "fictional.lhr.life",
    "fictional.pinggy-free.link.unrelated.example",
    "fictional-pinggy.link",
    "fictional.other.pinggy.link",
    "pinggy.link",
    "fictional.pinggy.net",
    "bad_label.pinggy.link",
  ])("does not send a relay-specific header to %s", (hostname) => {
    expect(readerHeaders({ protocol: "https:", hostname })).toEqual(base);
  });
});

describe("phone reading permission", () => {
  it("shows instructions on a new phone and never requests a reading", async () => {
    const { reader, api, storage } = setup();
    storage.mockResolvedValue(undefined);
    await reader.start(null);
    expect(reader.snapshot().screen).toBe("idle");
    expect(api.status).not.toHaveBeenCalled();
    expect(api.read).not.toHaveBeenCalled();
  });
  it("stores only the device, shows a transient challenge, then obtains permission", async () => {
    const { reader, api, storage } = setup();
    api.status.mockResolvedValueOnce(false);
    await reader.start(offer);
    expect(reader.snapshot()).toMatchObject({
      screen: "waiting",
      prompt: challenge,
    });
    expect(storage.mock.calls).toEqual([[keys]]);
    await vi.advanceTimersByTimeAsync(2000);
    expect(api.read).not.toHaveBeenCalled();
    expect(reader.snapshot().data).toBeUndefined();
    await vi.advanceTimersByTimeAsync(2000);
    expect(reader.snapshot().prompt).toBeUndefined();
    expect(reader.snapshot().data).toEqual(live);
    expect(api.read).toHaveBeenCalledOnce();
    expect(storage).toHaveBeenCalledOnce();
  });
  it("resuming a pending pairing never reclaims the original QR", async () => {
    const { reader, api } = setup();
    api.status.mockResolvedValue(false);
    await reader.start(null);
    expect(reader.snapshot().screen).toBe("waiting");
    expect(reader.snapshot().prompt).toBeUndefined();
    await reader.navigate(pageFor("#history"));
    await reader.refresh();
    expect(api.exchange).not.toHaveBeenCalled();
    expect(api.read).not.toHaveBeenCalled();
  });
  it("checks permission in the foreground and stops all polling in the background", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    await vi.advanceTimersByTimeAsync(18000);
    expect(api.status).toHaveBeenCalledTimes(2);
    expect(api.read).toHaveBeenCalledOnce();
    reader.hide();
    await vi.advanceTimersByTimeAsync(90000);
    expect(api.status).toHaveBeenCalledTimes(2);
    api.status.mockRejectedValueOnce(new ReaderFault("denied"));
    await reader.resume();
    expect(reader.snapshot().screen).toBe("expired");
    expect(reader.snapshot().data).toBeUndefined();
    expect(api.read).toHaveBeenCalledOnce();
  });
  it("clears a pending request on expiry", async () => {
    const { reader, api, storage } = setup();
    await reader.start(offer);
    api.status.mockRejectedValue(new ReaderFault("denied"));
    await vi.advanceTimersByTimeAsync(2000);
    expect(reader.snapshot().screen).toBe("expired");
    expect(reader.snapshot().prompt).toBeUndefined();
    expect(storage).toHaveBeenLastCalledWith(key);
    expect(vi.getTimerCount()).toBe(0);
  });
  it("never replays a claim after losing its response", async () => {
    const { reader, api } = setup();
    api.exchange.mockRejectedValue(new ReaderFault("offline"));
    await reader.start(offer);
    await reader.refresh();
    await vi.advanceTimersByTimeAsync(120000);
    expect(api.exchange).toHaveBeenCalledOnce();
    expect(reader.snapshot().screen).toBe("unverified");
    expect(api.status).not.toHaveBeenCalled();
  });
  it("does not retain data if the device store is unavailable", async () => {
    const { reader, api, storage } = setup();
    storage.mockRejectedValue(new StorageFailure());
    await reader.start(offer);
    expect(reader.snapshot().screen).toBe("storage");
    expect(reader.snapshot().prompt).toBeUndefined();
    expect(api.read).not.toHaveBeenCalled();
  });
  it("clears old content and rechecks on a page cache restore", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    reader.suspend();
    expect(reader.snapshot().data).toBeUndefined();
    await reader.resume();
    expect(api.status).toHaveBeenCalledTimes(2);
    expect(reader.snapshot().data).toEqual(live);
  });
  it("late responses cannot restore a revoked session", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    let complete!: (r: typeof issue) => void;
    api.read.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    const task = reader.refresh();
    await Promise.resolve();
    reader.invalidate(other);
    expect(reader.snapshot().data).toEqual(live);
    reader.invalidate(key);
    complete(issue);
    await task;
    expect(reader.snapshot().screen).toBe("expired");
    expect(reader.snapshot().data).toBeUndefined();
    expect(vi.getTimerCount()).toBe(0);
  });
  it("propagates logout only once and forgets the current device", async () => {
    const { reader, api, storage } = setup();
    const closed = vi.fn();
    await reader.start(null, closed);
    const once = reader.logout();
    const twice = reader.logout();
    await Promise.all([once, twice, reader.refresh()]);
    expect(reader.snapshot().screen).toBe("ended");
    expect(api.logout).toHaveBeenCalledOnce();
    expect(closed).toHaveBeenCalledWith(key);
    expect(storage).toHaveBeenLastCalledWith(key);
    expect(vi.getTimerCount()).toBe(0);
  });
  it("on ambiguous logout it clears content and checks permission before any retry", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    api.logout.mockRejectedValue(new ReaderFault("offline"));
    await reader.logout();
    expect(reader.snapshot().data).toBeUndefined();
    expect(reader.snapshot().fault).toBe("logout");
    await vi.advanceTimersByTimeAsync(120000);
    expect(api.logout).toHaveBeenCalledOnce();
    api.status.mockRejectedValueOnce(new ReaderFault("denied"));
    await reader.refresh();
    expect(reader.snapshot().screen).toBe("expired");
    expect(api.read).toHaveBeenCalledOnce();
  });
});
describe("reading navigation", () => {
  it("keeps the prior page labeled correctly if a new period isn't available offline", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    const target = pageFor(phoneLink(forIssue(issue.issue!.cutoff)));
    api.read.mockRejectedValueOnce(new ReaderFault("offline"));
    await reader.navigate(target);
    expect(reader.snapshot()).toMatchObject({
      fault: "offline",
      page: home,
      data: live,
    });
    api.read.mockResolvedValueOnce(issue);
    await reader.resume();
    expect(reader.snapshot()).toMatchObject({ page: target, data: issue });
    expect(api.read).toHaveBeenLastCalledWith(
      keys,
      expect.any(AbortSignal),
      target.query,
    );
  });
  it("in-flight navigation cannot overwrite a newer period", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    let complete!: (r: typeof issue) => void;
    api.read.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    const stale = reader.navigate(pageFor("#live"));
    await Promise.resolve();
    api.read.mockResolvedValueOnce(issue);
    const target = pageFor("#issue/" + issue.issue!.cutoff);
    await reader.navigate(target);
    complete(live);
    await stale;
    expect(reader.snapshot()).toMatchObject({ page: target, data: issue });
  });
  it("limits retries to three failed checks then allows manual reconnect", async () => {
    const { reader, api } = setup();
    await reader.start(null);
    api.status.mockRejectedValue(new ReaderFault("offline"));
    await reader.refresh();
    await vi.advanceTimersByTimeAsync(3999);
    expect(api.status).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(1);
    expect(api.status).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(8000);
    expect(reader.snapshot()).toMatchObject({
      stopped: true,
      fault: "offline",
      data: live,
    });
    await vi.advanceTimersByTimeAsync(120000);
    expect(api.status).toHaveBeenCalledTimes(4);
    api.status.mockResolvedValue(true);
    await reader.refresh();
    expect(reader.snapshot().fault).toBeUndefined();
    expect(api.read).toHaveBeenCalledTimes(2);
  });
  it.each(["rate", "mismatch", "missing"] as const)(
    "stops after %s",
    async (kind) => {
      const { reader, api } = setup();
      api.read.mockRejectedValueOnce(new ReaderFault(kind));
      await reader.start(null);
      expect(reader.snapshot().data).toBeUndefined();
      expect(reader.snapshot().stopped).toBe(true);
      expect(vi.getTimerCount()).toBe(0);
      await reader.navigate(pageFor("#history"));
      expect(reader.snapshot().data).toEqual(live);
    },
  );
});
