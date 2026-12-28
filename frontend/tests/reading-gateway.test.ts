// @vitest-environment node
import { once } from "node:events";
import { createServer } from "node:http";
import { describe, expect, it } from "vitest";
import { allowed, gateway } from "@/lib/gateway";
import { bodyLimit, deadline } from "@/lib/management";

const id = "ac".repeat(16);
const root = "/api/v1/";
const sessions = "reading/space/sessions/";
const project = "reading/projects/" + id;
const resources = {
  GET: [
    sessions + "current",
    sessions + "topics",
    "reading/space/permissions",
    "reading/space/settings",
    "reading/projects",
    "reading/notes",
    "settings/skills",
    "settings/models",
  ],
  POST: [
    sessions + "input",
    sessions + "open",
    "reading/feed",
    "reading/feed/detail",
    "reading/feed/days",
    "reading/pins",
    "reading/history",
    "reading/history/locate",
    "reading/notes",
    "reading/space/settings/preview",
    "reading/space/settings/reset",
    "library/ask",
    "library/ask/reference",
    project + "/timeline",
    project + "/decision",
    "settings/skills",
    "settings/skills/" + id + "/preview",
    "settings/skills/assist",
  ],
  PUT: [
    "reading/space/settings",
    "reading/places/by-entry/" + id,
    "reading/history",
    "reading/notes/" + id,
    project + "/intro",
    "settings/skills/" + id,
    "settings/skills/" + id + "/enabled",
    "skills/model-evaluation",
    "settings/models/text",
    "settings/models/retrieval",
    "settings/models/rerank",
    "settings/models/vision",
  ],
  DELETE: [
    "reading/notes/" + id,
    "reading/history/" + id,
    "settings/skills/" + id,
  ],
};
function route(method: string, name: string, query = "", prefix = "desk/") {
  return allowed(root + prefix + name, method, new URLSearchParams(query));
}

describe("continuous reading stays inside the authenticated desktop", () => {
  for (const [verb, paths] of Object.entries(resources)) {
    it.each(paths)(
      "allows only the exact route for " + verb + " %s",
      (path) => {
        expect(route(verb, path)).toBe(true);
        for (const prefix of ["", "journal/", "phone/"])
          expect(route(verb, path, "", prefix)).toBe(false);
        expect(route(verb, path + "/")).toBe(false);
        expect(route(verb, path, "force=1")).toBe(false);
        expect(route("PATCH", path)).toBe(false);
        if (verb !== "GET")
          expect(route(verb, path, "offset=0&limit=12")).toBe(false);
      },
    );
  }
  it.each([
    sessions + "current",
    sessions + "topics",
    "reading/notes",
    "settings/skills",
  ])("checks pagination, including older answers on %s", (path) => {
    for (const q of [
      "offset=20&limit=20",
      "offset=0&limit=12",
      "limit=50&offset=1000000",
    ])
      expect(route("GET", path, q), q).toBe(true);
    for (const q of [
      "offset=-1",
      "offset=1000001",
      "offset=01",
      "offset=0&offset=20",
      "limit=10&limit=10",
      "offset=0&limit=0",
      "limit=51",
      "limit=1.0",
      "limit=+1",
      "q=x",
      "version=1",
      "limit=20&unknown=1",
    ])
      expect(route("GET", path, q), q).toBe(false);
  });
  it.each(["reading/notes/", "reading/pins/"])(
    "requires a single revision for %s",
    (path) => {
      expect(route("GET", path + id, "version=1")).toBe(true);
      for (const q of [
        "",
        "version=0",
        "version=-1",
        "version=1&version=2",
        "version=1&offset=0",
      ])
        expect(route("GET", path + id, q), q).toBe(false);
      expect(route("GET", path + id.toUpperCase(), "version=1")).toBe(false);
    },
  );
  it.each([
    ["GET", "reading/feed"],
    ["GET", "reading/feed%2Fdetail"],
    ["GET", sessions + "input"],
    ["GET", sessions + "current", "next=https://example.org"],
    ["POST", sessions + "current"],
    ["POST", "reading/feed/detail/other"],
    ["POST", "reading/pins/" + id + "/translation"],
    ["POST", "reading/pins/" + id + "/figures"],
    ["POST", "reading/projects/" + id.toUpperCase() + "/timeline"],
    ["POST", "reading/projects/" + id.slice(1) + "/decision"],
    ["POST", "reading/projects/" + id + "/decision/force"],
    ["POST", "library/ask/review"],
    ["POST", "settings/skills/" + id + "/queue"],
    ["POST", "skill-tasks"],
    ["POST", "workspace/ask"],
    ["PUT", "reading/space/permissions"],
    ["PUT", "discovery/profiles/" + id + "/permission"],
    ["PUT", "phones/" + id + "/scope"],
    ["PUT", "settings/models/custom"],
    ["PUT", "skills/other"],
    ["DELETE", "reading/projects/" + id],
    ["constructor", "reading/space/settings"],
  ])("does not add %s %s", (verb: string, path: string, query?: string) => {
    expect(route(verb, path, query)).toBe(false);
  });
  it("does not widen existing limits", () => {
    expect(bodyLimit(sessions + "input", "POST")).toBe(8192);
    expect(deadline(sessions + "input")).toBe(9000);
  });
});

