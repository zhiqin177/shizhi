import { z } from "zod";
import {
  editionSchema,
  matchesEdition,
  type EditionQuery,
} from "@/lib/editions";
import type { DeviceKeys } from "./device";
import {
  advances,
  feedSchema,
  newsSchema,
  projectsSchema,
  type FeedQuery,
} from "./projection";

z.config({ jitless: true });
export class ReaderFault extends Error {
  constructor(
    public readonly kind:
      "denied" | "rate" | "mismatch" | "missing" | "offline",
    public readonly detail?: "projection_changed",
  ) {
    super(kind);
  }
}
const pattern = /^#pair=([a-f0-9]{32})\.(B[A-Za-z0-9_-]{86})$/;
export function parseOffer(fragment: string) {
  const parts = pattern.exec(fragment);
  return parts ? { id: parts[1], publicKey: parts[2] } : null;
}
export type Offer = NonNullable<ReturnType<typeof parseOffer>>;
const envelope = z.strictObject({
  id: z.string().regex(/^[a-f0-9]{32}$/),
  iv: z.string().regex(/^[A-Za-z0-9_-]{16}$/),
  encrypted: z
    .string()
    .min(22)
    .regex(/^[A-Za-z0-9_-]+$/),
});
const challenge = z.strictObject({
  digits: z.string().regex(/^[0-9]{6}$/),
  expires_at: z.int().positive(),
});
const changed = z.strictObject({
  error: z.strictObject({
    code: z.literal("projection_changed"),
    message: z.string().min(1).max(512),
  }),
});
const status = z.strictObject({ paired: z.boolean() });
const negotiatedStatus = status.extend({
  capabilities: z.array(z.string().min(1).max(64)).max(16).optional(),
});
const encoder = new TextEncoder(),
  decoder = new TextDecoder("utf-8", { fatal: true });
function decode(s: string) {
  return Uint8Array.from(
    atob(s.replaceAll("-", "+").replaceAll("_", "/")),
    (ch) => ch.charCodeAt(0),
  );
}
function encode(value: Uint8Array) {
  return btoa(String.fromCharCode(...value))
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replaceAll("=", "");
}
// The visitor still sees the relay's initial browser notice. A credentialless
// JSON request cannot carry that acknowledgement cookie. Pinggy documents
// this request header for API calls on its free HTTPS origins.
export function readerHeaders(site: Pick<Location, "protocol" | "hostname">) {
  const headers: Record<string, string> = {
    "X-Shizhi-Action": "1",
    "Content-Type": "application/json",
  };
  const freeRelay =
    /^[a-z0-9][a-z0-9-]{4,62}\.(?:(?:(?:a|free)\.)?pinggy\.link|free\.pinggy\.net|(?:(?:a|run)\.)?pinggy-free\.link)$/i;
  if (site.protocol === "https:" && freeRelay.test(site.hostname))
    headers["X-Pinggy-No-Screen"] = "1";
  return headers;
}

// A conflict can invalidate a projection, never grant access. Discard every
// response field and require another authenticated status + read.
export async function responseFault(result: Response, projection: boolean) {
  // Denial is final at the headers. A slow error body (or its cancellation)
  // must never keep a previously granted article on screen.
  if (result.status === 401 || result.status === 403) {
    void result.body?.cancel().catch(() => undefined);
    return new ReaderFault("denied");
  }
  if (projection && result.status === 409) {
    const type = result.headers.get("content-type") ?? "";
    if (/^application\/json(?:\s*;|$)/i.test(type)) {
      const body = await result.json().catch(() => null);
      if (changed.safeParse(body).success)
        return new ReaderFault("mismatch", "projection_changed");
    }
    return new ReaderFault("mismatch");
  }
  await result.text().catch(() => undefined);
  return new ReaderFault(
    result.status === 429
      ? "rate"
      : result.status === 404
        ? "missing"
        : "offline",
  );
}

