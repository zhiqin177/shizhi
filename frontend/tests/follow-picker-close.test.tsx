import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { FollowPicker } from "@/components/daily-reading/follow-picker";
import type { Summary } from "@/lib/project-reading";
import { plan } from "./ops-samples";

const candidate: Summary = {
  ...plan,
  name: "海岛观察",
  intro: "整理近岸观察记录。",
  intro_version: 3,
  pending: 0,
  state: "candidate",
  recorded_status: null,
  stage: "样本校对",
  due: "2027-01-09",
  following: false,
  bucket: null,
};
const active: Summary = {
  ...candidate,
  following: true,
  state: "active",
  version: candidate.version + 1,
};
const other: Summary = {
  ...active,
  id: "2".repeat(32),
  name: "山间手记",
  due: null,
  recorded_status: "settled",
};
const path = "/api/v1/desk/reading/projects";
const timeline = path + "/" + candidate.id + "/timeline";
const decision = path + "/" + candidate.id + "/decision";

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
afterEach(cleanup);

function page(project: Summary) {
  return {
    schema_version: "reading.timeline.v1",
    project,
    scope_versions: { progress: "a".repeat(64), due: "b".repeat(64) },
    events: [],
    changes: [],
    next_before: null,
  };
}

const list = (...projects: Summary[]) => ({
  schema_version: "reading.projects.v1",
  projects,
  today: "2026-12-27",
});

function setup(routes: Record<string, unknown>) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({
      url,
      method: init.method!,
      body: init.body ? JSON.parse(String(init.body)) : null,
    });
    if (!Object.hasOwn(routes, url)) throw new Error("Unexpected URL");
    const response = routes[url];
    return response instanceof Response ? response : Response.json(response);
  });
  const onChange = vi.fn();
  render(<FollowPicker onChange={onChange} />);
  const trigger = button("选择跟进");
  expect(calls).toHaveLength(0);
  trigger.focus();
  fireEvent.click(trigger);
  return { calls, onChange, trigger };
}

const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));

