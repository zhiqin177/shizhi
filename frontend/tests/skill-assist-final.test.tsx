import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { SkillEditor } from "@/components/reading-settings-skill";

const skill = {
  skill: "research-recall",
  title: "虚构查证",
  description: "只读查证",
  recipient: "本机查证",
  scope: "已授权本机资料",
  limits: "不外发",
  enabled: true,
  version: 5,
  uses: 0,
};
const other = { ...skill, skill: "pm-practice", title: "虚构方法", version: 9 };
const brief = "按主题整理公开的虚构案例";
const proposal = {
  source: "assistant",
  notice: "请核对后另行保存。",
  draft: {
    skill: skill.skill,
    name: "案例复核",
    description: brief,
    question: "哪些主题重复出现？",
    constraints: "只列公开的项目",
    report_format: "按主题列出出处。",
  },
  saved: false,
  sent: false,
};
const path = "/api/v1/desk/settings/skills/assist";
const consent = "同意本机助写";
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));
const change = (value: string) =>
  fireEvent.change(screen.getByLabelText("想让拾知做什么？"), {
    target: { value },
  });

beforeAll(() => {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
  }
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function open(
  response: unknown = proposal,
  available = true,
  builtin = [skill, other],
) {
  const traffic: { path: string; method?: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
    traffic.push({
      path,
      method: init.method,
      body: JSON.parse(String(init.body)),
    });
    return response instanceof Response
      ? response
      : Response.json(await response);
  });
  render(
    <SkillEditor
      index={{
        schema_version: "skill.library.v1",
        assistant_available: available,
        builtin,
        items: [],
        total: 0,
        offset: 0,
      }}
      close={vi.fn()}
      refresh={vi.fn()}
    />,
  );
  click(/辅助编写/);
  return traffic;
}

it("keeps unavailable and paused assistance inert", () => {
  const requests = open(proposal, false);
  change(brief);
  expect(screen.queryByRole("button", { name: consent })).toBeNull();
  expect(screen.getByText(/只使用本机模板/)).toBeVisible();
  expect(button("生成本机草稿")).toBeEnabled();
  expect(requests).toEqual([]);
});

it("checks the selected category before a single explicit request and requires manual saving", async () => {
  const requests = open(
    { ...proposal, draft: { ...proposal.draft, skill: other.skill } },
    true,
    [{ ...skill, enabled: false }, other],
  );
  const category = screen.getByRole("combobox");
  fireEvent.change(category, { target: { value: skill.skill } });
  change(brief);
  expect(screen.queryByRole("button", { name: consent })).toBeNull();
  expect(button("生成本机草稿")).toBeDisabled();
  fireEvent.change(category, { target: { value: other.skill } });
  for (const text of [" ", "https://example.test/", "甲".repeat(201)]) {
    change(text);
    expect(button(consent)).toBeDisabled();
  }
  change(" " + brief + " ");
  expect(requests).toEqual([]);
  click(consent);
  expect(button(consent)).toBeDisabled();
  expect(button("生成本机草稿")).toBeDisabled();
  expect(await screen.findByLabelText("名称")).toHaveValue(proposal.draft.name);
  expect(screen.getByText(/请核对后另行保存/)).toBeVisible();
  expect(screen.queryByText(/未调用模型/)).toBeNull();
  fireEvent.change(screen.getByLabelText("名称"), {
    target: { value: "编辑后的名称" },
  });
  click("检查内容");
  expect(screen.getByText("编辑后的名称")).toBeVisible();
  expect(button("保存到 Skill 库")).toBeEnabled();
  expect(requests).toEqual([
    {
      path,
      method: "POST",
      body: {
        skill: other.skill,
        skill_version: other.version,
        brief,
        mode: "assistant",
        confirm: true,
      },
    },
  ]);
});

it("keeps a direct template request separate even when assistance is available", async () => {
  const requests = open({ ...proposal, source: "template" });
  change(brief);
  click("生成本机草稿");
  expect(await screen.findByText(/已使用本机模板.*未调用模型/)).toBeVisible();
  expect(requests).toEqual([
    {
      path,
      method: "POST",
      body: { skill: skill.skill, mode: "template", brief, confirm: true },
    },
  ]);
});

it("opens the replacement dialog in the same render as the fallback notice", async () => {
  const notice = "虚构回退结果已核实。";
  const requests = open({ ...proposal, source: "template", notice });
  change(brief);
  const opened: boolean[] = [];
  const observer = new MutationObserver(() => {
    const result = screen.queryByText(notice);
    if (result) opened.push(result.closest("dialog")?.open === true);
  });
  observer.observe(document.body, { childList: true, subtree: true });
  try {
    click(consent);
    await screen.findByText(notice);
    expect(opened.length).toBeGreaterThan(0);
    expect(opened.every(Boolean)).toBe(true);
    expect(requests).toHaveLength(1);
  } finally {
    observer.disconnect();
  }
});

it("reports a server fallback without retrying or claiming that no model ran", async () => {
  const notice = "本次助写未能完成，已改用本机模板。";
  const requests = open({ ...proposal, source: "template", notice });
  change(brief);
  click(consent);
  expect(await screen.findByText(notice)).toBeVisible();
  expect(screen.getByRole("heading", { name: "修改本机草稿" })).toBeVisible();
  expect(screen.queryByText(/未调用模型/)).toBeNull();
  expect(requests).toHaveLength(1);
});

it.each([
  ["unrequested assistant", proposal, "生成本机草稿"],
  [
    "wrong category",
    { ...proposal, draft: { ...proposal.draft, skill: other.skill } },
    consent,
  ],
  ["unsupported source", { ...proposal, source: "external" }, consent],
  ["auto-saved", { ...proposal, saved: true }, consent],
  ["dispatched", { ...proposal, sent: true }, consent],
  [
    "unsafe proposal",
    {
      ...proposal,
      draft: { ...proposal.draft, question: "https://example.test/" },
    },
    consent,
  ],
  [
    "unexpected grant",
    { ...proposal, draft: { ...proposal.draft, enabled: true } },
    consent,
  ],
  [
    "revoked",
    Response.json({ error: { code: "skill_inactive" } }, { status: 409 }),
    consent,
  ],
] as const)(
  "discards %s and keeps the original input",
  async (_description, reply, request) => {
    const requests = open(reply);
    change(brief);
    click(request);
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.getByLabelText("想让拾知做什么？")).toHaveValue(brief);
    expect(screen.queryByLabelText("名称")).toBeNull();
    expect(requests).toHaveLength(1);
  },
);