async function post(
  path: "pair" | "reading",
  body: object,
  signal: AbortSignal,
  negotiate = false,
  news = false,
  refresh = false,
) {
  const ctrl = new AbortController();
  const stop = () => ctrl.abort();
  signal.throwIfAborted();
  signal.addEventListener("abort", stop, { once: true });
  const timer = setTimeout(stop, 10000);
  try {
    const result = await fetch("/api/v1/" + path, {
      method: "POST",
      credentials: "omit",
      redirect: "error",
      cache: "no-store",
      referrerPolicy: "no-referrer",
      signal: ctrl.signal,
      headers: {
        ...readerHeaders(window.location),
        // Opt in to a content-only conflict on existing read operations.
        // No new operation, access or pairing capability is requested.
        ...(refresh ? { "X-Shizhi-Reader-Refresh": "1" } : {}),
        ...(negotiate
          ? { "X-Shizhi-Reader-Features": "1", "X-Shizhi-Reader-News": "1" }
          : {}),
      },
      body: JSON.stringify(body),
    });
    if (!result.ok) throw await responseFault(result, news || refresh);
    if (!result.headers.get("content-type")?.startsWith("application/json"))
      throw new ReaderFault("offline");
    const parsed = envelope.safeParse(await result.json());
    if (!parsed.success) throw new ReaderFault("mismatch");
    return parsed.data;
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", stop);
  }
}
async function unpack<T>(
  session: DeviceKeys,
  response: z.infer<typeof envelope>,
  iv: string,
  schema: z.ZodType<T>,
) {
  if (response.id !== session.id) throw new ReaderFault("mismatch");
  try {
    const aad = encoder.encode("reply:" + session.id + ":" + iv);
    const plain = await crypto.subtle.decrypt(
      { name: "AES-GCM", iv: decode(response.iv), additionalData: aad },
      session.inbound,
      decode(response.encrypted),
    );
    return schema.parse(JSON.parse(decoder.decode(plain)));
  } catch {
    throw new ReaderFault("mismatch");
  }
}
// Wire-compatible with the original separate reader. Browser-native operations
// only. The private key is never exported and the response is bound to its request.
export async function exchange({ id, publicKey }: Offer, signal: AbortSignal) {
  const params = { name: "ECDH", namedCurve: "P-256" };
  const kp = await crypto.subtle.generateKey(params, false, ["deriveBits"]);
  const remote = await crypto.subtle.importKey(
    "raw",
    decode(publicKey),
    params,
    false,
    [],
  );
  const shared = await crypto.subtle.deriveBits(
    { name: "ECDH", public: remote },
    kp.privateKey,
    256,
  );
  const hk = await crypto.subtle.importKey("raw", shared, "HKDF", false, [
    "deriveBits",
  ]);
  const keys = await crypto.subtle.deriveBits(
    {
      name: "HKDF",
      hash: "SHA-256",
      salt: encoder.encode(id),
      info: encoder.encode("shizhi/reader/v1/session"),
    },
    hk,
    512,
  );
  const outbound = await crypto.subtle.importKey(
    "raw",
    keys.slice(0, 32),
    "AES-GCM",
    false,
    ["encrypt"],
  );
  const inbound = await crypto.subtle.importKey(
    "raw",
    keys.slice(32),
    "AES-GCM",
    false,
    ["decrypt"],
  );
  const session = { id, outbound, inbound };
  const mobile = await crypto.subtle.exportKey("raw", kp.publicKey);
  const result = await post(
    "pair",
    { id, public_key: encode(new Uint8Array(mobile)) },
    signal,
  );
  return {
    session,
    challenge: await unpack(session, result, "pair", challenge),
  };
}
async function request<T>(
  session: DeviceKeys,
  signal: AbortSignal,
  operation: "status" | "read" | "feed" | "news" | "projects" | "logout",
  schema: z.ZodType<T>,
  params: EditionQuery = {},
  negotiate = false,
) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const encrypted = await crypto.subtle.encrypt(
    {
      name: "AES-GCM",
      iv,
      additionalData: encoder.encode("request:" + session.id),
    },
    session.outbound,
    encoder.encode(JSON.stringify({ ...params, operation })),
  );
  const result = await post(
    "reading",
    {
      id: session.id,
      iv: encode(iv),
      encrypted: encode(new Uint8Array(encrypted)),
    },
    signal,
    negotiate,
    operation === "news",
    operation === "projects" || operation === "read" || operation === "feed",
  );
  return unpack(session, result, encode(iv), schema);
}
export const transport = {
  exchange,
  // Old servers accept a normal status request and ignore this opt-in header.
  // Only the authenticated response can enable optional operations.
  async negotiate(keys: DeviceKeys, signal: AbortSignal) {
    return request(keys, signal, "status", negotiatedStatus, {}, true);
  },
  async status(keys: DeviceKeys, signal: AbortSignal) {
    return (await request(keys, signal, "status", status)).paired;
  },
  async logout(keys: DeviceKeys, signal: AbortSignal) {
    if ((await request(keys, signal, "logout", status)).paired)
      throw new ReaderFault("mismatch");
  },
  async projects(keys: DeviceKeys, signal: AbortSignal) {
    return request(keys, signal, "projects", projectsSchema);
  },
  async feed(keys: DeviceKeys, signal: AbortSignal, q: FeedQuery = {}) {
    const { cutoff, offset, news_offset } = q;
    const window = await request(keys, signal, "feed", feedSchema, {
      cutoff,
      offset,
      news_offset,
    });
    if (!advances(q, window)) throw new ReaderFault("mismatch");
    return window;
  },
  async news(keys: DeviceKeys, signal: AbortSignal, q: FeedQuery = {}) {
    const { cutoff, offset, news_offset } = q;
    const window = await request(keys, signal, "news", newsSchema, {
      cutoff,
      offset,
      news_offset,
    });
    if (!advances(q, window)) throw new ReaderFault("mismatch");
    return window;
  },
  async read(keys: DeviceKeys, signal: AbortSignal, q: EditionQuery) {
    const data = await request(keys, signal, "read", editionSchema, q);
    if (!matchesEdition(data, q)) throw new ReaderFault("mismatch");
    return data;
  },
};
