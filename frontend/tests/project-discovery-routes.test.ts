// @vitest-environment node
import { EventEmitter } from "node:events";
import { request } from "node:http";
import { expect, it, vi } from "vitest";
import { allowed, gateway } from "@/lib/gateway";
import { deadline } from "@/lib/management";

// No socket, server, native selector or model. Capture the outbound path in memory.
vi.mock("node:http", () => ({
  request: vi.fn(
    (
      options: { path: string; method: string },
      receive: (response: EventEmitter) => void,
    ) => {
      const upstream = new EventEmitter();
      return Object.assign(upstream, {
        end: (data?: Buffer) => {
          const response = Object.assign(new EventEmitter(), {
            headers: { "content-type": "application/json" },
            complete: true,
            statusCode: options.path.endsWith("/confirm") ? 202 : 200,
          });
          receive(response);
          response.emit(
            "data",
            Buffer.from(
              JSON.stringify({
                path: options.path,
                method: options.method,
                body: data?.toString(),
              }),
            ),
          );
          response.emit("end");
        },
      });
    },
  ),
}));

const root = "/api/v1/desk/reading/";
const key = "a".repeat(32);
const index = "project-index";
const reads = [index, index + "/choices", index + "/pending", index + "/daily"];
const purpose = "project-purpose";
const actions = [
  index + "/choose",
  index + "/recognize",
  index + "/import",
  index + "/contents",
  index + "/manual/preview",
  index + "/manual/confirm",
  index + "/manual/cancel",
  ...[
    "refresh",
    "review",
    "schedule",
    "revoke",
    "add-candidates",
    "daily",
    "match",
    "follow",
  ].map((part) => index + "/" + key + "/" + part),
  ...["preview", "confirm", "result", "cancel"].map(
    (part) => purpose + "/" + part,
  ),
];

it.each([...reads, ...actions])(
  "forwards %s only to the matching local v1 resource",
  async (path) => {
    expect(vi.isMockFunction(request)).toBe(true);
    const host = "localhost:39212";
    const body = reads.includes(path) ? undefined : "{}";
    const method = body ? "POST" : "GET";
    const response = await gateway(
      new Request("http://" + host + root + path, {
        method,
        body,
        headers: {
          host,
          origin: "http://" + host,
          "x-shizhi-action": "1",
          "content-length": "2",
          "content-type": "application/json",
        },
      }),
      { demo: false, base: "http://127.0.0.1:39213" },
    );
    expect(response.status).toBe(path.endsWith("/confirm") ? 202 : 200);
    expect(await response.json()).toEqual({
      path: "/api/v1/reading/" + path,
      method,
      body,
    });
  },
);

it.each([...reads, ...actions])(
  "keeps %s on its exact desktop method and blocks demo and development before forwarding",
  async (path) => {
    const method = reads.includes(path) ? "GET" : "POST";
    for (const verb of ["GET", "POST", "PUT", "DELETE", "PATCH"]) {
      expect(allowed(root + path, verb, new URLSearchParams())).toBe(
        verb === method,
      );
    }
    expect(
      allowed(root + path, method, new URLSearchParams("path=extra")),
    ).toBe(false);
    for (const prefix of ["/api/v1/reading/", "/api/v1/journal/reading/"]) {
      expect(allowed(prefix + path, method, new URLSearchParams())).toBe(false);
    }
    for (const destination of [
      { demo: true },
      { demo: false, development: true },
    ]) {
      const host = "localhost:39212";
      const response = await gateway(
        new Request("http://" + host + root + path, {
          method,
          headers: { host, origin: "http://" + host },
        }),
        destination,
      );
      expect(response.status).toBe(403);
      expect((await response.json()).error.code).toBe("restricted_mode");
    }
  },
);

it.each([
  index + "/scan",
  index + "/manual",
  index + "/manual/add",
  index + "/manual/confirm/" + key,
  index + "/" + key + "/recognize",
  index + "/follow",
  index + "/match",
  index + "/" + key + "/daily/enable",
  index + "/add-candidates",
  index + "/" + key + "/add-candidates/all",
  index + "/" + key + "/pending",
  index + "/refresh",
  index + "/" + key + "/choose",
  index + "/" + key.toUpperCase() + "/review",
  index + "/" + key.slice(1) + "/review",
  index + "/" + key + "/review/add",
  index + "/" + key + "/bind",
  purpose + "/generate",
  purpose + "/preview/" + key,
  purpose + "/confirm/",
])("rejects broader or malformed %s", (path) => {
  expect(allowed(root + path, "POST", new URLSearchParams())).toBe(false);
});

it("allows time for a native selection without lengthening ordinary reads", () => {
  expect(deadline("reading/project-index/choose", "POST")).toBe(130000);
  expect(deadline("reading/project-index/manual/preview", "POST")).toBe(130000);
  expect(deadline("reading/project-index/manual/confirm", "POST")).toBe(15000);
  expect(deadline("reading/project-index/manual/cancel", "POST")).toBe(9000);
  expect(deadline("reading/project-index/" + key + "/review", "POST")).toBe(
    15000,
  );
  expect(deadline("reading/project-index/" + key + "/refresh", "POST")).toBe(
    15000,
  );
  expect(
    deadline("reading/project-index/" + key + "/add-candidates", "POST"),
  ).toBe(15000);
  expect(deadline("reading/project-index")).toBe(9000);
  expect(deadline("reading/project-index/recognize", "POST")).toBe(30_000);
  expect(deadline("reading/project-index/import", "POST")).toBe(30_000);
  expect(deadline("reading/project-index/contents", "POST")).toBe(30_000);
  expect(deadline("discovery/connect", "POST")).toBe(30_000);
  expect(deadline("reading/project-index/" + key + "/follow", "POST")).toBe(
    15_000,
  );
  expect(deadline("reading/project-purpose/result", "POST")).toBe(9000);
});
it.each([{ demo: true }, { demo: false, development: true }])(
  "keeps nested project recognition on the desktop only, without blocking ordinary intake (%o)",
  async (destination) => {
    const host = "localhost:39212";
    async function connect(body: string, real = false) {
      return gateway(
        new Request("http://" + host + "/api/v1/desk/discovery/connect", {
          method: "POST",
          body,
          headers: {
            host,
            origin: "http://" + host,
            "x-shizhi-action": "1",
            "content-type": "application/json",
            "content-length": String(Buffer.byteLength(body)),
          },
        }),
        {
          base: "http://127.0.0.1:39213",
          ...(real ? { demo: false } : destination),
        },
      );
    }
    vi.mocked(request).mockClear();
    const withProjects = JSON.stringify({
      recognize_projects: true,
      confirm: true,
    });
    for (const test of [
      withProjects,
      '{"recognize_projects":"true"}',
      '{"recognize_projects":1}',
    ]) {
      expect((await connect(test)).status).toBe(403);
    }
    expect((await connect("[0]")).status).toBe(400);
    expect((await connect("{")).status).toBe(400);
    expect(request).not.toHaveBeenCalled();
    for (const ordinary of [
      '{"recognize_projects":false}',
      '{"confirm":true}',
    ]) {
      expect((await connect(ordinary)).status).toBe(200);
    }
    expect(await (await connect(withProjects, true)).json()).toEqual({
      method: "POST",
      path: "/api/v1/discovery/connect",
      body: withProjects,
    });
    expect(request).toHaveBeenCalledTimes(3);
  },
);
