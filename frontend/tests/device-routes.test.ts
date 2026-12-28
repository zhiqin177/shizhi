// @vitest-environment node
import { describe, expect, it } from "vitest";
import { allowed } from "@/lib/gateway";

const phone = "0123456789abcdef".repeat(2);
const approval = "fedcba9876543210".repeat(2);
const root = "/api/v1/journal/phones/";
const scope = phone + "/scope";
const operations = [
  ["GET", scope],
  ["GET", scope + "/progress"],
  ["GET", scope + "/copies"],
  ["PUT", scope + "/setting"],
  ["POST", scope + "/candidates"],
  ["POST", scope + "/progress/versions"],
  ["POST", scope + "/progress/preview"],
  ["POST", scope + "/progress"],
  ["POST", scope + "/summaries/preview"],
  ["POST", scope + "/summaries/confirm"],
  ["POST", scope + "/copies/preview"],
  ["POST", scope + "/copies"],
  ["DELETE", scope + "/summaries/" + approval],
  ["DELETE", scope + "/copies/" + approval],
];
const pairing = [
  ["GET", ""],
  ["GET", "qr/" + phone + ".png"],
  ["POST", "code"],
  ["DELETE", "code"],
  ["POST", "confirm"],
  ["DELETE", phone],
];

function accepts(method: string, path: string, query = "") {
  return allowed(path, method, new URLSearchParams(query));
}

function checkMethods(path: string, routes: string[][]) {
  const expected = routes.filter(([, p]) => p === path).map(([m]) => m);
  for (const method of [
    "GET",
    "POST",
    "PUT",
    "DELETE",
    "PATCH",
    "HEAD",
    "OPTIONS",
    "get",
    "post",
  ]) {
    const url = path ? root + path : root.slice(0, -1);
    expect(accepts(method, url), method + " " + url).toBe(
      expected.includes(method),
    );
  }
}

describe("desktop device permission routes", () => {
  it.each(operations)("allows %s %s without parameters", (method, path) => {
    expect(accepts(method, root + path)).toBe(true);
  });

  it("denies the former batch change and unconfirmed summary paths", () => {
    expect(accepts("PUT", root + scope)).toBe(false);
    checkMethods(scope + "/summaries", []);
  });

  it("limits each scope path to its exact HTTP methods", () => {
    for (const path of new Set(operations.map(([, p]) => p))) {
      checkMethods(path, operations);
    }
  });

  it.each(operations)("refuses all query fields on %s %s", (method, path) => {
    for (const query of [
      "q=",
      "offset=0",
      "version=1&version=2",
      "confirm=true",
    ]) {
      expect(accepts(method, root + path, query), query).toBe(false);
    }
  });

  it("requires a lowercase 32-digit hexadecimal ID in both positions", () => {
    for (const bad of [
      "",
      phone.slice(1),
      phone + "0",
      phone.toUpperCase(),
      "g" + phone.slice(1),
      " " + phone,
      phone.slice(0, 8) + "-" + phone.slice(8),
      "%30" + phone.slice(1),
    ]) {
      for (const [method, path] of operations) {
        expect(accepts(method, root + path.replace(phone, bad)), path).toBe(
          false,
        );
      }
      expect(accepts("DELETE", root + scope + "/summaries/" + bad)).toBe(false);
    }
    for (const valid of ["0".repeat(32), "f".repeat(32)]) {
      expect(accepts("GET", root + valid + "/scope")).toBe(true);
      expect(accepts("DELETE", root + scope + "/summaries/" + valid)).toBe(
        true,
      );
    }
  });

  it("keeps all scope operations in the desktop journal namespace", () => {
    for (const [method, path] of operations) {
      for (const prefix of [
        "/api/v1/phones/",
        "/api/v1/desk/phones/",
        "/api/v2/journal/phones/",
      ]) {
        expect(accepts(method, prefix + path), prefix + path).toBe(false);
      }
      for (const variant of [
        path + "/",
        path + "/extra",
        path.replace("/scope", "//scope"),
      ]) {
        expect(accepts(method, root + variant), variant).toBe(false);
      }
    }
  });

  it("does not add related but undefined operations", () => {
    for (const path of [
      scope + "/preview",
      scope + "/summary",
      scope + "/progress/" + approval,
      scope + "/summaries/preview/" + approval,
      scope + "/progress/preview/preview",
      scope + "/summaries/" + approval + "/preview",
      "code/scope",
      "confirm/scope",
      "qr/" + phone + "/scope",
    ]) {
      checkMethods(path, []);
    }
  });

  it("preserves the existing pairing, QR, cancel and unpair operations", () => {
    for (const path of new Set(pairing.map(([, p]) => p))) {
      checkMethods(path, pairing);
    }
    for (const [method, path] of pairing) {
      expect(
        accepts(method, path ? root + path : root.slice(0, -1), "confirm=true"),
      ).toBe(false);
    }
  });
});
