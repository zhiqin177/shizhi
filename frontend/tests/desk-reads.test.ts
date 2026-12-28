import { describe, expect, it, vi } from "vitest";
import { client, ReadError } from "@/lib/client";
import { DeskReads } from "@/lib/desk-reads";

describe("the desktop's initial reads", () => {
  it("leaves cold loads untouched and starts a new read after returning", async () => {
    const store = new DeskReads("/today");
    const load = vi.fn().mockResolvedValueOnce(1).mockResolvedValueOnce(2);
    expect(store.forPage("/today", 0)).toBeNull();
    const visit = store.forPage("/projects", 0)!;
    const first = visit.read("projects", load);
    expect(store.forPage("/projects", 0)!.read("projects", load)).toBe(first);
    expect(await first).toEqual({ data: 1 });
    store.commit("/projects", 0);
    expect(visit.active).toBe(false);
    expect(store.forPage("/projects", 0)).toBeNull();
    store.commit("/library", 0);
    expect(await store.forPage("/projects", 0)!.read("projects", load)).toEqual(
      { data: 2 },
    );
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("shares the early session check only with its destination", async () => {
    const api = vi
      .spyOn(client, "workspace")
      .mockResolvedValue({ demonstration: true });
    const store = new DeskReads("/today");
    const visit = store.forPage("/library", 0)!;
    visit.prepare();
    const result = await visit.read("workspace", client.workspace);
    expect(result.data?.demonstration).toBe(true);
    expect(api).toHaveBeenCalledTimes(1);
    expect(store.forPage("/methods", 0)).not.toBe(visit);
    store.discard();
    expect(api.mock.calls[0][0]?.aborted).toBe(true);
  });

  it("does not start a superseded request or use a cancelled result", async () => {
    const store = new DeskReads("/library");
    const load = vi.fn(async () => "late");
    const old = store.forPage("/methods", 0)!;
    const pending = old.read("page:", load);
    store.discard();
    expect((await pending).data).toBeUndefined();
    expect(load).not.toHaveBeenCalled();
    const next = store.forPage("/methods", 0)!;
    expect(await next.read("page:", async () => "latest")).toEqual({
      data: "latest",
    });
  });

  it.each([401, 403])(
    "stops later reads when permission is lost (%s)",
    async (status) => {
      const visit = new DeskReads("/today").forPage("/bookmarks", 0)!;
      const next = vi.fn(async () => "unexpected");
      const fault = new ReadError("permission_denied", status);
      await visit.read("workspace", async () => true);
      await visit.read("page:projects", async () => {
        throw fault;
      });
      expect((await visit.read("page:saved", next)).error).toBe(fault);
      expect((await visit.read("workspace", next)).error).toBe(fault);
      expect(next).not.toHaveBeenCalled();
    },
  );

  it("keeps an ordinary error local to the affected read", async () => {
    const visit = new DeskReads("/today").forPage("/bookmarks", 0)!;
    await visit.read("page:projects", async () => {
      throw new ReadError("offline", 503);
    });
    expect(await visit.read("page:saved", async () => "ok")).toEqual({
      data: "ok",
    });
  });

  it("rechecks a reselected section and distinguishes a query-only switch", () => {
    const store = new DeskReads("/briefs?live=1");
    expect(store.forPage("/briefs", 0)).not.toBeNull();
    store.commit("/briefs", 0);
    expect(store.forPage("/briefs", 0)).toBeNull();
    expect(store.forPage("/briefs", 1)).not.toBeNull();
  });

  it("waits only for a detail's primary document", () => {
    const id = "d".repeat(32);
    const visit = new DeskReads("/today").forPage("/library/" + id, 0)!;
    expect(visit.includes("workspace")).toBe(true);
    expect(visit.includes("page:" + id)).toBe(true);
    expect(visit.includes("page:" + "1".repeat(32))).toBe(false);
    expect(visit.includes("page:")).toBe(false);
  });
});
