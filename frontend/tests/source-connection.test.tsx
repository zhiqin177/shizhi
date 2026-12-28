import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SourceCard } from "@/components/source-card";
import { source } from "@/lib/operations";
import { noon } from "./samples";

afterEach(cleanup);

const example = {
  id: "a".repeat(32),
  kind: "orca",
  label: "Orca 本机历史",
  location: "",
  project_id: null,
  version: 2,
  enabled: true,
  automatic: true,
  last_attempt: noon,
  last_success: null,
  collected: { total: 2400, answered: 810 },
  recent: {
    id: "b".repeat(32),
    source_id: "a".repeat(32),
    state: "partial",
    created_at: noon,
    started_at: noon,
    finished_at: noon,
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
      issues: ["unknown_pair"],
    },
    reason: "unknown_pair",
    message: "核对本机索引",
  },
};

describe("本机来源的收录数和增量检查", () => {
  it("缺少回答不等于未接通，当前增量为零仍展示已有问题", () => {
    render(<SourceCard initial={source.parse(example)} />);
    expect(screen.getByText("2,400 个问题 · 810 个有回答")).toBeVisible();
    expect(screen.getByText("上次检查")).toBeVisible();
    expect(screen.getByText("部分缺答")).toBeVisible();
    expect(screen.getByText(/只保留问题/)).toBeVisible();
    expect(screen.queryByText("上次成功")).toBeNull();
  });
  it("暂停不抹掉本机的日报数，保留关闭状态", () => {
    render(
      <SourceCard
        initial={source.parse({
          ...example,
          kind: "grok_daily",
          enabled: false,
          automatic: false,
          collected: { total: 3, answered: 0 },
          recent: null,
        })}
      />,
    );
    expect(screen.getByText("已收录 3 份日报")).toBeVisible();
    expect(screen.getByText("已暂停")).toBeVisible();
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });
  it("不能将其他错误降为部分缺答", () => {
    const recent = {
      ...example.recent,
      stats: {
        ...example.recent.stats,
        failed: 1,
        issues: ["unknown_pair", "incompatible"],
      },
    };
    render(<SourceCard initial={source.parse({ ...example, recent })} />);
    expect(screen.getByText("有缺口")).toBeVisible();
    expect(screen.getByText("核对本机索引")).toBeVisible();
    expect(screen.queryByText("部分缺答")).toBeNull();
  });
  it("保留旧格式，拒绝回答比问题多的无效数字", () => {
    expect(source.safeParse({ ...example, collected: undefined }).success).toBe(
      true,
    );
    expect(
      source.safeParse({ ...example, collected: { total: 3, answered: 4 } })
        .success,
    ).toBe(false);
  });
});

const reports = {
  ...example,
  kind: "reports",
  label: "虚构收件箱",
  app_key: null,
  collected: null,
  recent: null,
  profile_access: "granted",
  schedule: { mode: "fixed", days: [2, 5], times: ["09:15", "18:30"] },
  next_collection_at: noon,
};

function openCard(value: object) {
  render(<SourceCard initial={source.parse(value)} />);
  fireEvent.click(screen.getByRole("button", { name: /虚构收件箱/ }));
}

