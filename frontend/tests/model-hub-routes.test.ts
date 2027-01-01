import { describe, expect, it } from "vitest";
import { allowed, gateway } from "@/lib/gateway";
import { bodyLimit } from "@/lib/management";

const root = "/api/v1/desk/settings/model-hub";
const operations = [
  [root, "GET"],
  [root + "/catalog", "POST"],
  [root + "/verify", "POST"],
  [root + "/service", "PUT"],
  [root + "/choices", "PUT"],
] as const;

describe("desktop-only model hub endpoints", () => {
  it.each(operations)(
    "only allows %s using %s with no query or phone alias",
    (url, method) => {
      const none = new URLSearchParams();
      expect(allowed(url, method, none)).toBe(true);
      expect(
        allowed(url, method, new URLSearchParams({ confirm: "true" })),
      ).toBe(false);
      expect(allowed(url + "/extra", method, none)).toBe(false);
      expect(allowed(url.replace("/desk/", "/phone/"), method, none)).toBe(
        false,
      );
      for (const other of ["GET", "POST", "PATCH", "PUT", "DELETE"]) {
        if (method !== other) expect(allowed(url, other, none)).toBe(false);
      }
    },
  );
  it.each(operations.slice(1))(
    "does not dispatch %s from demo or development mode",
    async (url, method) => {
      // There is no upstream destination. A route escaping the block fails as a
      // configuration error, never making a request even if this test regresses.
      const host = "127.0.0.1:49532",
        origin = "http://" + host;
      for (const mode of [{ demo: true }, { demo: false, development: true }]) {
        const request = new Request(origin + url, {
          method,
          headers: {
            host,
            origin,
            "sec-fetch-site": "same-origin",
            "x-shizhi-action": "1",
            "content-type": "application/json",
          },
          body: "{}",
        });
        const reply = await gateway(request, mode);
        expect(reply.status).toBe(403);
        expect((await reply.json()).error.code).toBe("restricted_mode");
      }
    },
  );
  it("accepts a bounded full manual list, never an arbitrary catalog upload", () => {
    const payload = {
      confirm: true,
      revision: "c".repeat(32),
      service: "custom",
      ticket: "a".repeat(64),
      api_key: "x".repeat(1024),
      base_url: "https://service.example.com/".padEnd(384, "y"),
      clear: false,
      enabled: true,
      manual: Array.from({ length: 64 }, (_, i) => ({
        id: String(i).padEnd(128, "z"),
        task: "voice_output",
      })),
    };
    const size = new TextEncoder().encode(JSON.stringify(payload)).length;
    const max = bodyLimit("settings/model-hub/service", "PUT");
    expect(max).toBeGreaterThanOrEqual(size);
    expect(max).toBeLessThanOrEqual(16384);
    expect(bodyLimit("settings/model-hub/choices", "PUT")).toBeLessThan(max);
  });
});
