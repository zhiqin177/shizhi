// @vitest-environment node
import { afterEach, expect, it, vi } from "vitest";
import {
  contextFor,
  findEvidence,
  makeInstruction,
  supportedBuiltin,
  type Builtin,
} from "@/lib/skill-builtin";

afterEach(() => {
  vi.unstubAllGlobals();
});

const key = "a".repeat(32);
const edition = "c".repeat(32);
const local: Builtin = {
  skill: "research-recall",
  title: "查证",
  description: "找本机原句",
  enabled: true,
  version: 4,
  recipient: "本机查证",
  scope: "仅本人本机资料",
  limits: "不外发",
  uses: 0,
};
const publicTask = {
  ...local,
  skill: "ai-products",
  scope: "公开资料",
  recipient: "调研",
};
const projectTask = {
  ...local,
  skill: "project-progress",
  scope: "在研项目",
  recipient: "巡查",
};
const subject = "虚构开放日";
const question = "试用时谁先收到了通知";
const project = { id: key, version: 8, name: "虚构回访" };
const topic = { subject, publicOnly: true };
const prefix = "/api/v1/desk/settings/skills/builtin/";
const cite = {
  id: key,
  version: 2,
  title: "虚构通知",
  edition_id: edition,
  project_id: null,
  start: 4,
  end: 6,
  quote: "原句",
};
const body = "原句🌱\n原句\n第二处";
const lookup = {
  schema_version: "skill.builtin.recall.v1",
  skill: local.skill,
  version: local.version,
  sent: false,
  answer: {
    schema_version: "library.ask.v1",
    status: "evidence",
    message: "可核对一处",
    queries: [question],
    items: [cite],
    truncated: false,
  },
};
function preview(item: Builtin) {
  const bound = item.skill === "project-progress";
  return {
    schema_version: "skill.builtin.preview.v1",
    skill: item.skill,
    version: item.version,
    sent: false,
    recipient: item.recipient,
    limits: item.limits,
    project_id: bound ? key : null,
    project_version: bound ? project.version : null,
    scope: bound ? item.scope + "（" + project.name + "）" : item.scope,
    subject: bound ? null : subject,
    instruction: "只核对「" + (bound ? project.name : subject) + "」。",
  };
}
function transport(...data: unknown[]) {
  const fetch = vi.fn(async (_: string, init: RequestInit) => {
    expect(init.method).toBe("POST");
    expect(init.cache).toBe("no-store");
    expect(init.credentials).toBe("same-origin");
    expect(init.redirect).toBe("error");
    if (!data.length) throw new Error("unexpected call");
    return Response.json(data.shift());
  });
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("location", { pathname: "/today" });
  return fetch;
}

it("only offers the six specified workflows and rejects unauthorized combinations before I/O", async () => {
  const f = transport();
  expect(supportedBuiltin("another-tool")).toBe(false);
  expect(supportedBuiltin(local.skill)).toBe(true);
  expect(supportedBuiltin(projectTask.skill)).toBe(true);
  for (const attempt of [
    findEvidence(publicTask, question),
    findEvidence({ ...local, enabled: false }, question),
    findEvidence(local, "a".repeat(141)),
    makeInstruction(publicTask, { ...topic, publicOnly: false }),
    makeInstruction(projectTask, topic),
    makeInstruction(local, { project }),
    makeInstruction(publicTask, { project }),
    makeInstruction({ ...publicTask, enabled: false }, topic),
    makeInstruction(projectTask, { project: { ...project, version: 0 } }),
  ])
    await expect(attempt).rejects.toMatchObject({ code: "stale" });
  expect(f).not.toHaveBeenCalled();
});

it.each(["ai-products", "open-technology", "model-evaluation", "pm-practice"])(
  "%s requires the same public topic and never submits a recipient, project or dispatch",
  async (skill) => {
    const item = { ...publicTask, skill };
    expect(supportedBuiltin(skill)).toBe(true);
    const data = preview(item);
    const f = transport(data);
    await expect(makeInstruction(item, topic)).resolves.toBe(data.instruction);
    expect(f).toHaveBeenCalledOnce();
    expect(f.mock.calls[0][0]).toBe(prefix + "preview");
    expect(JSON.parse(String(f.mock.calls[0][1].body))).toEqual({
      skill,
      version: 4,
      confirm: true,
      public_only: true,
      subject,
    });
  },
);
it("binds only the verified project id and revision", async () => {
  const data = preview(projectTask);
  const f = transport(data);
  await expect(makeInstruction(projectTask, { project })).resolves.toBe(
    data.instruction,
  );
  expect(f).toHaveBeenCalledOnce();
  expect(f.mock.calls[0][0]).toBe(prefix + "preview");
  expect(JSON.parse(String(f.mock.calls[0][1].body))).toEqual({
    skill: projectTask.skill,
    version: 4,
    confirm: true,
    project_id: key,
    project_version: 8,
  });
});
it.each([
  { project_id: edition },
  { project_version: 9 },
  { scope: "所有项目" },
  { limits: "无" },
  { recipient: "任意人" },
  { version: 5 },
  { subject },
  { sent: true },
  { skill: "open-technology" },
  { instruction: "无关项目" },
  { unknown: true },
])("rejects mismatched or wider project output %j", async (patch) => {
  transport({ ...preview(projectTask), ...patch });
  await expect(makeInstruction(projectTask, { project })).rejects.toMatchObject(
    { code: "stale" },
  );
});

it("preserves the approved question and rechecks the exact edition and second matching quote", async () => {
  const f = transport(lookup, { ...cite, body });
  const result = await findEvidence(local, " " + question + " ");
  expect(result).toEqual(lookup.answer);
  expect(f).toHaveBeenCalledOnce();
  expect(f.mock.calls[0][0]).toBe(prefix + "recall");
  expect(JSON.parse(String(f.mock.calls[0][1].body))).toEqual({
    skill: local.skill,
    version: 4,
    confirm: true,
    question,
  });
  const context = await contextFor(
    result.items[0],
    new AbortController().signal,
  );
  expect(f).toHaveBeenCalledTimes(2);
  expect(f.mock.calls[1][0]).toBe("/api/v1/desk/library/ask/reference");
  expect(JSON.parse(String(f.mock.calls[1][1].body))).toEqual(cite);
  expect(context).toEqual({ before: "原句🌱\n", after: "\n第二处" });
});
it.each([
  { skill: "project-progress" },
  { sent: true },
  { version: 5 },
  { answer: { ...lookup.answer, queries: [subject] } },
])("rejects an unexpected answer %j", async (patch) => {
  transport({ ...lookup, ...patch });
  await expect(findEvidence(local, question)).rejects.toMatchObject({
    code: "stale",
  });
});
it.each([
  { id: edition },
  { edition_id: key },
  { project_id: key },
  { title: "其他文章" },
  { version: 3 },
  { start: 0, end: 2 },
  { quote: "二三" },
  { body: "原句在别处" },
  { body: "原句\n\n新文" },
])("does not fall back when a reference changes %j", async (patch) => {
  transport({ ...cite, body, ...patch });
  await expect(
    contextFor(cite, new AbortController().signal),
  ).rejects.toMatchObject({ code: "stale" });
});
it("returns only a short window, preserving line breaks and non-BMP characters", async () => {
  const value = { ...cite, start: 501, end: 503 };
  transport({
    ...value,
    body: "🌱".repeat(500) + "\n原句\n" + "🍃".repeat(500),
  });
  await expect(
    contextFor(value, new AbortController().signal),
  ).resolves.toEqual({
    before: "🌱".repeat(127) + "\n",
    after: "\n" + "🍃".repeat(127),
  });
});
