import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { SourceCard } from "@/components/source-card";
import { WorkspaceContext } from "@/components/use-work";
import { source, type Source } from "@/lib/operations";
import { managementAllowed } from "@/lib/management";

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

const ordinary: Source = {
  id: "d".repeat(32),
  kind: "reports",
  label: "虚构收件箱",
  location: "/example/reports",
  profile_access: null,
  project_id: null,
  version: 4,
  enabled: true,
  automatic: true,
  schedule: { mode: "interval", hours: 3 },
  next_collection_at: 1798614000000,
  last_attempt: null,
  last_success: null,
  recent: null,
};
const fixed = {
  mode: "fixed" as const,
  days: [1, 7],
  times: ["07:15", "19:45"],
};
const manual = { mode: "manual" as const };
const edit = "调整收件计划";
const save = "保存计划";
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));
const input = (name: string, value: string) =>
  fireEvent.change(screen.getByLabelText(name), { target: { value } });

function card(patch: Partial<Source> = {}, demo = false) {
  const initial = source.parse({ ...ordinary, ...patch });
  const change = vi.fn();
  const send = vi.fn<(url: string, init: RequestInit) => Promise<Response>>();
  vi.stubGlobal("fetch", send);
  render(
    <WorkspaceContext.Provider value={{ demo, deny: vi.fn() }}>
      <SourceCard initial={initial} onChange={change} />
    </WorkspaceContext.Provider>,
  );
  function reply(
    schedule: NonNullable<Source["schedule"]>,
    overrides: Partial<Source> = {},
  ) {
    const updated = {
      ...initial,
      version: 5,
      schedule,
      automatic: schedule.mode !== "manual",
      next_collection_at:
        schedule.mode === "manual" ? null : ordinary.next_collection_at,
      ...overrides,
    };
    send.mockResolvedValueOnce(Response.json(updated));
    return updated;
  }
  function check(schedule: NonNullable<Source["schedule"]>) {
    expect(send).toHaveBeenCalledTimes(1);
    const [url, init] = send.mock.calls[0];
    expect(url).toBe("/api/v1/desk/sources/" + ordinary.id);
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(String(init.body))).toEqual({
      confirm: true,
      version: 4,
      enabled: true,
      schedule,
    });
  }
  return { send, change, reply, check };
}

