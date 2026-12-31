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
const reads = [index, index + "/choices", index + "/pending"];
const purpose = "project-purpose";
const actions = [
  index + "/choose",
  ...["refresh", "review", "schedule", "revoke", "add-candidates"].map(
    (part) => index + "/" + key + "/" + part,
  ),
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
  expect(deadline("reading/project-purpose/result", "POST")).toBe(9000);
});
