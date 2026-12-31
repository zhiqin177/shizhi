import { useState } from "react";
import { hm, iso, stamp } from "@/lib/calendar";
import type { Review } from "@/lib/project-index";
import {
  eligible,
  filterChoices,
  type Choice,
  type ChoiceRoot,
  type Filter,
} from "@/lib/project-choices";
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

function sourceTime(time: number | null) {
  if (time === null) return "时间未知";
  return (
    iso(time) +
    " " +
    hm(time) +
    ":" +
    String(new Date(time).getUTCSeconds()).padStart(2, "0")
  );
}

export function DirectoryView({
  root,
  pendingOnly,
  batch,
  locked,
  match,
  change,
  review,
  enter,
}: {
  root: ChoiceRoot;
  pendingOnly: boolean;
  batch: (ids: string[]) => void;
  locked: boolean;
  match: Match;
  enter: Enter;
  change: (kind: "refresh" | "schedule" | "revoke") => void;
  review: (row: Choice, choice: Review) => void;
}) {
  const [revoking, revoke] = useState(false);
  const [filter, setFilter] = useState<Filter>(pendingOnly ? "pending" : "all");
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(20);
  const [selected, setSelected] = useState(new Set<string>());
  const [confirming, setConfirming] = useState(false);
  const { rows, visible, available, picked, hidden, individual } =
    filterChoices(root, filter, query, limit, selected);
  const selecting = picked.length > 0;
  const frozen = locked || revoking || confirming;
  function reset() {
    setSelected(new Set());
    setLimit(20);
  }
  function toggle(id: string) {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  }
  return (
    <section className={styles.section}>
      <div className={styles.top}>
        <h3>
          {root.name} <small>{root.entries.length} 项</small>
        </h3>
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
          <details className={styles.more}>
            <summary>检查与授权</summary>
            <div className="work-actions">
              <button
                type="button"
                className="text-link"
                disabled={locked || selecting}
                onClick={() => change("refresh")}
              >
                立即检查
              </button>
              <button
                type="button"
                className="text-link"
                disabled={locked || selecting}
                onClick={() => change("schedule")}
              >
                {root.automatic ? "改为手动检查" : "开启每 30 分钟检查"}
              </button>
              <button
                type="button"
                className="text-link"
                disabled={locked || selecting}
                onClick={() => revoke(true)}
              >
                撤销授权
              </button>
            </div>
          </details>
        )}
      </div>
      <div className={styles.filters}>
        <label className="work-field">
          查找项目或所在位置
          <input
            type="search"
            disabled={frozen}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              reset();
            }}
            placeholder="输入项目名或位置名"
          />
        </label>
        <label className="work-field">
          核对状态
          <select
            disabled={frozen}
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value as typeof filter);
              reset();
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
        最近修改的项目排在前面，时间未知的排在最后。加入候选不会自动跟进。
      </p>
      {!!(available.length + individual) && (
        <div className={styles.selection}>
          <div className="work-actions">
            <label className="work-check">
              <input
                type="checkbox"
                disabled={frozen || !available.length}
                checked={
                  !!available.length && picked.length === available.length
                }
                ref={(el) => {
                  if (el)
                    el.indeterminate =
                      picked.length > 0 && picked.length < available.length;
                }}
                onChange={(e) =>
                  setSelected(
                    new Set(
                      e.target.checked ? available.map((row) => row.id) : [],
                    ),
                  )
                }
              />
              {available.length && picked.length === available.length
                ? "取消全选"
                : "全选"}{" "}
              {available.length} 项
            </label>
            {selecting && (
              <button
                type="button"
                className="work-button"
                disabled={frozen}
                onClick={() => setConfirming(true)}
              >
                核对所选 {picked.length} 项
              </button>
            )}
          </div>
          <p className="work-meta" role="status">
            匹配 {rows.length} 项，已显示 {visible.length} 项，选中{" "}
            {picked.length} 项 ·{" "}
            {picked.reduce((n, r) => n + r.source_count, 0)} 个源文件
            {hidden > 0 && "（含尚未展开的 " + hidden + " 项）"}
            {individual > 0 && " · " + individual + " 项需单独核对"}
          </p>
          {selecting && !confirming && (
            <small>可逐项取消勾选，更改筛选条件会清空选择。</small>
          )}
          {confirming && (
            <div className={styles.confirm}>
              <strong>将以下 {picked.length} 个项目加入候选？</strong>
              <ul
                className={styles.summary}
                tabIndex={0}
                aria-label="待加入的全部候选"
              >
                {picked.map((row) => (
                  <li key={row.id}>
                    {row.name} · {row.parent_name} · {row.source_count} 个源文件
                    · {sourceTime(row.latest_at)}
                  </li>
                ))}
              </ul>
              <p>仅加入候选，不开启跟进，不写入进度。核对失败时整批取消。</p>
              <div className="work-actions">
                <button
                  type="button"
                  className="outline-action"
                  disabled={locked}
                  onClick={() => setConfirming(false)}
                >
                  返回修改
                </button>
                <button
                  type="button"
                  className="work-button"
                  disabled={locked}
                  onClick={() => batch(picked.map((row) => row.id))}
                >
                  确认加入 {picked.length} 个候选
                </button>
              </div>
            </div>
          )}
        </div>
      )}
      {!rows.length && (
        <p className="quiet">
          {root.entries.length
            ? "没有符合条件的记录。"
            : "没有找到项目。可检查授权范围或稍后再试。"}
        </p>
      )}
      <div className={styles.rows} key={query + ":" + filter}>
        {visible.map((row) => (
          <CandidateRow
            key={row.id + ":" + root.version}
            row={row}
            match={match}
            enter={enter}
            selected={selected.has(row.id)}
            toggle={eligible(root, row) ? () => toggle(row.id) : undefined}
            freezeSelection={frozen}
            locked={frozen || selecting}
            stale={!!root.issue}
            submit={(choice) => review(row, choice)}
          />
        ))}
        {rows.length > limit && (
          <button
            className="text-link"
            type="button"
            disabled={frozen}
            onClick={() => setLimit(limit + 20)}
          >
            继续查看（还剩 {rows.length - limit} 项）
          </button>
        )}
      </div>
    </section>
  );
}

