import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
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
