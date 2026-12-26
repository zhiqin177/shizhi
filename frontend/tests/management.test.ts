// @vitest-environment node
import { createServer } from "node:http";
import { once } from "node:events";
import { describe, it, expect } from "vitest";
import { allowed, gateway } from "@/lib/gateway";
import { bodyLimit, deadline } from "@/lib/management";
const id = "1".repeat(32);
const root = "/api/v1/desk/";
const host = "127.0.0.1:8423";
const address = "http://" + host;

function passes(method: string, path: string) {
  const url = new URL(root + path, address);
  return allowed(url.pathname, method, url.searchParams);
}
describe("additional desktop operations are scoped to their own route table", () => {
  const resources = [
    ["GET", "projects"],
    ["GET", "projects/" + id],
    ["GET", "sources"],
    ["GET", "discovery"],
    ["PUT", "discovery/scan"],
    ["PATCH", "discovery"],
    ["POST", "discovery/rescan"],
    ["POST", "discovery/connect"],
    ...["codex", "claude", "deepseek", "workbuddy", "qwen", "gemini", "ai"].map(
      (k) => ["GET", "library?source=" + k],
    ),
    ["GET", "sync-runs/" + id],
    [
      "GET",
      "library?limit=12&offset=0&q=研究&project_id=" +
        id +
        "&tag=录音&category=report&favorite=true&missing=true&source=reports",
    ],
    ["GET", "library/" + id],
    ["GET", "library/" + id + "/versions?before=" + id],
    ["GET", "library/" + id + "/versions/" + id],
    ["GET", "settings"],
    ["GET", "materials"],
    ["GET", "jobs"],
    ["GET", "jobs/" + id],
    ["POST", "projects"],
    ["POST", "changes/" + id + "/review"],
    ["PATCH", "projects/" + id],
    ["POST", "sources"],
    ["POST", "sources/pick"],
    ["PATCH", "sources/" + id],
    ["POST", "sources/" + id + "/sync"],
    ["POST", "library/import"],
    ["PATCH", "library/" + id],
    ["PUT", "library/" + id + "/group"],
    ["PUT", "library/" + id + "/project"],
    ["DELETE", "library/" + id],
    ["POST", "providers/check"],
    ["PUT", "settings/api"],
    ["DELETE", "settings/api"],
    ["POST", "jobs"],
    ["POST", "jobs/" + id + "/confirm"],
  ];
  it.each(resources)("allows %s %s", (method, path) =>
    expect(passes(method, path)).toBe(true),
  );
  it.each([
    ["POST", "jobs/" + id + "/confirm?force=1"],
    ["GET", "jobs/" + id + "/confirm"],
    ["POST", "jobs/confirm"],
    ["POST", "jobs/" + id.toUpperCase() + "a/confirm"],
    ["GET", "jobs?limit=999"],
    ["PATCH", "projects/" + id + "?a=1"],
    ["POST", "sources/" + id + "/sync/"],
    ["DELETE", "sources/" + id],
    ["GET", "discovery?files=true"],
    ["GET", "discovery/connect"],
    ["GET", "discovery/rescan"],
    ["POST", "discovery"],
    ["DELETE", "discovery"],
    ["POST", "discovery/connect?auto=1"],
    ["POST", "discovery/connect/"],
    ["POST", "discovery/scan"],
    ["PUT", "discovery/scan?auto=1"],
    ["GET", "discovery/scan"],
    ["GET", "library?source=codex_history"],
    ["GET", "settings/api"],
    ["POST", "settings/api"],
    ["PUT", "providers/check"],
    ["GET", "phones"],
    ["GET", "news"],
    ["GET", "methods"],
    ["GET", "preferences"],
    ["GET", "library?limit=1&limit=2"],
    ["GET", "library?source=progress_file"],
    ["GET", "library?category=manual"],
    ["GET", "library?q=" + "词".repeat(141)],
    ["GET", "library?tag=" + "a".repeat(33)],
    ["GET", "library?tag=a%0Ab"],
    ["GET", "library?project_id=any"],
    ["GET", "library?favorite=0"],
    ["GET", "library?offset=-1"],
    ["GET", "library?limit=101"],
    ["GET", "library?__proto__=1"],
    ["GET", "library?constructor=test"],
    ["GET", "library?extra=value"],
    ["GET", "library/" + id + "%2Fversions%2F" + id],
    ["GET", "library/" + id + "/versions/abc"],
    ["GET", "library/" + id + "/versions"],
    ["GET", "library/" + id + "/versions?before=bad"],
    ["GET", "library/" + id + "/versions?before=" + id + "&before=" + id],
    ["GET", "library/" + id + "/versions?before=" + id + "&limit=101"],
    ["PUT", "library/" + id + "/versions?before=" + id],
    ["GET", "session/status"],
    ["HEAD", "projects"],
    ["TRACE", "jobs"],
    ["GET", "projects/" + "A".repeat(32)],
    ["POST", "jobs/" + id + "%00/confirm"],
    ["constructor", "jobs"],
  ])("refuses %s %s", (method, path) =>
    expect(passes(method, path)).toBe(false),
  );
  it("does not give the reader the same write privileges", () => {
    expect(
      allowed("/api/v1/library/" + id + "/versions", "GET", new URLSearchParams({ before: id })),
    ).toBe(false);
    for (const [method, name] of resources.filter(([verb]) => verb !== "GET")) {
      expect(allowed("/api/v1/" + name, method, new URLSearchParams())).toBe(
        false,
      );
    }
  });
  it("applies endpoint-specific lengths and time limits only", () => {
    expect(bodyLimit("library/import", "POST")).toBe(7_010_000);
    expect(bodyLimit("library/" + id, "PATCH")).toBe(1_500_000);
    expect(bodyLimit("library/" + id, "DELETE")).toBe(8192);
    expect(bodyLimit("library/import", "PATCH")).toBe(8192);
    expect(deadline("library/import")).toBe(45_000);
    expect(deadline("sources/pick")).toBe(125_000);
    expect(deadline("jobs")).toBe(9000);
  });
});