function CandidateRow({
  row,
  selected,
  toggle,
  freezeSelection,
  match,
  submit,
  enter,
  locked,
  stale,
}: {
  row: Choice;
  selected: boolean;
  toggle?: () => void;
  freezeSelection: boolean;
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
        {toggle ? (
          <label className="work-check">
            <input
              type="checkbox"
              checked={selected}
              onChange={toggle}
              disabled={freezeSelection}
              aria-label={
                "选择「" + row.parent_name + "」中的「" + row.name + "」"
              }
            />
            <span className={styles.name}>
              <strong>{row.name}</strong>
              <small>
                {row.parent_name} · {row.source_count} 个源文件
              </small>
            </span>
          </label>
        ) : (
          <strong>{row.name}</strong>
        )}
        {toggle ? (
          <span className={styles.when}>{sourceTime(row.latest_at)}</span>
        ) : (
          <>
            <span className={"work-badge " + (weak ? "warm" : "plain")}>
              {weak ? "弱证据" : "强证据"}
            </span>
            <span className="work-meta">{states[row.state]}</span>
          </>
        )}
      </header>
      <details className={styles.more} open={!toggle}>
        <summary>{toggle ? "查看依据或单项处理" : "单独核对"}</summary>
        <div className="work-meta">
          <span>位置 · {row.parent_name}</span>
          <span>{row.source_count} 个源文件</span>
          <span>最近源码修改 · {sourceTime(row.latest_at)}</span>
        </div>
        <div className="work-meta">
          {row.signals.join(" · ") || "暂无其他依据"}
        </div>
        {row.batch_block === "similar" && !separate && (
          <p className={styles.warn}>
            另有同名或源码结构相近的文件夹，请单独核对。
          </p>
        )}
        {row.batch_block === "overlap" && (
          <p className={styles.warn}>授权范围重叠，请单独核对。</p>
        )}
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
      </details>
    </article>
  );
}
