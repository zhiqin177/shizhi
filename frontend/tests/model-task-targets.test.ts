// @vitest-environment node
import { expect, it } from "vitest";
import {
  afterSkillLaunch,
  authorSkill,
  isSkillLaunch,
  manageModels,
  modelGroups,
  modelUsage,
  type ModelPreference,
} from "@/lib/model-task-targets";

type Key = ModelPreference["selected"];
function option(key: Key, selectable = false) {
  return { key, selectable, label: key, model: key, reason: "原因 " + key };
}
function task(
  task: ModelPreference["task"],
  selected: Key,
  locked: Key[],
): ModelPreference {
  return {
    task,
    version: 12,
    selected,
    recommended: "local",
    title: "虚构任务",
    needs_confirmation: locked.includes(selected),
    options: [
      option("local", true),
      ...locked.map((key) => option(key)),
      option("off", true),
    ],
  };
}

it.each([
  ["vision", ["chatgpt", "deepseek", "api"]],
  ["retrieval", ["embedding"]],
  ["rerank", ["deepseek"]],
] as const)(
  "groups unavailable %s choices without altering authority, reason or identity",
  (key, blocked) => {
    const model = task(key, "local", [...blocked]);
    const before = structuredClone(model);
    const { visible, unavailable } = modelGroups(model);
    expect(visible.map((item) => item.key)).toEqual(["local", "off"]);
    expect(unavailable.map((item) => item.key)).toEqual(blocked);
    expect(unavailable.every((item) => !item.selectable && item.reason)).toBe(
      true,
    );
    expect(new Set([...visible, ...unavailable])).toEqual(
      new Set(model.options),
    );
    expect(model).toEqual(before);
    for (const selected of blocked) {
      const prior = task(key, selected, [...blocked]);
      const result = modelGroups(prior);
      expect(result.visible.find((item) => item.key === selected)).toEqual(
        option(selected),
      );
      expect(result.unavailable.some((item) => item.key === selected)).toBe(
        false,
      );
      expect(prior.needs_confirmation).toBe(true);
    }
  },
);

it("keeps disabled configuration controls and conditional local capabilities visible", () => {
  const text = modelGroups(task("text", "off", ["api"]));
  expect(text.visible.map((item) => item.key)).toEqual(["local", "api", "off"]);
  expect(text.visible[1].selectable).toBe(false);
  const picture = modelGroups(task("vision", "local", ["ocr", "api"]));
  expect(picture.visible.map((item) => item.key)).toEqual([
    "local",
    "ocr",
    "off",
  ]);
  const permitted = task("rerank", "local", []);
  permitted.options.push(option("deepseek", true));
  expect(modelGroups(permitted).visible).toEqual(permitted.options);
  expect(modelUsage.text).toContain("预置虚构样例");
  expect(modelUsage.vision).toContain("图片不会外发");
  expect(modelUsage.retrieval).toContain("本人资料范围");
  expect(modelUsage.rerank).toContain("不会把问题发给模型");
});

const url = (target: string) => new URL(target, "https://reader.example");
it("routes to existing account controls and opens an empty request without an operation", () => {
  expect(manageModels).toBe("/models?tab=accounts");
  expect(authorSkill).toBe(
    "/today?view=settings&panel=skills&action=skill-assist",
  );
  expect(isSkillLaunch(url(authorSkill).searchParams)).toBe(true);
  expect(afterSkillLaunch(url(authorSkill))).toBe(
    "/today?view=settings&panel=skills",
  );
});
it("consumes only the matching launch intent once and keeps a return URL, repeated filters, project and hash intact", () => {
  const tail =
    "&return=%2Ftoday%3Faction%3Dkeep&foo=1&foo=2&title=two%20words&project=test#entry-7";
  const input = url(authorSkill + tail);
  const clean = afterSkillLaunch(input);
  expect(clean).toBe("/today?view=settings&panel=skills" + tail);
  expect(afterSkillLaunch(url(clean!))).toBeNull();
  expect(isSkillLaunch(input.searchParams)).toBe(true);
});
it.each([
  "/projects?action=new",
  "/sources?action=source&project=sample",
  "/library?action=import",
  "/today?view=settings&panel=models&action=skill-assist",
  "/today?view=settings&panel=skills&action=confirm",
  "/today?view=settings&panel=skills",
  "/other?view=settings&panel=skills&action=skill-assist",
  authorSkill + "&action=other",
  authorSkill + "&view=unrelated",
  authorSkill + "&panel=devices",
])("leaves unrelated or ambiguous routes untouched %s", (target) => {
  expect(afterSkillLaunch(url(target))).toBeNull();
});
