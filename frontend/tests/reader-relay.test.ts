// @vitest-environment node
import { describe, expect, it, vi } from "vitest";
import { transport } from "@/phone/transport";
import type { DeviceKeys } from "@/phone/device";

// Exercise the real browser request construction with an in-memory fetch
// double. No DNS, network, actual relay URL, or live pairing is used here.
const relay = "https://fictional-reader.run.pinggy-free.link";
const id = "a".repeat(32);
function page(origin: string, reply: () => Response) {
  vi.stubGlobal("window", { location: new URL(origin) });
  const fetch = vi.fn<(url: string, options: RequestInit) => Promise<Response>>(
    async () => reply(),
  );
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

async function temporaryKeys(): Promise<DeviceKeys> {
  const local = await crypto.subtle.generateKey(
    { name: "AES-GCM", length: 256 },
    false,
    ["encrypt", "decrypt"],
  );
  return { id, inbound: local, outbound: local };
}

function expectRequest(
  fetch: ReturnType<typeof page>,
  endpoint: "pair" | "reading",
  pinggy: boolean,
  refresh = false,
) {
  expect(fetch).toHaveBeenCalledOnce();
  const [path, options] = fetch.mock.calls[0];
  expect(path).toBe("/api/v1/" + endpoint);
  expect(options).toMatchObject({
    method: "POST",
    credentials: "omit",
    redirect: "error",
    cache: "no-store",
    referrerPolicy: "no-referrer",
  });
  expect(options.headers).toEqual({
    "X-Shizhi-Action": "1",
    "Content-Type": "application/json",
    ...(pinggy ? { "X-Pinggy-No-Screen": "1" } : {}),
    ...(refresh ? { "X-Shizhi-Reader-Refresh": "1" } : {}),
  });
}

describe("phone API through an independent relay", () => {
  it("marks the claim as JSON without accepting a screening page as a challenge", async () => {
    const fetch = page(
      relay,
      () =>
        new Response("<html>Screening page</html>", {
          headers: { "Content-Type": "text/html" },
        }),
    );
    const pair = await crypto.subtle.generateKey(
      { name: "ECDH", namedCurve: "P-256" },
      false,
      ["deriveBits"],
    );
    const raw = await crypto.subtle.exportKey("raw", pair.publicKey);
    const publicKey = btoa(String.fromCharCode(...new Uint8Array(raw)))
      .replaceAll("+", "-")
      .replaceAll("/", "_")
      .replace(/=+$/, "");
    await expect(
      transport.exchange({ id, publicKey }, new AbortController().signal),
    ).rejects.toMatchObject({ kind: "offline" });
    expectRequest(fetch, "pair", true);
  });

  it.each(["status", "read", "logout"] as const)(
    "keeps %s credentialless and passes on a revoked session",
    async (operation) => {
      const fetch = page(relay, () => new Response(null, { status: 401 }));
      const keys = await temporaryKeys();
      const signal = new AbortController().signal;
      const reply =
        operation === "read"
          ? transport.read(keys, signal, {})
          : transport[operation](keys, signal);
      await expect(reply).rejects.toMatchObject({ kind: "denied" });
      expectRequest(fetch, "reading", true, operation === "read");
    },
  );

  it.each(["http://localhost:8422", "https://reader.example"])(
    "retains the original request on %s",
    async (origin) => {
      const fetch = page(origin, () => new Response(null, { status: 401 }));
      await expect(
        transport.status(await temporaryKeys(), new AbortController().signal),
      ).rejects.toMatchObject({ kind: "denied" });
      expectRequest(fetch, "reading", false);
    },
  );
});
