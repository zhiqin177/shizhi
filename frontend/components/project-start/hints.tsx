import { useState } from "react";
import { read, sources, discoveryView } from "@/lib/operations";
import {
  filterHints,
  grantForProjects,
  recognizeGrants,
  toggleBatch,
  type ProjectHints,
} from "@/lib/project-hints";
import {
  importSelected,
  joined,
  type ImportResult,
} from "@/lib/project-import";
import { ImportReview } from "./import-review";
import { useAction, useRead } from "../use-work";
import { ReadState } from "../work";
import { AppIcon } from "../app-icon";
import base from "../first-use.module.css";
import {
  Card,
  Option,
  CheckAll,
  SearchRows,
  Side,
  Primary,
  when,
  type Controls,
  type Selection,
} from "./common";
import s from "./start.module.css";

export function Recognize({ go, connect, cancel }: Controls) {
  const [selected, set] = useState<string[]>([]);
  const active = useAction();
  const { data, error, reload } = useRead(
    "project-apps:current",
    async (signal) => {
      const grants = (await read("sources", sources, signal)).filter(
        grantForProjects,
      );
      // Discovery GET reads the existing inventory. No scan is triggered here.
      const inventory = await read("discovery", discoveryView, signal);
      return grants.map((g) => ({
        g,
        app: inventory.apps.find(
          (a) => a.key === g.app_key && a.native === g.kind,
        ),
      }));
    },
  );
  const ids = (data ?? []).map((r) => r.g.id);
  function reset() {
    active.clear();
    set([]);
    reload();
  }
  function recognize() {
    const rows =
      data?.filter((r) => selected.includes(r.g.id)).map((r) => r.g) ?? [];
    if (!rows.length || rows.length !== selected.length) return;
    void active.submit(
      () => recognizeGrants(rows),
      (hints) => go({ kind: "hints", selection: { data: hints, ids: [] } }),
    );
  }
  return (
    <Card
      title="从应用识别"
      close={cancel}
      op={active}
      recheck={reset}
      busyLabel="正在识别所选应用中的项目…"
      footer={
        <>
          <Side onClick={cancel}>取消</Side>
          {data?.length ? (
            <>
              <button className={s.link} type="button" onClick={connect}>
                添加应用
              </button>
              <Primary onClick={recognize} disabled={!selected.length}>
                识别项目
              </Primary>
            </>
          ) : (
            <Primary onClick={connect}>选择应用</Primary>
          )}
        </>
      }
    >
      {!data ? (
        <ReadState error={error} reload={reset} />
      ) : data.length ? (
        <>
          <p>
            只查本次勾选的已授权应用，读取项目名、工作位置和更新时间。不会打开项目文件或重新收录问答。
          </p>
          <CheckAll
            visible={ids}
            ids={selected}
            caption={"已选 " + selected.length + " / " + data.length}
            toggle={() => set(toggleBatch(selected, ids, 12))}
            limit={12}
            busy={active.disabled}
          />
          <div className={base.scroll}>
            {data.map(({ g, app }) => (
              <label className={base.row} key={g.id}>
                <input
                  type="checkbox"
                  checked={selected.includes(g.id)}
                  disabled={
                    active.disabled ||
                    (!selected.includes(g.id) && selected.length >= 12)
                  }
                  onChange={() => set(toggleBatch(selected, [g.id], 12))}
                />
                <span className={base.mark}>
                  <AppIcon icon={app?.icon}>
                    <i aria-hidden className={s.layers} />
                  </AppIcon>
                </span>
                <span>
                  {g.app_key === "codex" ? "Codex" : (app?.title ?? g.label)}
                </span>
              </label>
            ))}
          </div>
        </>
      ) : (
        <p>尚无可供识别的授权应用。可以先选择应用，也可以直接选工作区。</p>
      )}
      <Option
        label="选择工作区"
        detail="从包含项目的文件夹识别"
        action={() => go({ kind: "folder" })}
        disabled={active.disabled}
      />
    </Card>
  );
}

function ScopeNotes({ data }: { data: ProjectHints }) {
  const notes = data.providers.filter((p) => p.status !== "found");
  return (
    <>
      {(!!notes.length || data.partial) && (
        <div className={s.notes} role="status">
          {notes.map((p) => (
            <span key={p.source_id}>
              {p.label} ·{" "}
              {p.status === "unavailable"
                ? "暂时无法读取"
                : p.status === "partial"
                  ? "仅读取了部分记录"
                  : p.status === "empty"
                    ? "未找到项目位置"
                    : "不提供项目位置"}
            </span>
          ))}
          {!!data.omitted_count && (
            <span>
              有 {data.omitted_count}{" "}
              条未列出。可按应用分开识别或直接选择工作区。
            </span>
          )}
        </div>
      )}
    </>
  );
}

