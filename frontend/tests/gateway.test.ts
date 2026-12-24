// @vitest-environment node
import { createServer, type RequestListener } from "node:http";
import { once } from "node:events";
import { describe, expect, it } from "vitest";
import { allowed, gateway, localHost } from "@/lib/gateway";

const host = "127.0.0.1:8423";
const address = "http://" + host;
const path = "/api/v1/";
const action = {
  host,
  origin: address,
  "x-shizhi-action": "1",
  "content-length": "2",
  "content-type": "application/json",
};
const target = { demo: true, port: "8423", base: "http://127.0.0.1:8421" };

async function upstream(handler: RequestListener, request: Request, demo = true) {
  const server = createServer(handler).listen(0, "127.0.0.1");
  try {
    await once(server, "listening");
    const location = server.address();
    if (!location || typeof location === "string") throw new Error("missing test port");
    return await gateway(request, { ...target, demo, base: "http://127.0.0.1:" + location.port });
  } finally {
    server.close();
    await once(server, "close");
  }
}

describe("desktop routes", () => {
  it.each(["127.0.0.1:8423", "localhost:8423"])("accepts the bound host %s", (h) => {
    expect(localHost(h, "8423")).toBe(true);
  });
  it.each([
    "",
    "127.0.0.1",
    "LOCALHOST:8423",
    "localhost:0",
    "192.0.2.2:8423",
    "localhost:65536",
    "127.0.0.1:8424",
    "localhost:08423",
    "other.localhost:8423",
  ])("rejects %s", (h) => {
    expect(localHost(h, "8423")).toBe(false);
  });
  it.each([
    "health",
    "session/status",
    "session",
    "projects",
    "workspace",
    "library?limit=12",
    "library/" + "1".repeat(32),
    "jobs?limit=1",
    "jobs/" + "a".repeat(32),
    "briefs?cutoff=1734000000000&offset=0&news_offset=10",
  ])("passes only documented reads for %s", (route) => {
    const u = new URL(path + route, address);
    expect(allowed(u.pathname, "GET", u.searchParams)).toBe(true);
  });
  it.each([
    "__proto__",
    "constructor",
    "sources",
    "settings",
    "materials",
    "phones",
    "news",
    "jobs/a",
    "library/abc%2F123",
    "jobs?limit=0",
    "jobs?limit=13",
    "jobs?limit=1&limit=1",
    "briefs?offset=-1",
    "briefs?news_offset=1.5",
    "briefs?before=5",
    "projects?to=https://example.org",
    "session/status?x=1",
    "health?__proto__=1",
    "library?query=RAG",
    "library/" + "a".repeat(32) + "?limit=1",
  ])("refuses out of scope reads for %s", (route) => {
    const u = new URL(path + route, address);
    expect(allowed(u.pathname, "GET", u.searchParams)).toBe(false);
  });
  it.each(["POST", "PATCH", "PUT", "DELETE", "OPTIONS", "HEAD"])(
    "never permits %s to write business data",
    (method) => {
      for (const name of [
        "sources",
        "sources/pick",
        "settings/api",
        "library/import",
        "jobs",
        "jobs/confirm",
        "projects",
        "session/status",
      ]) {
        expect(allowed(path + name, method, new URLSearchParams())).toBe(false);
      }
      expect(allowed(path + "session", method, new URLSearchParams())).toBe(
        ["POST", "DELETE"].includes(method),
      );
      expect(allowed(path + "session", method, new URLSearchParams("t=1"))).toBe(false);
    },
  );
});