describe("资料来源 · 调整收件计划", () => {
  it("只保存手动计划，不触发同步，回执更新来源和下次检查状态", async () => {
    const { change, reply, check } = card();
    const updated = reply(manual);
    click(edit);
    expect(screen.getByRole("dialog", { name: "调整检查频率" })).toBeVisible();
    expect(screen.getByRole("spinbutton")).toHaveValue(3);
    expect(button(save)).toBeDisabled();
    click("手动");
    click(save);
    expect(await screen.findByText("收件计划已更新。")).toBeVisible();
    expect(screen.getByText("收件计划 · 仅手动同步")).toBeVisible();
    expect(screen.queryByText(/下次收件/)).toBeNull();
    expect(change).toHaveBeenCalledWith(updated);
    check(manual);
  });

  it.each([1, 168])("允许每 %i 小时检查，拒绝越界和小数", async (hours) => {
    const { send, reply, check } = card({ schedule: null });
    const plan = { mode: "interval" as const, hours };
    reply(plan);
    click(edit);
    expect(button(save)).toBeDisabled();
    click("固定间隔");
    for (const bad of ["", "0", "-1", "1.5", "169"]) {
      input("每隔几小时检查一次", bad);
      click(save);
      expect(screen.getByRole("alert")).toHaveTextContent("1 至 168");
    }
    expect(send).not.toHaveBeenCalled();
    input("每隔几小时检查一次", String(hours));
    click(save);
    expect(
      await screen.findByText("收件计划 · 每 " + hours + " 小时"),
    ).toBeVisible();
    check(plan);
  });

  it("周日按 7 提交，多个上海时刻按序保存，未选星期、空时间、重复时间不写入", async () => {
    const { send, reply, check } = card({ kind: "grok_daily" });
    reply(fixed);
    click(edit);
    click("每周指定时间");
    click(save);
    expect(screen.getByRole("alert")).toHaveTextContent("至少选择一天");
    click("周日");
    click("周一");
    expect(button("移除时间 1")).toBeDisabled();
    input("检查时间 1", "19:45");
    click("增加时间");
    click(save);
    expect(screen.getByRole("alert")).toHaveTextContent("补全每个检查时间");
    input("检查时间 2", "19:45");
    click(save);
    expect(screen.getByRole("alert")).toHaveTextContent("重复的时间");
    expect(send).not.toHaveBeenCalled();
    input("检查时间 2", "07:15");
    click(save);
    expect(
      await screen.findByText("收件计划 · 周一、周日 07:15、19:45（上海时间）"),
    ).toBeVisible();
    check(fixed);
    click(edit);
    expect(button("周日")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("检查时间 1")).toHaveValue("07:15");
    expect(button(save)).toBeDisabled();
  });

  it("限制为八个时刻，取消编辑保留原计划", () => {
    const { send } = card({ schedule: fixed });
    click(edit);
    click("移除时间 1");
    expect(screen.getByLabelText("检查时间 1")).toHaveValue("19:45");
    for (let n = 1; n < 8; n++) click("增加时间");
    expect(button("增加时间")).toBeDisabled();
    expect(screen.getAllByLabelText(/^检查时间 /)).toHaveLength(8);
    click("取消");
    expect(screen.queryByRole("dialog")).toBeNull();
    click(edit);
    expect(screen.getAllByLabelText(/^检查时间 /)).toHaveLength(2);
    expect(screen.getByLabelText("检查时间 1")).toHaveValue("07:15");
    expect(send).not.toHaveBeenCalled();
  });

  it("更大的历史计划不会截断或静默覆盖", () => {
    const { send } = card({
      schedule: {
        ...fixed,
        times: Array.from({ length: 9 }, (_, i) => "0" + i + ":00"),
      },
    });
    click(edit);
    expect(screen.getByText(/原计划有 9 个时刻/)).toBeVisible();
    expect(button(save)).toBeDisabled();
    click("取消");
    expect(screen.getByText(/08:00（上海时间）/)).toBeVisible();
    expect(send).not.toHaveBeenCalled();
  });

  it.each([
    { version: 4 },
    { id: "a".repeat(32) },
    { schedule: { mode: "interval" as const, hours: 6 } },
    { enabled: false, automatic: false, next_collection_at: null },
    { profile_access: "granted" as const },
    { app_key: "different" },
    { location: "/example/other" },
  ])("回执与提交不符时不宣告成功，也不自动重发 %o", async (patch) => {
    const { send, reply, change } = card();
    reply(fixed, patch);
    click(edit);
    click("每周指定时间");
    click("周日");
    click("周一");
    input("检查时间 1", "07:15");
    click("增加时间");
    input("检查时间 2", "19:45");
    click(save);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "请先核对当前记录",
    );
    expect(button(save)).toBeDisabled();
    click("取消");
    expect(button(edit)).toBeDisabled();
    expect(screen.queryByText("收件计划已更新。")).toBeNull();
    expect(change).not.toHaveBeenCalled();
    expect(send).toHaveBeenCalledTimes(1);
  });

  it.each([
    { profile_access: "granted" as const },
    { profile_access: undefined },
    {
      profile_access: "revoked" as const,
      enabled: false,
      automatic: false,
      next_collection_at: null,
      schedule: null,
    },
    { enabled: false, automatic: false, next_collection_at: null },
  ])(
    "单独授权、授权不明、已撤销、暂停来源均不提供写入入口 %o",
    (patch: Partial<Source>) => {
      const { send } = card(patch);
      expect(screen.queryByRole("button", { name: edit })).toBeNull();
      if (patch.enabled === false && !patch.profile_access)
        expect(screen.getByText("恢复读取后可调整计划。")).toBeVisible();
      expect(send).not.toHaveBeenCalled();
    },
  );

  it("旧来源没有明确时间表时保留手动状态，不覆盖默认开关", () => {
    const { send } = card({
      automatic: false,
      schedule: null,
      next_collection_at: null,
    });
    click(edit);
    expect(button("手动")).toHaveAttribute("aria-pressed", "true");
    expect(button(save)).toBeDisabled();
    click("取消");
    expect(send).not.toHaveBeenCalled();
  });

  it("超过一周的既有间隔保持原值，取消不改写", () => {
    const { send } = card({ schedule: { mode: "interval", hours: 720 } });
    click(edit);
    expect(screen.getByRole("spinbutton")).toHaveValue(720);
    expect(screen.getByText(/原计划每 720 小时/)).toBeVisible();
    click(save);
    expect(screen.getByRole("alert")).toHaveTextContent("1 至 168");
    click("取消");
    expect(screen.getByText("收件计划 · 每 720 小时")).toBeVisible();
    expect(send).not.toHaveBeenCalled();
  });

  it("请求失败且结果不明时保留原计划，禁止直接重试", async () => {
    const { send, change } = card();
    send.mockRejectedValueOnce(new TypeError("offline"));
    click(edit);
    click("手动");
    click(save);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "请先核对当前记录",
    );
    expect(button(save)).toBeDisabled();
    click("取消");
    expect(screen.getByText("收件计划 · 每 3 小时")).toBeVisible();
    expect(button(edit)).toBeDisabled();
    expect(send).toHaveBeenCalledTimes(1);
    expect(change).not.toHaveBeenCalled();
  });

  it("同步进行中不提供编辑入口，不会因保存计划打断当前任务", () => {
    const { send } = card({
      recent: {
        id: "e".repeat(32),
        source_id: ordinary.id,
        state: "running",
        created_at: 1,
        started_at: 2,
        finished_at: null,
        message: "",
        reason: "",
        stats: {
          checked: 0,
          added: 0,
          updated: 0,
          duplicates: 0,
          filtered: 0,
          missing: 0,
          removed: 0,
          ignored: 0,
          failed: 0,
          issues: [],
        },
      },
    });
    expect(screen.queryByRole("button", { name: edit })).toBeNull();
    expect(screen.getByText("同步结束后可调整计划。")).toBeVisible();
    expect(send).not.toHaveBeenCalled();
  });

  it("演示不修改计划，现有网关仍拒绝应用计划写入", () => {
    const { send } = card({}, true);
    expect(screen.queryByRole("button", { name: edit })).toBeNull();
    expect(
      managementAllowed(
        "sources/" + ordinary.id,
        "PATCH",
        new URLSearchParams(),
      ),
    ).toBe(true);
    expect(
      managementAllowed(
        "discovery/profiles/" + ordinary.id + "/schedule",
        "PUT",
        new URLSearchParams(),
      ),
    ).toBe(false);
    expect(send).not.toHaveBeenCalled();
  });
});