export function HintList({
  go,
  cancel,
  complete,
  selection,
}: Controls & { selection: Selection }) {
  const { data } = selection;
  const receipt = selection.collecting && (
    <p className={base.hint} role="status">
      已提交收录，可在「资料来源」查看进度。
    </p>
  );
  const active = useAction();
  const [results, showResults] = useState<ImportResult[]>();
  const [ids, set] = useState(selection.ids);
  const hasLocation = data.groups.some((g) =>
    g.items.some((i) => ids.includes(i.id) && i.evidence === "workspace"),
  );
  function join() {
    void active.submit(
      () => importSelected(data, ids),
      (rows) => {
        if (rows.every(joined)) complete();
        else showResults(rows);
      },
    );
  }
  const [now] = useState(() => Date.now());
  const [query, search] = useState("");
  const visible = filterHints(data, query);
  const shown = visible.flatMap((g) => g.items.map((i) => i.id));
  const hidden = ids.filter((id) => !shown.includes(id)).length;
  const limited = ids.length >= data.selection_limit;
  function toggle(items: string[]) {
    if (limited && items.some((i) => ids.includes(i)))
      set(ids.filter((i) => !items.includes(i)));
    else set(toggleBatch(ids, items, data.selection_limit));
  }
  if (results)
    return (
      <ImportReview data={data} initial={results} go={go} complete={complete} />
    );
  if (!data.groups.length)
    return (
      <Card
        title="没有找到项目记录"
        close={cancel}
        footer={
          <>
            <Side onClick={cancel}>以后再说</Side>
            <Primary onClick={() => go({ kind: "manual" })}>手动添加</Primary>
          </>
        }
      >
        <p>所选应用没有提供可用的项目位置。可以直接从工作区查找。</p>
        {receipt}
        <ScopeNotes data={data} />
        <Option
          label="选择工作区"
          detail="选一个上层文件夹，批量识别其中的项目。"
          action={() => go({ kind: "folder" })}
        />
      </Card>
    );
  return (
    <Card
      title="哪些项目正在做？"
      close={cancel}
      op={active}
      busyLabel="正在核对勾选项目的文件结构和源文件信息…"
      recheck={() => go({ kind: "apps" })}
      footer={
        <>
          <Side onClick={cancel}>暂时跳过</Side>
          <button
            type="button"
            className={s.link}
            onClick={() => go({ kind: "folder" })}
          >
            没找到项目
            <i className={s.arrow} aria-hidden />
          </button>
          <Primary disabled={!ids.length || active.disabled} onClick={join}>
            {ids.length && !hasLocation ? "核对位置" : "加入在研"}
            {!!ids.length && "（" + ids.length + "）"}
          </Primary>
        </>
      }
    >
      <p>
        只核对勾选项目的文件结构和源文件信息。同一文件夹只加入一次，不读代码正文，不开启定时检查。
      </p>
      {receipt}
      <ScopeNotes data={data} />
      {data.matched_count > 6 && (
        <SearchRows what="搜索项目或应用" value={query} change={search} />
      )}
      <CheckAll
        ids={ids}
        visible={shown}
        limit={data.selection_limit}
        busy={active.disabled}
        toggle={() => toggle(shown)}
      />
      <div className={s.rows} key={query} role="group" aria-label="项目线索">
        {!visible.length && <p className={base.hint}>没有匹配的项目或应用。</p>}
        {visible.map((g) => (
          <div
            key={g.items[0].id}
            className={g.items.length > 1 ? s.group : s.single}
          >
            {g.items.map((row) => {
              const checked = ids.includes(row.id);
              const suffix =
                row.label === g.name
                  ? -1
                  : row.label.lastIndexOf(" · " + row.app_label);
              return (
                <label key={row.id} className={s.row}>
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={active.disabled || (!checked && limited)}
                    onChange={() => toggle([row.id])}
                  />
                  <i className={s.folder} aria-hidden />
                  <span className={s.name}>
                    <bdi>
                      {suffix < 0 ? row.label : row.label.slice(0, suffix)}
                    </bdi>
                    {suffix >= 0 && <em> · {row.label.slice(suffix + 3)}</em>}
                    {row.evidence === "registered" && (
                      <small>应用只提供了名称，需补充位置</small>
                    )}
                  </span>
                  <small>{when(row.latest_at, now)}</small>
                </label>
              );
            })}
          </div>
        ))}
      </div>
      <div className={s.count} aria-live="polite">
        已选 <b>{ids.length}</b> 项
        {hidden > 0 && "（含筛选外 " + hidden + " 项）"}
        {data.matched_count > data.selection_limit &&
          " · 每次最多 " + data.selection_limit + " 项"}
        {!!ids.length && (
          <button
            type="button"
            disabled={active.disabled}
            onClick={() => set([])}
          >
            清空选择
          </button>
        )}
        {hasLocation && (
          <button
            type="button"
            disabled={active.disabled}
            onClick={() =>
              go({ kind: "match", selection: { ...selection, ids } })
            }
          >
            改用工作区匹配
          </button>
        )}
      </div>
    </Card>
  );
}