describe("desk proxy with a temporary loopback responder", () => {
  it("preserves 401/409 and strips unrelated credentials and forward headers", async () => {
    const seen: object[] = [];
    const server = createServer((req, res) => {
      seen.push({
        url: req.url,
        cookie: req.headers.cookie,
        auth: req.headers.authorization,
        forwarded: req.headers["x-forwarded-host"],
        action: req.headers["x-shizhi-action"],
      });
      req.resume();
      res.writeHead(req.method === "GET" ? 401 : 409, {
        "Content-Type": "application/json",
      });
      res.end(
        JSON.stringify({ error: { code: "stale", message: "请重新读取。" } }),
      );
    }).listen(0, "127.0.0.1");
    try {
      await once(server, "listening");
      const address = server.address();
      if (!address || typeof address === "string")
        throw new Error("未创建隔离接口");
      const dest = {
        demo: true,
        port: "1",
        base: "http://127.0.0.1:" + address.port,
      };
      const host = "127.0.0.1:1";
      const origin = "http://" + host;
      const headers = {
        host,
        origin,
        cookie: "shizhi_demo=test-sample; shizhi_session=test-other",
        authorization: "test-only",
        "x-forwarded-host": "example.org",
      };
      const url = origin + root + "desk/" + sessions;
      const query = "current?offset=20&limit=20";
      const response = await gateway(
        new Request(url + query, { headers }),
        dest,
      );
      expect(response.status).toBe(401);
      expect(response.headers.get("cache-control")).toBe("no-store");
      const send = (extra: Record<string, string>) =>
        gateway(
          new Request(url + "input", {
            method: "POST",
            headers: {
              ...headers,
              "x-shizhi-action": "1",
              "content-type": "application/json",
              "content-length": "2",
              ...extra,
            },
            body: "{}",
          }),
          dest,
        );
      expect((await send({ origin: "https://example.org" })).status).toBe(403);
      expect((await send({ "sec-fetch-site": "cross-site" })).status).toBe(403);
      expect((await send({ "x-shizhi-action": "0" })).status).toBe(403);
      expect((await send({ "content-length": "8193" })).status).toBe(413);
      expect((await send({})).status).toBe(409);
      expect(seen).toStrictEqual([
        {
          url: root + sessions + query,
          cookie: "shizhi_demo=test-sample",
          auth: undefined,
          forwarded: undefined,
          action: undefined,
        },
        {
          url: root + sessions + "input",
          cookie: "shizhi_demo=test-sample",
          auth: undefined,
          forwarded: undefined,
          action: "1",
        },
      ]);
    } finally {
      server.close();
      await once(server, "close");
    }
  });
});
