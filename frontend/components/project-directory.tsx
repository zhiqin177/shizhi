import { useState } from "react";
import { stamp } from "@/lib/calendar";
import type { Candidate, Directory, Review } from "@/lib/project-index";
import { statusLabels, type Summary } from "@/lib/project-reading";
import styles from "./project-discovery.module.css";

type Enter = (id: string) => void;
const states = {
  pending: "待核对",
  linked: "已关联",
  ignored: "已忽略",
  missing: "未找到",
};
type Match = { projects: Map<string, Summary>; available: Summary[] };

export function DirectoryView({
  root,
  locked,
  match,
  change,
  review,
  enter,
}: {
  root: Directory;
  locked: boolean;
  match: Match;
  enter: Enter;
  change: (kind: "refresh" | "schedule" | "revoke") => void;
  review: (row: Candidate, choice: Review) => void;
}) {
  const [revoking, revoke] = useState(false);
  const [filter, setFilter] = useState<keyof typeof states | "all">("all");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(20);
  const rows = root.entries.filter(
    (row) =>
      (filter === "all" || row.state === filter) &&
      row.name.toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <section className={styles.section}>
      <div>
        <h3>{root.name}</h3>
        <div className="work-meta">
          {root.automatic ? "每 30 分钟检查" : "手动检查"} · 上次检查{" "}
          {stamp(root.checked_at)}
        </div>
        {root.overlap && (
          <p className="work-meta">重复目录下的项目只在原授权位置显示。</p>
        )}
        {root.issue && (
          <p role="alert" className={styles.warn}>
            {root.issue} 以下为上次保留的结果，请重新检查。
          </p>
        )}
        {revoking ? (
          <div className="work-aside">
            <strong>撤销「{root.name}」的目录授权？</strong>
            <p>
              将停止访问，清除授权路径与扫描记录。已有项目和用于去重的不可逆目录标识会保留，磁盘文件不变。
            </p>
            <div className="work-actions">
              <button
                type="button"
                className="outline-action"
                disabled={locked}
                onClick={() => revoke(false)}
              >
                保留授权
              </button>
              <button
                type="button"
                className="work-button danger"
                disabled={locked}
                onClick={() => change("revoke")}
              >
                确认撤销授权
              </button>
            </div>
          </div>
        ) : (
          <div className="work-actions">
            <button
              type="button"
              className="text-link"
              disabled={locked}
              onClick={() => change("refresh")}
            >
              立即检查
            </button>
            <button
              type="button"
              className="text-link"
              disabled={locked}
              onClick={() => change("schedule")}
            >
              {root.automatic ? "改为手动检查" : "开启每 30 分钟检查"}
            </button>
            <button
              type="button"
              className="text-link"
              disabled={locked}
              onClick={() => revoke(true)}
            >
              撤销授权
            </button>
          </div>
        )}
      </div>
      <div className={styles.filters}>
        <label className="work-field">
          按名称查找
          <input
            type="search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setLimit(20);
            }}
            placeholder="项目文件夹名称"
          />
        </label>
        <label className="work-field">
          核对状态
          <select
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value as typeof filter);
              setLimit(20);
            }}
          >
            <option value="all">全部（{root.entries.length}）</option>
            {(Object.keys(states) as (keyof typeof states)[]).map((s) => (
              <option key={s} value={s}>
                {states[s]}（{root.entries.filter((e) => e.state === s).length}
                ）
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="quiet">
        源码修改时间只用于识别项目。跟进、本人状态和进度都要在项目详情中分别确认。
      </p>
      {!rows.length && (
        <p className="quiet">
          {root.entries.length
            ? "没有符合条件的记录。"
            : "没有找到项目。可检查授权范围或稍后再试。"}
        </p>
      )}
      {rows.slice(0, limit).map((row) => (
        <CandidateRow
          key={row.id + ":" + root.version}
          row={row}
          match={match}
          enter={enter}
          locked={locked || revoking}
          stale={!!root.issue}
          submit={(choice) => review(row, choice)}
        />
      ))}
      {rows.length > limit && (
        <button
          className="text-link"
          type="button"
          onClick={() => setLimit(limit + 20)}
        >
          继续查看（还剩 {rows.length - limit} 项）
        </button>
      )}
    </section>
  );
}

function CandidateRow({
  row,
  match,
  submit,
  enter,
  locked,
  stale,
}: {
  row: Candidate;
  match: Match;
  locked: boolean;
  stale: boolean;
  enter: Enter;
  submit: (choice: Review) => void;
}) {
  const [mode, select] = useState<"add" | "bind">();
  const [projectId, setProject] = useState("");
  const [weakConfirmed, checkWeak] = useState(false);
  const weak = row.strength === "weak";
  const separate = row.possible_ids.length > 0;
  const project = projectId
    ? match.available.find((p) => p.id === projectId)
    : undefined;
  const linked = row.project_id && match.projects.get(row.project_id);
  const disabled = locked || stale;
  const hints = row.possible_ids
    .map((id) => match.projects.get(id)?.name)
    .filter(Boolean);
  const options = (possible: boolean) =>
    match.available
      .filter((p) => row.possible_ids.includes(p.id) === possible)
      .map((p) => (
        <option key={p.id} value={p.id}>
          {p.name} · {p.following ? "已跟进" : "未跟进"} ·{" "}
          {p.recorded_status
            ? statusLabels[p.recorded_status]
            : "本人状态待确认"}{" "}
          · {stamp(p.updated_at)}
        </option>
      ));
  return (
    <article className={styles.candidate}>
      <header className="work-line">
        <strong>{row.name}</strong>
        <span className={"work-badge " + (weak ? "warm" : "plain")}>
          {weak ? "弱证据" : "强证据"}
        </span>
        <span className="work-meta">{states[row.state]}</span>
      </header>
      <div>{row.signals.join(" · ") || "暂无其他依据"}</div>
      <div className="work-meta">
        {row.source_count} 个源文件 · 最近源码修改{" "}
        {row.latest_at === null ? "未知" : stamp(row.latest_at)}
      </div>
      {row.state === "missing" && (
        <p className="quiet">本次未找到该文件夹，原记录保留。</p>
      )}
      {row.project_id && (
        <button
          type="button"
          className="text-link"
          disabled={locked}
          onClick={() => enter(row.project_id!)}
        >
          打开项目{linked ? "「" + linked.name + "」" : ""} ›
        </button>
      )}
      {row.state === "ignored" && (
        <button
          type="button"
          className="text-link"
          disabled={disabled}
          onClick={() => submit({ action: "restore" })}
        >
          恢复到待核对
        </button>
      )}
      {row.state === "pending" && (
        <>
          {separate && (
            <p className={styles.warn}>
              同名或疑似副本{hints.length ? " · " + hints.join("、") : ""}
              。名称或结构相近只作提示，请核对原项目，不会自动关联。
            </p>
          )}
          {!mode ? (
            <div className="work-actions">
              {!!match.available.length && (
                <button
                  type="button"
                  className="outline-action"
                  disabled={disabled}
                  onClick={() => select("bind")}
                >
                  关联已有项目
                </button>
              )}
              <button
                type="button"
                className="outline-action"
                disabled={disabled}
                onClick={() => select("add")}
              >
                添加为候选
              </button>
              <button
                type="button"
                className="text-link"
                disabled={disabled}
                onClick={() => submit({ action: "ignore" })}
              >
                忽略
              </button>
            </div>
          ) : (
            <div className={styles.confirm}>
              {mode === "bind" ? (
                <>
                  <label className="work-field">
                    将「{row.name}」关联到
                    <select
                      disabled={disabled}
                      value={projectId}
                      onChange={(e) => setProject(e.target.value)}
                    >
                      <option value="">请核对后选择已有项目</option>
                      {separate && (
                        <optgroup label="同名或疑似副本">
                          {options(true)}
                        </optgroup>
                      )}
                      <optgroup label="其他未关联项目">
                        {options(false)}
                      </optgroup>
                    </select>
                  </label>
                  {project && (
                    <div>
                      <strong>{project.name}</strong>
                      {project.intro && <p>{project.intro}</p>}
                      <p className="quiet">
                        核验并关联此文件夹，沿用原项目的跟进、状态和进度。
                      </p>
                    </div>
                  )}
                </>
              ) : (
                <p>将「{row.name}」作为单独的已核验候选加入，暂不跟进。</p>
              )}
              {weak && (
                <label className="work-check">
                  <input
                    type="checkbox"
                    checked={weakConfirmed}
                    disabled={disabled}
                    onChange={(e) => checkWeak(e.target.checked)}
                  />
                  <span>证据较弱，我已核对这是该项目自己的源码。</span>
                </label>
              )}
              <div className="work-actions">
                <button
                  type="button"
                  className="outline-action"
                  disabled={locked}
                  onClick={() => {
                    select(undefined);
                    checkWeak(false);
                    setProject("");
                  }}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="work-button"
                  disabled={
                    disabled ||
                    (weak && !weakConfirmed) ||
                    (mode === "bind" && !project)
                  }
                  onClick={() => {
                    if (mode === "add")
                      submit({ action: "add", separate, weakConfirmed });
                    else if (project)
                      submit({ action: "bind", project, weakConfirmed });
                  }}
                >
                  {mode === "bind"
                    ? "确认关联原项目"
                    : separate
                      ? "仍作为独立项目添加"
                      : "确认添加候选"}
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </article>
  );
}