describe("origin checks and failure handling", () => {
  it.each([
    [{ host: "localhost:8000" }, 403],
    [{ origin: "" }, 403],
    [{ origin: "null" }, 403],
    [{ origin: "https://example.org" }, 403],
    [{ "sec-fetch-site": "cross-site" }, 403],
    [{ "sec-fetch-site": "same-site" }, 403],
    [{ "x-shizhi-action": "0" }, 403],
    [{ "content-length": "" }, 413],
    [{ "content-length": "9" }, 400],
    [{ "content-length": "8193" }, 413],
    [{ "content-type": "text/plain" }, 415],
    [{ "transfer-encoding": "chunked" }, 413],
  ] as const)("rejects bad input %o before forwarding", async (override, status) => {
    const req = new Request(address + path + "session", {
      method: "POST",
      body: "{}",
      headers: { ...action, ...override },
    });
    const response = await gateway(req, target);
    expect(response.status).toBe(status);
    expect(await response.json()).toMatchObject({
      error: { code: expect.any(String), message: expect.any(String) },
    });
    expect(response.headers.get("cache-control")).toBe("no-store");
  });
  it("rejects a missing origin even for a JSON login", async () => {
    const headers = new Headers(action);
    headers.delete("origin");
    const response = await gateway(
      new Request(address + path + "session", { method: "POST", body: "{}", headers }),
      target,
    );
    expect(response.status).toBe(403);
  });
  it.each([
    undefined,
    "",
    address,
    "http://127.0.0.1:70000",
    "https://example.com",
    "http://localhost:8421",
    "http://127.0.0.1:8421/",
    "http://127.0.0.1:8421@elsewhere",
  ])("fails closed for %s", async (base) => {
    const res = await gateway(new Request(address + path + "health", { headers: { host } }), {
      ...target,
      base,
    });
    expect(res.status).toBe(503);
    expect(await res.json()).toMatchObject({ error: { code: "configuration" } });
  });
  it.each([true, false])("isolates credentials and strips proxy headers, demo %s", async (demo) => {
    const name = demo ? "shizhi_demo" : "shizhi_session";
    const other = demo ? "shizhi_session" : "shizhi_demo";
    let observed;
    const req = new Request(address + path + "session", {
      method: "DELETE",
      body: "{}",
      headers: {
        ...action,
        "x-forwarded-host": "example.org",
        "x-forwarded-for": "example.org",
        authorization: "unrelated",
        cookie: other + "=other; " + name + "=demo-cookie; ignored=other",
        "sec-fetch-site": "same-origin",
      },
    });
    const reply = await upstream(
      (request, res) => {
        let payload = "";
        request.on("data", (chunk) => {
          payload += chunk;
        });
        request.on("end", () => {
          observed = { headers: request.headers, path: request.url, method: request.method, payload };
          res.writeHead(401, {
            "Content-Type": "application/json",
            "Set-Cookie": [name + "=revoked; HttpOnly; Path=/api/v1", other + "=no"],
          });
          res.end(JSON.stringify({ error: { code: "login_required", message: "login" } }));
        });
      },
      req,
      demo,
    );
    expect(observed).toMatchObject({
      headers: { ...action, cookie: name + "=demo-cookie", "sec-fetch-site": "same-origin" },
      path: path + "session",
      method: "DELETE",
      payload: "{}",
    });
    expect(JSON.stringify(observed)).not.toMatch(/other|example.org|unrelated/);
    expect(reply.status).toBe(401);
    expect(reply.headers.getSetCookie()).toEqual([name + "=revoked; HttpOnly; Path=/api/v1"]);
    expect(reply.headers.get("cache-control")).toBe("no-store");
    expect(await reply.json()).toMatchObject({ error: { code: "login_required" } });
  });
  it.each([302, 500])("blocks an upstream redirect or HTML page with status %s", async (status) => {
    const req = new Request(address + path + "health", { headers: { host } });
    const reply = await upstream((_, res) => {
      res.writeHead(status, {
        "Content-Type": status === 302 ? "application/json" : "text/html",
        Location: "https://example.org",
      });
      res.end("private text");
    }, req);
    expect(reply.status).toBe(503);
    expect(reply.headers.has("location")).toBe(false);
    expect(await reply.text()).not.toContain("private text");
  });
});
