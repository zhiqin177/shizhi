import { afterEach, describe, expect, it, vi } from "vitest";
import { client, explain, recentErrors } from "@/lib/client";
import { loadDesk, readIssue } from "@/lib/today";
import { dataFor, desk, issue, live, noon } from "./samples";

afterEach(() => vi.useRealTimers());
function answer(value: unknown, status = 200) {
  const fetcher = vi.fn().mockImplementation(async () => Response.json(value, { status }));
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

describe("desktop reads", () => {
  it("checks the session first, gets a bounded list and selects the saved issue", async () => {
    const fetcher = vi.fn(async (path: string) => Response.json(dataFor(path)));
    vi.stubGlobal("fetch", fetcher);
    const result = await loadDesk(new AbortController().signal);
    expect(result).toEqual(desk);
    const paths = fetcher.mock.calls.map(([v]) => v);
    expect(paths[0]).toBe("/api/v1/session/status");
    expect(paths.at(-1)).toBe("/api/v1/briefs?cutoff=" + noon + "&offset=0&news_offset=0");
    expect(paths).toContain("/api/v1/jobs?limit=1");
    expect(paths).toContain("/api/v1/library?limit=12&readable_only=true");
    expect(paths).not.toContain("/api/v1/library?limit=12");
  });
  it("does not touch business records before login", async () => {
    const fn = answer({ authenticated: false });
    await expect(loadDesk(new AbortController().signal)).rejects.toMatchObject({
      code: "login_required",
    });
    expect(fn).toHaveBeenCalledOnce();
  });
  it("keeps other sections, even when a response changes shape", async () => {
    vi.stubGlobal("fetch", async (path: string) =>
      Response.json(path.endsWith("projects") ? { projects: [null] } : dataFor(path)),
    );
    const result = await loadDesk(new AbortController().signal);
    expect(result.projects.error?.code).toBe("stale");
    expect(result.library).toEqual(desk.library);
    expect(result.issue).toEqual(desk.issue);
  });
  it("does not fabricate an issue, a job, or sample data for a new user", async () => {
    const fetcher = vi.fn(async (path: string) =>
      Response.json(
        path.endsWith("/briefs")
          ? { ...live, latest: null }
          : path.includes("jobs")
            ? { jobs: [] }
            : dataFor(path),
      ),
    );
    vi.stubGlobal("fetch", fetcher);
    const result = await loadDesk(new AbortController().signal);
    expect(result.issue.data).toBeNull();
    expect(result.job.data).toBeNull();
    expect(fetcher.mock.calls.some(([path]) => path.includes("cutoff"))).toBe(false);
  });
  it.each([401, 403])(
    "rejects the whole read if an individual section is denied (%s)",
    async (status) => {
      vi.stubGlobal("fetch", async (path: string) =>
        path.includes("library")
          ? Response.json({ error: {} }, { status })
          : Response.json(dataFor(path)),
      );
      await expect(loadDesk(new AbortController().signal)).rejects.toMatchObject({ status });
    },
  );
  it.each([
    { issue: null },
    { issue: { ...issue.issue, cutoff: noon - 1 } },
    { offset: 1 },
    { news_offset: 10 },
  ])("rejects stale issue %j", async (mutation) => {
    answer({ ...issue, ...mutation });
    await expect(readIssue(noon, new AbortController().signal)).rejects.toMatchObject({
      code: "stale",
    });
  });
});

describe("requests, cancellation and diagnostics", () => {
  it("never puts the invitation in a URL and never retries a write", async () => {
    const fn = answer({ error: { code: "bad_invite", message: "unexpected personal text" } }, 401);
    await expect(client.login("fake input")).rejects.toMatchObject({ code: "bad_invite" });
    expect(fn).toHaveBeenCalledOnce();
    const [url, opts] = fn.mock.calls[0];
    expect(url).toBe("/api/v1/session");
    expect(opts).toMatchObject({
      credentials: "same-origin",
      cache: "no-store",
      method: "POST",
      redirect: "error",
      referrerPolicy: "no-referrer",
      headers: { "X-Shizhi-Action": "1", "Content-Type": "application/json" },
    });
    expect(JSON.parse(opts.body)).toEqual({ invite_code: "fake input" });
    const diagnostics = JSON.stringify(recentErrors());
    expect(diagnostics).not.toMatch(/fake input|personal text|\/api/);
  });
  it("uses a marked JSON request for logout", async () => {
    const fn = answer({ authenticated: false });
    expect(await client.logout()).toEqual({ authenticated: false });
    expect(fn.mock.calls[0][1]).toMatchObject({
      method: "DELETE",
      body: "{}",
      headers: { "X-Shizhi-Action": "1" },
    });
  });
  it.each([
    [401, "login_required"],
    [403, "permission_denied"],
    [404, "not_found"],
    [409, "stale"],
    [413, "invalid_input"],
    [415, "invalid_input"],
    [422, "invalid_input"],
    [429, "rate_limited"],
    [500, "unexpected"],
    [503, "offline"],
  ] as const)("maps unknown %s responses without exposing the server text", async (status, code) => {
    answer({ error: { code: "stack-trace", message: "hidden content" } }, status);
    await expect(client.projects()).rejects.toMatchObject({ code, status });
    expect(JSON.stringify(recentErrors())).not.toMatch(/hidden content|stack-trace/);
    expect(recentErrors().length).toBeLessThanOrEqual(10);
  });
  it("rejects invalid JSON and unknown errors without displaying their contents", async () => {
    vi.stubGlobal("fetch", async () => new Response("<html>personal text</html>"));
    await expect(client.projects()).rejects.toMatchObject({ code: "stale" });
    expect(explain(new Error("secret contents")).message).not.toContain("secret contents");
  });
  it("propagates cancellation and skips a pre-cancelled read", async () => {
    const fn = answer({});
    const ctrl = new AbortController();
    ctrl.abort();
    await expect(client.live(ctrl.signal)).rejects.toMatchObject({ name: "AbortError" });
    expect(fn).not.toHaveBeenCalled();
  });
  it("times out after ten seconds without another attempt", async () => {
    vi.useFakeTimers();
    const fn = vi.fn(
      (_url: string, { signal }: { signal: AbortSignal }) =>
        new Promise((_resolve, reject) => {
          signal.addEventListener("abort", () => reject(new Error("connection lost")));
        }),
    );
    vi.stubGlobal("fetch", fn);
    const response = expect(client.projects()).rejects.toMatchObject({ code: "timeout" });
    await vi.advanceTimersByTimeAsync(10000);
    await response;
    expect(fn).toHaveBeenCalledOnce();
  });
});
