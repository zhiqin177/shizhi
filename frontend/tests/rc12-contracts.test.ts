// @vitest-environment node
import { describe, it, expect } from "vitest";
import { allowed, gateway } from "@/lib/gateway";
import { bodyLimit, deadline } from "@/lib/management";
import { permitted } from "@/lib/skill-delivery";
import { passages } from "@/lib/qwen-voice";

const id = "a".repeat(32);
const root = "/api/v1/desk/";
const routes = [
  ["GET", "settings/voice/qwen"],
  ["PUT", "settings/voice/qwen"],
  ...["confirm", "preview", "cancel"].map((p) => [
    "POST",
    "reading/voice/qwen/" + p,
  ]),
  ...["preview", "confirm", "result", "cancel"].map((p) => [
    "POST",
    "reading/companion/model/" + p,
  ]),
  ["POST", "home/organizer/preview"],
  ["GET", "home/organizer/latest"],
  ["GET", "home/organizer/" + id],
  ["POST", "home/organizer/" + id + "/confirm"],
  ["POST", "settings/skills/receivers/draft"],
  ["GET", "settings/skills/receivers"],
  ["POST", "settings/skills/" + id + "/delivery-draft"],
  ["GET", "skill-tasks"],
  ["DELETE", "skill-tasks/" + id],
  ["POST", "skill-tasks/" + id + "/delivery"],
  ["GET", "skill-tasks/" + id + "/delivery"],
  ["GET", "skill-tasks/" + id + "/delivery/incoming"],
  ...["GET", "POST", "DELETE"].map((method) => [
    method,
    "skill-tasks/" + id + "/delivery/incoming/" + id,
  ]),
];
describe("desktop consent paths", () => {
  it.each(routes)(
    "%s %s is explicit, not a demo or phone route",
    async (method, path) => {
      const check = (p: string, extra = "") =>
        allowed(p + path, method, new URLSearchParams(extra));
      expect(check(root)).toBe(true);
      expect(check(root, "key=abc")).toBe(false);
      expect(check("/api/v1/")).toBe(false);
      for (const destination of [
        { demo: true },
        { demo: false, development: true },
      ]) {
        const host = "localhost:39212";
        const res = await gateway(
          new Request("http://" + host + root + path, {
            method,
            headers: { host, origin: "http://" + host },
          }),
          destination,
        );
        expect(res.status).toBe(403);
        expect((await res.json()).error.code).toBe("restricted_mode");
      }
    },
  );
  it.each([
    "settings/voice/qwen/test",
    "settings/skills/receivers/install",
    "skill-tasks",
    "skill-tasks/" + id + "/queue",
    "skill-tasks/" + id + "/parts",
    "organizer/preview",
    "reading/voice/qwen",
    "reading/companion/model/dispatch",
  ])("refuses generic %s", (p) => {
    expect(allowed(root + p, "POST", new URLSearchParams())).toBe(false);
  });
  it("supports a full recording without increasing general limits", () => {
    expect(bodyLimit("reading/voice/qwen/preview", "POST")).toBe(854000);
    expect(bodyLimit("reading/voice/qwen/confirm", "POST")).toBe(8192);
    expect(deadline("reading/voice/qwen/confirm")).toBeGreaterThan(48000);
    expect(deadline("reading/companion/model/preview")).toBe(56000);
    expect(deadline("projects", "POST")).toBe(125000);
    expect(deadline("projects", "GET")).toBe(9000);
    expect(deadline("reading/projects/" + id + "/verify")).toBe(125000);
  });
  it("keeps the last words, line breaks and Unicode scalars in ordered readout segments", () => {
    const value = "一头🦊去找朋友。\n我们接着读。\n".repeat(68) + "最后一行。";
    const pieces = passages(value);
    expect(pieces.length).toBeGreaterThan(1);
    expect(pieces.join("").replace(/\s/g, "")).toBe(value.replace(/\s/g, ""));
    expect(
      pieces.every(
        (p) =>
          p.length <= 360 &&
          p === JSON.parse(JSON.stringify(p)) &&
          !/[\uD800-\uDFFF]/u.test(p),
      ),
    ).toBe(true);
    expect(pieces[0]).toContain("\n");
  });
  it("selects an explicitly installed project or public role, never a private query", () => {
    const box = { role: "orca" as const, target: "reviewer", project_id: id };
    const scope = {
      skill: "project-progress",
      version: 2,
      project: { name: "虚构项目", version: 3, id },
    };
    expect(permitted(scope, box)).toBe(true);
    expect(permitted(scope, { ...box, project_id: "b".repeat(32) })).toBe(
      false,
    );
    expect(permitted({ skill: "research-recall", version: 2 }, box)).toBe(
      false,
    );
    expect(permitted({ skill: "open-technology", version: 2 }, box)).toBe(
      false,
    );
  });
});
