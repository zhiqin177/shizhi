"use client";
import { type ReactNode } from "react";
import { DeskLink, useDeskQuery } from "../desk-navigation";
import { isDaily, type Source } from "@/lib/operations";
import { useReadingOption } from "@/lib/history-visibility";
import { panels, route, type Panel } from "@/lib/reading-navigation";
import { SettingsHome } from "../settings";
import style from "../reading-settings.module.css";
export { route };
export function settingsPanel(name: string | null): Panel {
  return name && Object.hasOwn(panels, name) ? (name as Panel) : "sources";
}
function SourceSummary({ list }: { list: Source[] }) {
  const showNotices = useReadingOption("reminders") === "on";
  const dailyMissing = list.reduce(
    (n, item) =>
      n + (isDaily(item.kind) ? (item.recent?.stats.missing ?? 0) : 0),
    0,
  );
  const stats = list.flatMap((item) =>
    item.recent ? [item.recent.stats] : [],
  );
  const sum = (key: keyof Omit<(typeof stats)[number], "issues">) =>
    stats.reduce((total, row) => total + row[key], 0);
  const unanswered = sum("missing") - dailyMissing;
  return (
    <section className={style.summary} aria-label="各来源最近一次收件合计">
      <header>
        <h2>最近一次收件</h2>
        <DeskLink href={route("permissions")}>查看权限管理 ›</DeskLink>
      </header>
      {stats.length ? (
        <>
          <div className="reading-stats">
            {(
              [
                ["added", "已入库"],
                ["duplicates", "重复已跳过"],
                ["missing", "待补回答"],
                ["failed", "收件失败"],
              ] as const
            ).map(([key, label]) => (
              <div key={key}>
                <strong>{key === "missing" ? unanswered : sum(key)}</strong>
                {label}
              </div>
            ))}
          </div>
          <p>
            合计 {stats.length} 个来源各自最近一次的结果。
            {dailyMissing > 0 && "日报另缺 " + dailyMissing + " 个分段。"}
            {showNotices && unanswered > 0 && "缺少回答时保留原问题和出处。"}
            {showNotices && dailyMissing > 0 && "请展开日报来源核对接收进度。"}
            {sum("failed") > 0 && "展开对应来源查看原因。"}
          </p>
        </>
      ) : (
        <p>暂无收件记录。选择来源后，可以逐项查看收件计划和结果。</p>
      )}
    </section>
  );
}

export function Settings({
  fixedPanel,
  children,
}: { fixedPanel?: Panel; children?: ReactNode } = {}) {
  const params = useDeskQuery();
  const panel = fixedPanel ?? settingsPanel(params.get("panel"));
  return (
    <SettingsHome
      start={panel}
      summary={(list) => <SourceSummary list={list} />}
    >
      {children}
    </SettingsHome>
  );
}
