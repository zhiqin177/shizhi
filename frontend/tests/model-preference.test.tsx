import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ModelsPage } from "@/components/models";
import { allowed } from "@/lib/gateway";
import { cfg } from "./ops-samples";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(location.search),
}));

afterEach(() => {
  cleanup();
  history.replaceState({}, "", "/");
  vi.unstubAllGlobals();
});

const local = {
  key: "local",
  label: "本机摘录",
  model: "本机摘录",
  selectable: true,
  reason: "只在本机摘录",
};
const subscription = {
  ...local,
  key: "chatgpt",
  label: "ChatGPT 订阅",
  model: cfg.chatgpt_model,
  reason: "使用前核实登录和额度",
};
const api = {
  ...local,
  key: "api",
  label: "自填兼容接口",
  model: cfg.model,
};
const text = {
  task: "text",
  title: "文本整理",
  version: 2,
  selected: "chatgpt",
  recommended: "local",
  needs_confirmation: false,
  options: [local, subscription, api],
};
const catalog = {
  schema_version: "model.choices.v1",
  advisory_only: true,
  items: [text],
};

function show(preferences: unknown, settings = cfg, demo = false) {
  const paths: string[] = [];
  const responses: Record<string, unknown> = {
    workspace: { demonstration: demo },
    "desk/settings": settings,
    "desk/materials": [],
    "desk/jobs": { jobs: [] },
    "desk/settings/models": preferences,
  };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.slice("/api/v1/".length);
    paths.push(init.method + " " + path);
    if (!allowed(url, init.method || "GET", new URLSearchParams()))
      throw Error("unexpected route");
    if (init.method !== "GET" || !(path in responses))
      throw Error("unexpected request");
    return Response.json(await responses[path]);
  });
  render(<ModelsPage />);
  return paths;
}
const method = () => screen.getByRole("combobox", { name: "本次处理方式" });

describe("材料摘要参考已保存的文本整理偏好", () => {
  it("waits for a click, changes only the target, and keeps preview separate", async () => {
    const paths = show(catalog);
    const pick = await screen.findByRole("button", {
      name: "本次选用 ChatGPT",
    });
    expect(method()).toHaveValue("local");
    expect(screen.getByText(/ChatGPT 订阅/)).toBeVisible();
    expect(paths).toContain("GET desk/settings/models");
    const before = paths.slice();
    fireEvent.click(pick);
    expect(method()).toHaveValue("chatgpt");
    expect(screen.getByRole("button", { name: "核对发送内容" })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "公开资讯" }));
    expect(screen.getByRole("button", { name: "核对发送内容" })).toBeEnabled();
    expect(screen.getByText(/下一步先预览/)).toBeVisible();
    fireEvent.change(method(), { target: { value: "local" } });
    expect(method()).toHaveValue("local");
    expect(paths).toEqual(before);
    expect(paths.every((p) => p.startsWith("GET "))).toBe(true);
  });

  it("never replaces a manual selection when the preference arrives late", async () => {
    const pending = Promise.withResolvers<typeof catalog>();
    const paths = show(pending.promise);
    await screen.findByText(/正在读取文本整理偏好/);
    fireEvent.change(method(), { target: { value: "deepseek" } });
    pending.resolve(catalog);
    await screen.findByRole("button", { name: "本次选用 ChatGPT" });
    expect(method()).toHaveValue("deepseek");
    expect(paths.every((p) => p.startsWith("GET "))).toBe(true);
  });

  it.each([
    [api, "自填 API"],
    [
      {
        ...local,
        key: "deepseek",
        label: "DeepSeek Harness",
        model: cfg.deepseek_model,
      },
      "DeepSeek",
    ],
  ] as const)(
    "keeps a metered preference manual and subject to confirmation for %s",
    async (option, label) => {
      const paths = show(
        {
          ...catalog,
          items: [{ ...text, selected: option.key, options: [option] }],
        },
        { ...cfg, metered_allowed: true },
      );
      const pick = await screen.findByRole("button", {
        name: "本次选用 " + label,
      });
      expect(method()).toHaveValue("local");
      fireEvent.click(pick);
      expect(method()).toHaveValue(option.key);
      expect(screen.getByText("按量，逐次确认")).toBeVisible();
      expect(paths.every((p) => p.startsWith("GET "))).toBe(true);
    },
  );

  it("allows manually returning to the local preference without a write", async () => {
    const paths = show({ ...catalog, items: [{ ...text, selected: "local" }] });
    await screen.findByText(/文本整理偏好.*本机摘录/);
    fireEvent.change(method(), { target: { value: "deepseek" } });
    fireEvent.click(screen.getByRole("button", { name: "本次选用本机摘录" }));
    expect(method()).toHaveValue("local");
    expect(paths.every((p) => p.startsWith("GET "))).toBe(true);
  });

  it.each([
    [
      "changed",
      { ...catalog, items: [{ ...text, needs_confirmation: true }] },
      /重新确认/,
    ],
    [
      "disabled",
      {
        ...catalog,
        items: [{ ...text, options: [{ ...subscription, selectable: false }] }],
      },
      /暂不可用/,
    ],
    [
      "unmapped",
      { ...catalog, items: [{ ...text, task: "rerank" }] },
      /未能核对/,
    ],
    [
      "unsupported",
      {
        ...catalog,
        items: [
          { ...text, selected: "ocr", options: [{ ...local, key: "ocr" }] },
        ],
      },
      /暂不可用/,
    ],
    ["ambiguous", { ...catalog, items: [text, text] }, /未能核对/],
    [
      "missing",
      { ...catalog, items: [{ ...text, options: [local] }] },
      /未能核对/,
    ],
    [
      "no preference",
      { ...catalog, items: [{ ...text, selected: "off" }] },
      /未设置文本整理偏好/,
    ],
    ["invalid contract", { ...catalog, advisory_only: false }, /未能核对/],
    [
      "metered",
      { ...catalog, items: [{ ...text, selected: "api" }] },
      /按量未授权/,
    ],
  ] as const)(
    "skips %s without blocking manual selection",
    async (_, data, notice) => {
      const paths = show(data);
      expect(await screen.findByText(notice)).toBeVisible();
      expect(method()).toHaveValue("local");
      expect(screen.queryByRole("button", { name: /本次选用/ })).toBeNull();
      fireEvent.change(method(), { target: { value: "chatgpt" } });
      expect(method()).toHaveValue("chatgpt");
      expect(paths.every((p) => p.startsWith("GET "))).toBe(true);
    },
  );

  it("does not transfer a preference to a different configured API model", async () => {
    show(
      { ...catalog, items: [{ ...text, selected: "api" }] },
      {
        ...cfg,
        model: "another-sample",
        metered_allowed: true,
      },
    );
    expect(await screen.findByText(/重新确认/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /本次选用/ })).toBeNull();
    expect(method()).toHaveValue("local");
  });

  it.each([
    ["/models", true, "选择材料"],
    ["/models?tab=accounts", false, "连接测试"],
    ["/models?tab=history", false, "最近的任务"],
  ] as const)(
    "keeps %s outside the preference shortcut when demo=%s",
    async (url, demo, title) => {
      history.replaceState({}, "", url);
      const paths = show(catalog, cfg, demo);
      await screen.findByText(title);
      expect(paths).not.toContain("GET desk/settings/models");
      expect(screen.queryByRole("button", { name: /本次选用/ })).toBeNull();
      if (demo) expect(screen.queryByRole("combobox")).toBeNull();
    },
  );
});