describe("独立授权来源与收件计划", () => {
  it("单独授权只能明确撤销，取消后不写入，确认时只提交所选来源版本", async () => {
    const request = vi
      .fn<(url: string, init: RequestInit) => Promise<Response>>()
      .mockResolvedValue(
        Response.json({
          ...reports,
          enabled: false,
          automatic: false,
          version: 3,
          profile_access: "revoked",
          schedule: null,
          next_collection_at: null,
        }),
      );
    vi.stubGlobal("fetch", request);
    const confirm = vi
      .spyOn(window, "confirm")
      .mockReturnValueOnce(false)
      .mockReturnValueOnce(true);
    openCard(reports);
    expect(screen.getByText(/周二、周五.*09:15、18:30/)).toBeVisible();
    expect(screen.getByText(/下次收件/)).toBeVisible();
    expect(screen.queryByText(/每 5 分钟|暂停读取|改为手动同步/)).toBeNull();
    expect(screen.getByRole("button", { name: "立即同步" })).toBeEnabled();
    const button = screen.getByRole("button", { name: "撤销读取授权" });
    fireEvent.click(button);
    expect(confirm).toHaveBeenCalledWith(
      expect.stringContaining("无法在此页恢复"),
    );
    expect(request).not.toHaveBeenCalled();
    fireEvent.click(button);
    expect(await screen.findByText("授权已撤销")).toBeVisible();
    expect(request).toHaveBeenCalledTimes(1);
    const [path, init] = request.mock.calls[0];
    expect(path).toBe("/api/v1/desk/sources/" + reports.id);
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(String(init.body))).toEqual({
      version: 2,
      enabled: false,
      automatic: false,
      confirm: true,
    });
    expect(
      screen.queryByText(/恢复读取|开启自动同步|撤销读取授权|下次收件/),
    ).toBeNull();
    expect(screen.getByRole("button", { name: "立即同步" })).toBeDisabled();
  });

  it("暂停收件仍显示授权和当前频率，不允许恢复或改变计划", () => {
    const request = vi.fn();
    vi.stubGlobal("fetch", request);
    openCard({
      ...reports,
      enabled: false,
      automatic: false,
      next_collection_at: null,
      schedule: { mode: "interval", hours: 7 },
    });
    expect(screen.getByText(/已授权，收件已暂停/)).toBeVisible();
    expect(screen.getByText(/每 7 小时/)).toBeVisible();
    expect(screen.getByRole("button", { name: "撤销读取授权" })).toBeEnabled();
    expect(
      screen.queryByText(/下次收件|恢复读取|开启自动同步|每 5 分钟/),
    ).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "立即同步" }));
    expect(request).not.toHaveBeenCalled();
  });

  it("旧接口无法区分已单独授权的自定计划时不误撤销", () => {
    openCard({ ...reports, profile_access: undefined });
    expect(screen.getByText(/无法确认授权方式/)).toBeVisible();
    expect(screen.queryByText(/暂停读取|改为手动同步|撤销读取授权/)).toBeNull();
  });

  it("普通来源暂停后按原定时计划恢复", async () => {
    const ordinary = { ...reports, profile_access: null };
    const request = vi
      .fn<(url: string, init: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(
        Response.json({
          ...ordinary,
          enabled: false,
          automatic: false,
          version: 3,
          next_collection_at: null,
        }),
      )
      .mockResolvedValueOnce(Response.json({ ...ordinary, version: 4 }));
    vi.stubGlobal("fetch", request);
    openCard(ordinary);
    fireEvent.click(screen.getByRole("button", { name: "暂停读取" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "按原计划恢复读取" }),
    );
    expect(
      await screen.findByRole("button", { name: "暂停读取" }),
    ).toBeEnabled();
    expect(
      request.mock.calls.map(([, init]) => JSON.parse(String(init.body))),
    ).toEqual([
      { version: 2, enabled: false, automatic: false, confirm: true },
      { version: 3, enabled: true, automatic: true, confirm: true },
    ]);
    expect(screen.queryByText(/每 5 分钟/)).toBeNull();
  });

  it("撤销回执未解除授权时要求重读，不报成功或重复提交", async () => {
    const request = vi.fn().mockResolvedValue(
      Response.json({
        ...reports,
        enabled: false,
        automatic: false,
        version: 3,
        next_collection_at: null,
      }),
    );
    vi.stubGlobal("fetch", request);
    vi.spyOn(window, "confirm").mockReturnValue(true);
    openCard(reports);
    const revoke = screen.getByRole("button", { name: "撤销读取授权" });
    fireEvent.click(revoke);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "请先核对当前记录",
    );
    expect(screen.queryByText("授权已撤销")).toBeNull();
    expect(revoke).toBeDisabled();
    fireEvent.click(revoke);
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("旧格式普通来源仍能改手动、暂停和恢复，不新增授权", async () => {
    const ordinary = {
      ...reports,
      profile_access: undefined,
      schedule: undefined,
      next_collection_at: undefined,
    };
    const request = vi
      .fn<(url: string, init: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(
        Response.json({ ...ordinary, automatic: false, version: 3 }),
      )
      .mockResolvedValueOnce(
        Response.json({
          ...ordinary,
          automatic: false,
          enabled: false,
          version: 4,
        }),
      )
      .mockResolvedValueOnce(
        Response.json({ ...ordinary, automatic: false, version: 5 }),
      );
    vi.stubGlobal("fetch", request);
    openCard(ordinary);
    expect(screen.getByText(/每 5 分钟/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "改为手动同步" }));
    expect(
      await screen.findByRole("button", { name: "开启自动同步" }),
    ).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "暂停读取" }));
    fireEvent.click(await screen.findByRole("button", { name: "恢复读取" }));
    expect(
      await screen.findByRole("button", { name: "暂停读取" }),
    ).toBeEnabled();
    expect(
      request.mock.calls.map(([, init]) => JSON.parse(String(init.body))),
    ).toEqual([
      { version: 2, enabled: true, automatic: false, confirm: true },
      { version: 3, enabled: false, automatic: false, confirm: true },
      { version: 4, enabled: true, automatic: false, confirm: true },
    ]);
  });

  it("拒绝不合法的授权状态、星期、时刻、间隔及下次收件时间", () => {
    for (const patch of [
      { profile_access: "other" },
      { profile_access: "revoked" },
      { schedule: { ...reports.schedule, days: [0] } },
      { schedule: { ...reports.schedule, days: [1, 1] } },
      { schedule: { ...reports.schedule, times: ["19:80"] } },
      { schedule: { ...reports.schedule, times: ["12:00", "12:00"] } },
      { schedule: { mode: "interval", hours: 0 } },
      { schedule: { mode: "interval", hours: 10000 } },
      { next_collection_at: -1 },
    ])
      expect(source.safeParse({ ...reports, ...patch }).success).toBe(false);
  });
});
