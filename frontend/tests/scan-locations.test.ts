// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import { allowed } from "@/lib/gateway";
import type { DiscoveryView, ScanLocation } from "@/lib/operations";
import {
  locationDestination,
  promptLocations,
  storeLocations,
} from "@/lib/scan-locations";

afterEach(() => {
  vi.unstubAllGlobals();
});
const route = "/api/v1/desk/discovery/locations";
const saved: DiscoveryView = {
  scan_enabled: false,
  scan_locations: ["personal", "commands"],
  partial: false,
  apps: [],
  scanned_at: 0,
  version: 5,
  dismissed: false,
};
const previous: DiscoveryView = {
  ...saved,
  scan_locations: ["system"],
  version: 4,
  partial: true,
  scanned_at: 100,
  apps: [
    {
      title: "虚构工具",
      key: "sample",
      icon: null,
      native: null,
      scope: "虚构范围",
    },
  ],
};
function transport(response: unknown, status = 200) {
  const f = vi.fn(async (_: string, init: RequestInit) => {
    expect(init.cache).toBe("no-store");
    expect(init.credentials).toBe("same-origin");
    expect(init.redirect).toBe("error");
    return Response.json(response, { status });
  });
  vi.stubGlobal("fetch", f);
  vi.stubGlobal("location", { pathname: "/today" });
  return f;
}
it("allows only a same-origin desktop PUT on the exact path, preserving existing narrow scan and source flows", () => {
  const empty = new URLSearchParams();
  expect(allowed(route, "PUT", empty)).toBe(true);
  expect(allowed("/api/v1/desk/discovery/scan", "PUT", empty)).toBe(true);
  expect(allowed("/api/v1/desk/discovery/rescan", "POST", empty)).toBe(true);
  for (const method of ["POST", "PATCH", "DELETE", "GET", "HEAD"])
    expect(allowed(route, method, empty)).toBe(false);
  for (const prefix of ["", "journal/", "phone/"])
    expect(
      allowed("/api/v1/" + prefix + "discovery/locations", "PUT", empty),
    ).toBe(false);
  expect(allowed(route, "PUT", new URLSearchParams("scan=1"))).toBe(false);
  expect(allowed(route + "/enable", "PUT", empty)).toBe(false);
});
it("sends only reviewed groups and revision, never the scan switch, tools or sources", async () => {
  const f = transport(saved);
  const answer = await storeLocations(previous, previous.version, [
    "commands",
    "personal",
  ]);
  expect(answer).toEqual(saved);
  expect(answer.apps).toEqual([]);
  expect(previous.apps.length).toBe(1);
  expect(f).toHaveBeenCalledOnce();
  const [url, init] = f.mock.calls[0];
  expect(url).toBe(route);
  expect(init.method).toBe("PUT");
  expect(JSON.parse(String(init.body))).toEqual({
    locations: ["commands", "personal"],
    version: previous.version,
    confirm: true,
  });
});
it.each([
  { scan_enabled: true },
  { scan_enabled: undefined },
  { version: 4 },
  { version: 6 },
  { dismissed: true },
  { scanned_at: 123 },
  { partial: true },
  { apps: previous.apps },
  { scan_locations: [] },
  { scan_locations: undefined },
  { scan_locations: ["personal", "personal"] },
  { scan_locations: ["personal"] },
  { scan_locations: ["personal", "commands", "system"] },
])(
  "rejects stale, widened, enabled, or residual inventory replies %j",
  async (bad) => {
    const f = transport({ ...saved, ...bad });
    await expect(
      storeLocations(previous, 4, saved.scan_locations),
    ).rejects.toMatchObject({ code: "stale" });
    expect(f).toHaveBeenCalledOnce();
  },
);
it.each([401, 403, 404, 409, 500])(
  "never falls back to enabling, rescanning or a different route after %i",
  async (status) => {
    const f = transport({ error: { code: "unavailable" } }, status);
    await expect(
      storeLocations(previous, 4, saved.scan_locations),
    ).rejects.toMatchObject({ status });
    expect(f).toHaveBeenCalledOnce();
    expect(f.mock.calls[0][0]).toBe(route);
  },
);
it("rejects enabled, unchanged, stale or invalid requests before I/O", async () => {
  const f = transport(saved);
  for (const locations of [
    [],
    ["system"],
    ["commands", "commands"],
    ["stray"],
  ]) {
    await expect(
      storeLocations(previous, 4, locations as ScanLocation[]),
    ).rejects.toMatchObject({ code: "stale" });
  }
  await expect(storeLocations(previous, 1, ["personal"])).rejects.toMatchObject(
    { code: "stale" },
  );
  await expect(
    storeLocations({ ...previous, scan_enabled: true }, 4, ["personal"]),
  ).rejects.toMatchObject({ code: "stale" });
  expect(f).not.toHaveBeenCalled();
});
it("reads the narrowed prompt selection, never silently reselecting all locations", async () => {
  const f = transport(saved);
  await expect(
    promptLocations(5, new AbortController().signal),
  ).resolves.toEqual(saved.scan_locations);
  expect(f).toHaveBeenCalledOnce();
  expect(f.mock.calls[0][0]).toBe("/api/v1/desk/discovery");
  expect(f.mock.calls[0][1].method).toBe("GET");
});
it.each([
  { dismissed: true },
  { version: 6 },
  { scan_enabled: true },
  { scan_locations: [] },
  { scanned_at: 22 },
])("stops a dashboard prompt on mismatched state %j", async (bad) => {
  const f = transport({ ...saved, ...bad });
  await expect(
    promptLocations(5, new AbortController().signal),
  ).rejects.toMatchObject({ code: "stale" });
  expect(f).toHaveBeenCalledOnce();
});
it("consumes only the location anchor and leaves the application chooser and return parameters intact", () => {
  const sources =
    "/today?view=settings&panel=sources&return=%2Fprojects%23section&filter=1&filter=2";
  const url = (path: string) => new URL(path, "https://desk.example");
  for (const path of [sources, "/sources"]) {
    expect(locationDestination(url(path + "#scan-locations"))).toBe(path);
    expect(locationDestination(url(path + "#discover"))).toBeNull();
    expect(locationDestination(url(path + "#view=history"))).toBeNull();
  }
  expect(
    locationDestination(
      url("/today?view=settings&panel=skills#scan-locations"),
    ),
  ).toBeNull();
});