function submit(path: string, body: string, size?: string) {
  return new Request(address + root + path, {
    method: "POST",
    body,
    headers: {
      host,
      origin: address,
      "x-shizhi-action": "1",
      "content-type": "application/json",
      "content-length": size ?? String(Buffer.byteLength(body)),
      cookie: "shizhi_demo=sample; shizhi_session=local; extra=ignore",
    },
  });
}
it.each([
  ["library/import", "7010001", 413],
  ["jobs", "8193", 413],
  ["projects", "0", 400],
  ["library/import", "-2", 413],
  ["sources/pick", "4", 400],
] as const)(
  "rejects untrusted lengths for %s (%s)",
  async (path, size, status) => {
    const result = await gateway(submit(path, "{}", size), {
      base: "http://127.0.0.1:1234",
      demo: false,
    });
    expect(result.status).toBe(status);
  },
);
it("transmits only the allowed loopback path and session, preserving the actual length above 8 KiB", async () => {
  const body = JSON.stringify({
    filename: "示例.md",
    content: "A".repeat(16900),
  });
  let actual;
  const server = createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      actual = {
        path: req.url,
        source: req.headers.origin,
        cookie: req.headers.cookie,
        length: req.headers["content-length"],
        body: Buffer.concat(chunks).toString(),
      };
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end("{}");
    });
  });
  server.listen(0, "127.0.0.1");
  try {
    await once(server, "listening");
    const addr = server.address();
    if (!addr || typeof addr === "string") throw new Error();
    const result = await gateway(submit("library/import", body), {
      base: "http://127.0.0.1:" + addr.port,
      demo: false,
    });
    expect(result.status).toBe(200);
    expect(actual).toEqual({
      path: "/api/v1/library/import",
      source: address,
      cookie: "shizhi_session=local",
      length: String(Buffer.byteLength(body)),
      body,
    });
  } finally {
    server.close();
  }
});
