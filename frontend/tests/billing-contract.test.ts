import { afterEach, describe, expect, it, vi } from "vitest";
import { canToggleApi, changeMetered, toggleStoredApi } from "@/lib/billing";
import { cfg } from "./ops-samples";

afterEach(() => {
  vi.unstubAllGlobals();
});

function capture(response: unknown, status = 200) {
  const requested = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(async () =>
    Response.json(response, { status }),
  );
  vi.stubGlobal("fetch", requested);
  return requested;
}

describe("desktop billing and provider settings contract", () => {
  it.each([true, false])("sets only the paid eligibility flag to %s", async (enabled) => {
    const current = { ...cfg, metered_allowed: !enabled };
    const next = { ...cfg, revision: "v8", metered_allowed: enabled };
    const fetch = capture(next);
    await expect(changeMetered(current)).resolves.toEqual(next);
    expect(fetch).toHaveBeenCalledOnce();
    const [path, init] = fetch.mock.calls[0];
    expect(path).toBe("/api/v1/desk/settings/metered");
    expect(init.method).toBe("PUT");
    expect(init.credentials).toBe("same-origin");
    expect(init.headers).toMatchObject({ "X-Shizhi-Action": "1" });
    expect(JSON.parse(String(init.body))).toEqual({
      enabled,
      revision: current.revision,
      confirm: true,
    });
  });

  it.each([true, false])(
    "switches an existing API to %s without a key or paid consent",
    async (enabled) => {
      const current = { ...cfg, enabled: !enabled };
      const next = { ...cfg, revision: "v8", enabled };
      const fetch = capture(next);
      await expect(toggleStoredApi(current)).resolves.toEqual(next);
      expect(fetch).toHaveBeenCalledOnce();
      const [path, init] = fetch.mock.calls[0];
      expect(path).toBe("/api/v1/desk/settings/api");
      expect(init.method).toBe("PUT");
      expect(JSON.parse(String(init.body))).toEqual({
        enabled,
        revision: current.revision,
        base_url: current.base_url,
        model: current.model,
      });
    },
  );

  it.each([{ has_key: false }, { base_url: "" }, { model: "" }])(
    "does not attempt to reactivate an incomplete API",
    async (missing) => {
      const fetch = capture({});
      const current = { ...cfg, enabled: false, ...missing };
      expect(canToggleApi(current)).toBe(false);
      await expect(toggleStoredApi(current)).rejects.toMatchObject({ code: "key_required" });
      expect(fetch).not.toHaveBeenCalled();
    },
  );

  it("keeps the permission decision independent of a configured provider", async () => {
    const current = { ...cfg, base_url: "", model: "", has_key: false, enabled: false };
    const next = { ...current, metered_allowed: true, revision: "v8" };
    const fetch = capture(next);
    await expect(changeMetered(current)).resolves.toEqual(next);
    expect(fetch).toHaveBeenCalledOnce();
  });

  it.each([
    { revision: cfg.revision },
    { metered_allowed: false },
    { model: "other" },
    { enabled: false },
    { base_url: "https://different.invalid/v1" },
  ])("does not acknowledge an inconsistent paid-policy response", async (changes) => {
    const fetch = capture({ ...cfg, revision: "v8", metered_allowed: true, ...changes });
    await expect(changeMetered(cfg)).rejects.toMatchObject({ code: "stale" });
    expect(fetch).toHaveBeenCalledOnce();
  });

  it.each([
    { revision: cfg.revision },
    { enabled: true },
    { metered_allowed: true },
    { has_key: false },
    { model: "other" },
    { base_url: "https://different.invalid/v1" },
  ])("rejects an unexpected API change", async (changes) => {
    const fetch = capture({ ...cfg, revision: "v8", enabled: false, ...changes });
    await expect(toggleStoredApi(cfg)).rejects.toMatchObject({ code: "stale" });
    expect(fetch).toHaveBeenCalledOnce();
  });

  it("propagates a rejected revision without resubmitting or displaying server text", async () => {
    const fetch = capture({ error: { code: "stale_preview", message: "private-data" } }, 409);
    await expect(changeMetered(cfg)).rejects.toMatchObject({
      status: 409,
      code: "stale_preview",
      message: expect.not.stringContaining("private-data"),
    });
    expect(fetch).toHaveBeenCalledOnce();
  });
});