describe("reading portfolio follow picker", () => {
  it("lists existing and candidate projects and returns to the same row without a write", async () => {
    const { calls, onChange, trigger } = setup({
      [path]: list(other, candidate),
    });
    await screen.findByText(candidate.name);
    expect(screen.getByText("已跟进")).toBeVisible();
    expect(screen.getByText("候选")).toBeVisible();
    expect(screen.getByText("管理候选项目 ›")).toHaveAttribute(
      "href",
      "/projects?state=candidate",
    );
    const body = screen.getByRole("region");
    body.scrollTop = 130;
    click("跟进项目");
    expect(screen.queryByText(other.name)).toBeNull();
    expect(
      screen.getByRole("dialog", { name: "跟进这个项目？" }),
    ).toHaveTextContent("样本校对");
    expect(screen.getByText("截止日 2027 年 1 月 9 日")).toHaveAttribute(
      "datetime",
      candidate.due,
    );
    expect(button("返回")).toHaveFocus();
    body.scrollTop = 0;
    click("返回");
    expect(button("跟进项目")).toHaveFocus();
    expect(body.scrollTop).toBe(130);
    click("完成");
    expect(trigger).toHaveFocus();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls).toEqual([{ url: path, method: "GET", body: null }]);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("uses only the selected versioned follow action, blocks duplicate confirmation and shows the receipt", async () => {
    const { calls, onChange } = setup({
      [path]: list(candidate, other),
      [timeline]: page(candidate),
      [decision]: page(active),
    });
    await screen.findByText(candidate.name);
    click("跟进项目");
    expect(calls).toHaveLength(1);
    const confirm = button("确认跟进");
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    expect(await screen.findByRole("status")).toHaveTextContent("已加入今日");
    const row = screen.getByText(candidate.name).closest("li")!;
    expect(within(row).getByRole("button", { name: "取消跟进" })).toHaveFocus();
    expect(row).toHaveTextContent(candidate.stage);
    expect(row).toHaveTextContent("2027 年 1 月 9 日");
    expect(screen.getAllByText("已跟进")).toHaveLength(2);
    expect(calls).toEqual([
      { url: path, method: "GET", body: null },
      { url: timeline, method: "POST", body: { limit: 20 } },
      {
        url: decision,
        method: "POST",
        body: {
          action: "follow",
          following: true,
          version: candidate.version,
          confirm: true,
        },
      },
    ]);
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("warns before pausing sources and never reopens a finished project on resume", async () => {
    const finished: Summary = {
      ...active,
      state: "completed",
      recorded_status: "finished",
    };
    const paused: Summary = {
      ...finished,
      state: "paused",
      following: false,
      version: 6,
    };
    const routes = {
      [path]: list(finished),
      [timeline]: page(finished),
      [decision]: page(paused),
    };
    const { calls, onChange } = setup(routes);
    await screen.findByText(candidate.name);
    click("取消跟进");
    expect(screen.getByText(/停用关联的进度来源/)).toBeVisible();
    expect(calls).toHaveLength(1);
    click("确认停止跟进");
    await screen.findByText("已暂停");
    routes[timeline] = page(paused);
    routes[decision] = page({ ...finished, version: 7 });
    click("恢复跟进");
    expect(screen.getByText(/不恢复提醒/)).toBeVisible();
    click("确认跟进");
    expect(await screen.findByRole("status")).toHaveTextContent("完成状态保留");
    expect(onChange).toHaveBeenCalledTimes(2);
    expect(calls.filter((c) => c.url === decision).map((c) => c.body)).toEqual([
      { action: "follow", following: false, version: 5, confirm: true },
      { action: "follow", following: true, version: 6, confirm: true },
    ]);
  });

  it.each([
    { version: candidate.version + 1 },
    { intro_version: candidate.intro_version + 1 },
    { stage: "其他阶段" },
    { due: "2027-02-28" },
    { id: other.id },
  ])("does not submit against a changed timeline %o", async (change) => {
    const { calls, onChange } = setup({
      [path]: list(candidate),
      [timeline]: page({ ...candidate, ...change }),
    });
    await screen.findByText(candidate.name);
    click("跟进项目");
    click("确认跟进");
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(button("确认跟进")).toBeDisabled();
    click("重新读取");
    await screen.findByText("候选");
    expect(calls.map((c) => c.url)).toEqual([path, timeline, path]);
    expect(onChange).not.toHaveBeenCalled();
  });

  it.each([
    page({ ...active, due: null }),
    page({ ...active, recorded_status: "finished", state: "completed" }),
    page({ ...active, next_step: "错误改写" }),
    Response.json(
      { error: { code: "stale_version", message: "hidden diagnostic" } },
      { status: 409 },
    ),
  ])("rejects conflicting receipts without retrying", async (response) => {
    const { calls, onChange } = setup({
      [path]: list(candidate),
      [timeline]: page(candidate),
      [decision]: response,
    });
    await screen.findByText(candidate.name);
    click("跟进项目");
    click("确认跟进");
    const warning = await screen.findByRole("alert");
    expect(warning).not.toHaveTextContent("hidden diagnostic");
    expect(button("确认跟进")).toBeDisabled();
    click("返回");
    await screen.findByText("候选");
    expect(calls.map((c) => c.url)).toEqual([path, timeline, decision, path]);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("reconciles a lost response with a fresh read, never a second write", async () => {
    const routes = {
      [path]: list(candidate),
      [timeline]: page(candidate),
      [decision]: new Response("", { status: 503 }),
    };
    const { calls, onChange } = setup(routes);
    await screen.findByText(candidate.name);
    click("跟进项目");
    click("确认跟进");
    expect(await screen.findByRole("alert")).toHaveTextContent("不会重复提交");
    expect(button("重新读取")).toHaveFocus();
    expect(onChange).not.toHaveBeenCalled();
    routes[path] = list(active);
    click("重新读取");
    await screen.findByText("已跟进");
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(calls.map((c) => c.url)).toEqual([path, timeline, decision, path]);
  });

  it("cancels a pending preflight on navigation before the write", async () => {
    const { calls } = setup({
      [path]: list(candidate),
      [timeline]: page(candidate),
    });
    await screen.findByText(candidate.name);
    click("跟进项目");
    click("确认跟进");
    cleanup();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(calls.map((c) => c.url)).toEqual([path, timeline]);
  });

  it("retains the management link on read failure and on an empty portfolio", async () => {
    const routes: Record<string, unknown> = { [path]: {} };
    const { calls } = setup(routes);
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.getByRole("link")).toHaveAttribute(
      "href",
      "/projects?state=candidate",
    );
    routes[path] = list();
    click("重新读取");
    expect(await screen.findByText(/暂无项目/)).toBeVisible();
    expect(screen.queryByText("跟进项目")).toBeNull();
    expect(calls.map((c) => c.url)).toEqual([path, path]);
  });
});
