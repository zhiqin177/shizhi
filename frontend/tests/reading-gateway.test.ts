import { describe, it, expect } from "vitest";
import { allowed } from "@/lib/gateway";
import { bodyLimit } from "@/lib/management";
const id = "a".repeat(32);
function ok(method: string, url: string) {
  const [path, query] = url.split("?");
  return allowed("/api/v1/" + path, method, new URLSearchParams(query));
}
describe("desktop reader limits", () => {
  it("preserves each exact path and method", () => {
    for (const name of [
      "reading/feed",
      "reading/feed/detail",
      "reading/feed/days",
      "reading/space/sessions/input",
      "library/ask",
      "library/ask/reference",
      "reading/projects/" + id + "/timeline",
      "reading/projects/" + id + "/decision",
      "collection/preview",
    ]) {
      expect(ok("POST", "desk/" + name), name).toBe(true);
      expect(ok("POST", name)).toBe(false);
      expect(ok("POST", "desk/" + name + "?q=x")).toBe(false);
      expect(ok("DELETE", "desk/" + name)).toBe(false);
    }
    for (const p of [
      "reading/notes?limit=20&offset=0",
      "reading/notes/" + id + "?version=2",
      "reading/space/sessions/current",
      "reading/projects",
      "reading/space/permissions",
      "settings/skills",
      "settings/models",
    ])
      expect(ok("GET", "desk/" + p), p).toBe(true);
  });
  it("limits the new view to defined operations", () => {
    for (const [m, n] of [
      ["GET", "reading/notes?limit=0"],
      ["GET", "reading/notes?limit=3&limit=5"],
      ["GET", "reading/notes?other=3"],
      ["GET", "reading/notes/" + id + "?version=1&offset=0"],
      ["GET", "settings/models?name=x"],
      ["POST", "reading/feed/days/x"],
      ["PUT", "settings/models/custom"],
      ["POST", "library/ask/review"],
      ["POST", "reading/space/sessions"],
      ["POST", "skill-tasks"],
      ["GET", "reading/pins/" + id],
      ["PUT", "reading/history/" + id],
      ["DELETE", "reading/projects/" + id],
      ["PUT", "skills/test"],
    ])
      expect(ok(m, "desk/" + n), n).toBe(false);
  });
  it("uses the full fixed timetable size only on applicable routes", () => {
    expect(bodyLimit("collection/preview", "POST")).toBe(65536);
    expect(bodyLimit("discovery/profiles/" + id + "/schedule", "PUT")).toBe(
      65536,
    );
    expect(bodyLimit("discovery/profiles/" + id + "/permission", "PUT")).toBe(
      8192,
    );
    expect(bodyLimit("reading/space/sessions/input", "POST")).toBe(8192);
  });
});
