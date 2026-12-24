import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useDesk } from "@/components/use-desk";
import { client, ReadError } from "@/lib/client";
import { loadDesk } from "@/lib/today";
import type * as Today from "@/lib/today";
import { desk, job } from "./samples";

vi.mock("@/lib/today", async (importOriginal) => ({
  ...(await importOriginal<typeof Today>()),
  loadDesk: vi.fn(),
}));

const running = { ...job, state: "running" as const, summary: null };
const active = { ...desk, job: { data: running } };
const load = vi.mocked(loadDesk);
async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}
beforeEach(() => {
  vi.useFakeTimers();
  load.mockReset();
  load.mockResolvedValue(active);
  history.replaceState({}, "", "/today");
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("existing job recovery", () => {
  it("polls an existing record just once after two seconds and stops at completion", async () => {
    const get = vi.spyOn(client, "job").mockResolvedValue(job);
    const { result } = renderHook(() => useDesk());
    await tick();
    await tick(1999);
    expect(get).not.toHaveBeenCalled();
    await tick(1);
    expect(get).toHaveBeenCalledWith(job.id, expect.any(AbortSignal));
    expect(result.current.desk?.job.data?.state).toBe("done");
    await tick(30000);
    expect(get).toHaveBeenCalledTimes(1);
  });
  it("backs off to four and eight seconds, then waits for a manual retry", async () => {
    const get = vi
      .spyOn(client, "job")
      .mockRejectedValue(new ReadError("offline"));
    const { result } = renderHook(() => useDesk());
    await tick();
    await tick(2000);
    await tick(3999);
    expect(get).toHaveBeenCalledTimes(1);
    await tick(1);
    await tick(7999);
    expect(get).toHaveBeenCalledTimes(2);
    await tick(1);
    expect(result.current.desk?.job.error?.code).toBe("offline");
    await tick(120000);
    expect(get).toHaveBeenCalledTimes(3);
    load.mockResolvedValueOnce(desk);
    await act(async () => {
      await result.current.reload();
    });
    expect(result.current.desk?.job.data?.state).toBe("done");
  });
  it("never accepts a different task's response", async () => {
    vi.spyOn(client, "job").mockResolvedValue({ ...job, id: "5".repeat(32) });
    const { result } = renderHook(() => useDesk());
    await tick();
    await tick(14000);
    expect(result.current.desk?.job.error?.code).toBe("stale");
    expect(result.current.desk?.job.data).toBeUndefined();
  });
  it("pauses while hidden, then re-reads the desk on return", async () => {
    let hidden = false;
    vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
    const get = vi.spyOn(client, "job");
    renderHook(() => useDesk());
    await tick();
    hidden = true;
    await tick(60000);
    expect(get).not.toHaveBeenCalled();
    load.mockResolvedValueOnce(desk);
    hidden = false;
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(load).toHaveBeenCalledTimes(2);
    await tick(60000);
    expect(get).not.toHaveBeenCalled();
  });
  it("clears the entire screen on a denied poll without redirecting in circles", async () => {
    vi.spyOn(client, "job").mockRejectedValue(
      new ReadError("permission_denied", 403),
    );
    const { result } = renderHook(() => useDesk());
    await tick();
    await tick(2000);
    expect(result.current.desk).toBeNull();
    expect(result.current.failure?.code).toBe("permission_denied");
    expect(result.current.busy).toBe(false);
    expect(location.pathname).toBe("/today");
  });
  it("retains the most recent result during a brief connection loss", async () => {
    load
      .mockResolvedValueOnce(desk)
      .mockRejectedValueOnce(new ReadError("offline"));
    const { result } = renderHook(() => useDesk());
    await tick();
    await act(async () => {
      await result.current.reload();
    });
    expect(result.current.desk).toEqual(desk);
    expect(result.current.failure?.code).toBe("offline");
    expect(result.current.busy).toBe(false);
  });
  it("coalesces repeated refreshes and aborts the read on unmount", async () => {
    let runningSignal: AbortSignal | undefined;
    load.mockImplementationOnce((signal) => {
      runningSignal = signal;
      return new Promise(() => {});
    });
    const { result, unmount } = renderHook(() => useDesk());
    await tick();
    await act(async () => {
      void result.current.reload();
      void result.current.reload();
    });
    expect(load).toHaveBeenCalledTimes(1);
    expect(runningSignal?.aborted).toBe(false);
    unmount();
    expect(runningSignal?.aborted).toBe(true);
  });
});

describe("reading positions and quick panel changes", () => {
  async function openedReader() {
    const back = vi.spyOn(history, "back").mockImplementation(() => {});
    const { result } = renderHook(() => useDesk());
    await tick();
    act(() => result.current.open("brief"));
    await tick();
    expect(location.hash).toBe("#view=brief");
    return { result, back };
  }
  function arriveAt(hash: string) {
    act(() => {
      history.replaceState({}, "", "/today" + hash);
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
  }
  it.each(["metaKey", "ctrlKey"])(
    "keeps search open after a delayed back with %s",
    async (key) => {
      const { result, back } = await openedReader();
      act(() => result.current.close());
      act(() => {
        window.dispatchEvent(
          new KeyboardEvent("keydown", { key: "k", [key]: true }),
        );
      });
      expect(result.current.view).toBe("find");
      arriveAt("");
      expect(result.current.view).toBe("find");
      expect(location.hash).toBe("");
      act(() => result.current.close());
      expect(result.current.view).toBeNull();
      expect(back).toHaveBeenCalledTimes(1);
    },
  );
  it("restores the newest reading link after closing the previous one", async () => {
    const { result } = await openedReader();
    act(() => result.current.close());
    act(() => result.current.open("find"));
    act(() => result.current.open("job"));
    arriveAt("");
    expect(result.current.view).toBe("job");
    expect(location.hash).toBe("#view=job");
    arriveAt("");
    expect(result.current.view).toBeNull();
    arriveAt("#view=job");
    expect(result.current.view).toBe("job");
  });
  it("neither goes back twice nor revives a dismissed panel during refresh", async () => {
    const { result, back } = await openedReader();
    act(() => result.current.close());
    act(() => result.current.open("find"));
    act(() => result.current.close());
    expect(back).toHaveBeenCalledTimes(1);
    await act(async () => {
      await result.current.reload();
    });
    expect(result.current.view).toBeNull();
    arriveAt("");
    expect(result.current.view).toBeNull();
  });
  it("preserves explicit browser navigation while a temporary panel is visible", async () => {
    const { result } = await openedReader();
    act(() => result.current.open("find"));
    arriveAt("");
    expect(result.current.view).toBeNull();
    arriveAt("#view=brief");
    expect(result.current.view).toBe("brief");
  });
  it("closes a direct link without leaving today or hiding a new panel", async () => {
    history.replaceState({}, "", "/today#view=job");
    const back = vi.spyOn(history, "back").mockImplementation(() => {});
    const { result } = renderHook(() => useDesk());
    await tick();
    act(() => result.current.close());
    act(() => result.current.open("find"));
    await tick();
    expect(location.hash).toBe("#today");
    expect(result.current.view).toBe("find");
    expect(back).not.toHaveBeenCalled();
  });
});
