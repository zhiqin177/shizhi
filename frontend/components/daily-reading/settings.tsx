import { useState, type ReactNode } from "react";
import { DeskLink, useDeskQuery } from "../desk-navigation";
import { ReaderSettings } from "../reader-settings";
import { ReadingAccess } from "../reading-access";
import { ReadingDevices } from "../reading-devices";
import { PreferenceSettings } from "../preferences";
import { SourceManager } from "../sources";
import { FormatPanel } from "../reading-settings-format";
import { isDaily, type Source } from "@/lib/operations";
import { useReadingOption } from "@/lib/history-visibility";
import style from "../reading-settings.module.css";
import { List } from "../icons";

import { panels, route, type Panel } from "@/lib/reading-navigation";
export { route };
export function settingsPanel(name: string | null): Panel {
  return name && Object.hasOwn(panels, name) ? (name as Panel) : "skills";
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
  const [mobile, set] = useState(false);
  return (
    <div className="reading-shell reading-config" data-menu={mobile}>
      <nav className="reading-nav" aria-label="设置导航">
        <div className="reading-brand">
          <DeskLink href="/today">
            <i aria-hidden className="sz-art sz-settings-back" />
            设置
          </DeskLink>
        </div>
        {(Object.keys(panels) as Panel[]).map((key) => (
          <DeskLink
            key={key}
            current={key === panel}
            href={route(key)}
            close={() => set(false)}
          >
            <i className={"sz-art sz-settings-" + key} aria-hidden />
            {panels[key]}
          </DeskLink>
        ))}
        <div className="reading-bottom">
          <DeskLink href="/today">
            <i className="sz-art sz-settings-book" aria-hidden />
            回到阅读
          </DeskLink>
        </div>
      </nav>
      <main className="reading-settings">
        <button
          aria-label="打开设置导航"
          className="reading-menu"
          aria-expanded={mobile}
          onClick={() => set(!mobile)}
        >
          <List size={22} />
          设置
        </button>
        {children ? (
          <section className="reading-settings-detail work">
            <div className="reading-actions">
              <DeskLink href={route(panel)}>← 返回{panels[panel]}</DeskLink>
            </div>
            {children}
          </section>
        ) : (
          <>
            {panel === "skills" && (
              <>
                <ReaderSettings page="技能库" />
                <div className="reading-actions">
                  <span className="rd-help">
                    启用 Skill 不会扩大资料范围或发送权限。
                  </span>
                  <DeskLink href={route("permissions")}>管理权限 ›</DeskLink>
                </div>
              </>
            )}
            {panel === "permissions" && <ReadingAccess />}
            {panel === "devices" && <ReadingDevices />}
            {panel === "preferences" && <PreferenceSettings embedded />}
            {panel === "sources" && (
              <SourceManager
                renderSummary={(list) => <SourceSummary list={list} />}
              />
            )}
            {panel === "models" && (
              <>
                <ReaderSettings page="模型偏好" />
                <div className="reading-actions">
                  <DeskLink href="/models?tab=accounts">账号与接口 ›</DeskLink>
                  <DeskLink href="/models?tab=history">近期任务 ›</DeskLink>
                </div>
              </>
            )}
            {panel === "appearance" && <FormatPanel />}
          </>
        )}
      </main>
    </div>
  );
}
