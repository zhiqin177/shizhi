"use client";
import { useState, type ReactNode } from "react";
import { route } from "@/lib/reading-navigation";
import {
  discoveryView,
  read,
  sources,
  picked,
  write,
  type ScanLocation,
  type Source,
  type DiscoveryView,
  type Candidate,
} from "@/lib/operations";
import {
  collectOnce,
  skipIntro,
  scanApps,
  inventory,
  places,
  toggleMatches,
  scopeFor,
  type Receipt,
  type Choice,
  type FileChoice,
} from "@/lib/first-use";
import { AppIcon } from "./app-icon";
import { Modal } from "./dialog";
import { ActionError, ReadState } from "./work";
import { useAction, useRead } from "./use-work";
import {
  CaretRight,
  FileText,
  FolderOpen,
  Stack,
  MagnifyingGlass,
} from "./icons";
import { ImportResults, type Destination } from "./first-use-results";
import s from "./first-use.module.css";

type Props = {
  close: () => void;
  open: (destination: Destination) => void;
  projects: () => void;
};
type Step = "welcome" | "apps" | "imports" | "review" | "manual" | "file";
type Origin = "welcome" | "apps" | "imports";
type Pick = { app: string; mode: FileChoice["mode"]; location: string };

export function FirstUse(props: Props) {
  const [manualStart, startManual] = useState(false);
  const state = useRead("first-use:inventory", async (signal) => {
    const view = await read("discovery", discoveryView, signal);
    // Source metadata only. Existing and paused grants still count when a
    // person with an empty news feed reopens setup while scanning is off.
    const grants = await read("sources", sources, signal);
    return { view, grants };
  });
  if (!state.data)
    return (
      <Modal title="核对资料来源" variant={s.card} onClose={props.close}>
        <ReadState error={state.error} reload={state.reload} />
        <button className={s.text} type="button" onClick={props.close}>
          稍后再试
        </button>
      </Modal>
    );
  return (
    <Flow
      {...props}
      initial={state.data.view}
      grants={state.data.grants}
      manualStart={manualStart}
      reload={(manual = false) => {
        startManual(manual);
        state.reload();
      }}
    />
  );
}

function AppMark({ app }: { app: Candidate }) {
  return (
    <span className={s.mark} aria-hidden>
      <AppIcon icon={app.icon}>
        <Stack size={19} />
      </AppIcon>
    </span>
  );
}

function FileOption({ app, choose }: { app: Candidate; choose: () => void }) {
  return (
    <button className={s.option} onClick={choose} type="button">
      <AppMark app={app} />
      <span>{app.title}</span>
      <small>选择文件</small>
      <CaretRight aria-hidden />
    </button>
  );
}

function Flow({
  initial,
  grants,
  close,
  open,
  projects,
  reload,
  manualStart,
}: Props & {
  initial: DiscoveryView;
  grants: Source[];
  reload: (manual?: boolean) => void;
  manualStart: boolean;
}) {
  const [view, saveView] = useState(initial);
  const [step, show] = useState<Step>(
    manualStart
      ? "manual"
      : initial.scan_enabled && initial.scanned_at
        ? "apps"
        : "welcome",
  );
  const [locations, change] = useState<ScanLocation[]>(
    initial.scan_locations.length
      ? initial.scan_locations
      : places.map((p) => p.key),
  );
  const [chosen, select] = useState<string[]>([]);
  const [query, search] = useState("");
  const [origin, remember] = useState<Origin>(
    initial.scan_enabled ? "apps" : "welcome",
  );
  const [file, selectFile] = useState<Pick>();
  const [beforeFile, rememberFile] = useState<"manual" | "imports">("manual");
  const [receipts, track] = useState<Receipt[]>();
  const action = useAction();
  const { available, visible, files, imports, existing, large } = inventory(
    view,
    grants,
    query,
  );
  const selected = available.filter((a) => chosen.includes(a.key));
  const reviewing = step === "review";
  const importing =
    step === "imports" ||
    (step === "apps" && !available.length && files.length > 0);
  const list = reviewing ? selected : visible;
  const count = visible.filter((a) => chosen.includes(a.key)).length;
  const all = !!count && count === visible.length;
  const back: Origin =
    step === "imports" ? "imports" : step === "welcome" ? "welcome" : "apps";

  function go(next: Step) {
    if (action.disabled) return;
    action.clear();
    show(next);
  }
  function dismiss(done: () => void) {
    if (action.busy) return;
    if (action.blocked) {
      close();
      return;
    }
    void action.submit(() => skipIntro(view), done);
  }
  function cancel() {
    if (action.busy) return;
    if (action.blocked) {
      close();
      return;
    }
    if (step === "file") go(beforeFile);
    else if (step === "manual") go(origin);
    else if (reviewing || step === "imports") go("apps");
    else dismiss(close);
  }
  function startScan() {
    if (!locations.length) return;
    void action.submit(
      () => scanApps(view, locations),
      (next) => {
        select([]);
        search("");
        saveView(next);
        show("apps");
      },
    );
  }
  function submit(choices: Choice[]) {
    if (!choices.length) return;
    void action.submit(() => collectOnce(view, choices), track);
  }
  function manual() {
    remember(back);
    go("manual");
  }
  function pick(mode: FileChoice["mode"], app = "other") {
    void action.submit(
      () => write("sources/pick", picked, "POST", { kind: mode }),
      ({ location }) => {
        if (step !== "file")
          rememberFile(step === "manual" ? "manual" : "imports");
        selectFile({ mode, app, location });
        show("file");
      },
    );
  }
  if (receipts)
    return (
      <ImportResults
        rows={receipts}
        close={close}
        open={open}
        manual={() => reload(true)}
      />
    );
  function card(title: string, children: ReactNode, actions: ReactNode) {
    return (
      <Modal key={step} title={title} variant={s.card} onClose={cancel}>
        {children}
        <ActionError error={action.error} recheck={() => reload()} />
        <footer className={s.actions}>
          {action.disabled ? (
            action.busy ? (
              <span role="status">正在处理，请稍候…</span>
            ) : (
              <>
                <button type="button" className={s.text} onClick={close}>
                  关闭
                </button>
                <a className={s.primary} href={route("sources")}>
                  核对资料来源
                </a>
              </>
            )
          ) : (
            actions
          )}
        </footer>
      </Modal>
    );
  }
  const skip = (
    <button className={s.text} type="button" onClick={() => dismiss(close)}>
      暂时跳过
    </button>
  );
  const add = (
    <button className={s.secondary} type="button" onClick={manual}>
      手动添加
    </button>
  );
  const backButton = (
    <button type="button" className={s.text} onClick={cancel}>
      返回
    </button>
  );
  if (step === "welcome")
    return card(
      view.scan_enabled ? "调整查找位置" : "允许拾知查找本机 AI 应用吗？",
      <>
        <p>只识别应用名称和图标。读取聊天或文件前，会再请你确认。</p>
        <div className={s.places} role="group" aria-label="查找位置">
          {places.map(({ key, title }, i) => (
            <label key={key}>
              <input
                type="checkbox"
                data-initial={i === 0 ? "" : undefined}
                checked={locations.includes(key)}
                disabled={action.disabled}
                onChange={() =>
                  change(
                    locations.includes(key)
                      ? locations.filter((k) => k !== key)
                      : [...locations, key],
                  )
                }
              />
              {title}
            </label>
          ))}
        </div>
        <p className={s.hint}>
          {locations.length
            ? "开启后，每次启动时检查勾选的位置。可在「资料来源」关闭。"
            : "请至少选择一个位置，或手动添加资料。"}
        </p>
      </>,
      <>
        {skip}
        {add}
        <button
          className={s.primary}
          type="button"
          onClick={startScan}
          disabled={!locations.length}
        >
          {view.scan_enabled ? "重新扫描" : "允许扫描"}
        </button>
      </>,
    );

  if (step === "manual")
    return card(
      "手动添加",
      <>
        <p>不必先查找应用。选择后，还会请你确认读取范围。</p>
        <div className={s.options}>
          {(
            [
              [
                "选择文件",
                "只导入选中的对话或报告。",
                FileText,
                () => pick("ai_file"),
              ],
              [
                "选择专用文件夹",
                "只检查第一层，不打开子文件夹。",
                FolderOpen,
                () => pick("ai_folder"),
              ],
              [
                "选择项目工作区",
                "选择上层文件夹，再勾选要整理的项目。",
                Stack,
                () => dismiss(projects),
              ],
            ] as const
          ).map(([name, description, Icon, select]) => (
            <button
              key={name}
              type="button"
              className={s.option}
              disabled={action.disabled}
              onClick={select}
            >
              <Icon size={21} aria-hidden />
              <span>
                {name}
                <small>{description}</small>
              </span>
              <CaretRight aria-hidden />
            </button>
          ))}
        </div>
      </>,
      backButton,
    );

  if (step === "file" && file) {
    const folder = file.mode === "ai_folder";
    const source = view.apps.find((a) => a.key === file.app);
    const name = folder ? "专用文件夹" : "导出文件";
    return card(
      folder ? "读取这个专用文件夹吗？" : "收录这个文件吗？",
      <>
        <p>
          {folder
            ? "只读取第一层支持的文件，不打开子文件夹。"
            : "只读取所选文件，不检查同目录的其他文件。"}
        </p>
        <div className={s.file}>
          <strong>{source?.title || name}</strong>
          <bdi>{file.location}</bdi>
        </div>
        <p>导出对话只收研究问答。文档按全文收录，请先移除私人信息。</p>
        <p className={s.hint}>确认后保留来源，不自动同步。</p>
      </>,
      <>
        {backButton}
        <button
          type="button"
          className={s.secondary}
          onClick={() => pick(file.mode, file.app)}
        >
          重新选择
        </button>
        <button
          type="button"
          className={s.primary}
          onClick={() =>
            submit([
              { ...file, ...(file.app === "other" && { name: "手动添加" }) },
            ])
          }
        >
          确认收录一次
        </button>
      </>,
    );
  }

  if (!available.length && !files.length && !reviewing)
    return card(
      view.partial
        ? "查找结果不完整"
        : existing
          ? "已发现的应用都已添加"
          : "未发现可用的本机应用",
      <>
        <p>
          {view.partial
            ? "部分位置不可用，或结果已达上限。请核对位置后重试。"
            : existing
              ? "已暂停的来源不会自行恢复，可在资料来源中单独管理。"
              : "这里只检查已选位置。也可以导入浏览器或其他应用导出的对话和报告。"}
        </p>
        <button
          className={s.text}
          type="button"
          onClick={() => go("welcome")}
          disabled={action.disabled}
        >
          调整查找位置
        </button>
      </>,
      <>
        {skip}
        {add}
        <button className={s.primary} type="button" onClick={startScan}>
          重新扫描
        </button>
      </>,
    );

  return card(
    reviewing
      ? "核对已选应用"
      : !available.length
        ? "选择要导入的文件"
        : "选择要收录的应用" +
          (large ? " · 共 " + view.apps.length + " 个" : ""),
    <>
      {reviewing ? (
        <p>
          已选 {selected.length} 个应用。只读取下列范围，保留来源，不自动同步。
        </p>
      ) : (
        !large && (
          <p>
            {importing
              ? "这些应用需要你提供导出文件。"
              : "勾选后显示读取范围。确认后保留来源，不自动同步。"}
          </p>
        )
      )}
      {view.partial && !reviewing && (
        <div className={s.notice} role="status">
          查找结果可能不完整。
          <button
            type="button"
            disabled={action.disabled}
            onClick={() => go("welcome")}
          >
            调整位置
          </button>
          <button type="button" onClick={startScan} disabled={action.disabled}>
            重新扫描
          </button>
        </div>
      )}
      {!reviewing && large && (
        <>
          <label className={s.search}>
            <MagnifyingGlass size={17} aria-hidden />
            <input
              data-initial
              type="search"
              aria-label="搜索应用"
              value={query}
              maxLength={64}
              placeholder="搜索应用"
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <div className={s.tabs} role="group" aria-label="筛选应用">
            {!!available.length && (
              <button
                type="button"
                aria-pressed={!importing}
                onClick={() => go("apps")}
              >
                可直接收录 {visible.length}
              </button>
            )}
            {!!files.length && (
              <button
                type="button"
                aria-pressed={importing}
                onClick={() => go("imports")}
              >
                需导入文件 {imports.length}
              </button>
            )}
            {!!available.length && (
              <button type="button" onClick={() => go("review")}>
                只看已选 {selected.length} ›
              </button>
            )}
          </div>
        </>
      )}
      {!large && importing && !!available.length && (
        <button className={s.text} type="button" onClick={() => go("apps")}>
          ‹ 返回应用列表
        </button>
      )}
      {!!existing && (
        <p className={s.hint}>
          另有 {existing} 个已添加的来源，原设置保持不变。
        </p>
      )}
      {!reviewing && !importing && (
        <label className={s.all}>
          <input
            type="checkbox"
            checked={all}
            disabled={!visible.length || action.disabled}
            ref={(el) => {
              if (el) el.indeterminate = count > 0 && !all;
            }}
            onChange={() => select(toggleMatches(chosen, visible))}
          />
          {all ? "取消全选" : "全选"}
          {large && (query.trim() ? "匹配的 " : " ") + visible.length + " 项"}
          <small aria-live="polite">
            {large && !chosen.length
              ? "勾选后显示读取范围"
              : "已选 " + chosen.length + " / " + available.length}
          </small>
        </label>
      )}
      <div
        className={s.scroll}
        key={(reviewing ? "review" : importing ? "files" : "direct") + query}
        data-large={large}
      >
        {importing
          ? imports.map((a) => (
              <FileOption
                key={a.key}
                app={a}
                choose={() => pick("ai_file", a.key)}
              />
            ))
          : list.map((a) => (
              <label key={a.key} className={s.row}>
                <input
                  type="checkbox"
                  disabled={action.disabled}
                  checked={chosen.includes(a.key)}
                  onChange={() => select(toggleMatches(chosen, [a]))}
                />
                <AppMark app={a} />
                <span>
                  {a.native === "codex_history" ? "Codex" : a.title}
                  {chosen.includes(a.key) && <small>{scopeFor(a)}</small>}
                </span>
              </label>
            ))}
        {!(importing ? imports : list).length && (
          <p className={s.empty}>
            {reviewing
              ? "还没有选择应用。返回列表勾选想收录的应用。"
              : "没有匹配的应用，请换一个关键词。"}
          </p>
        )}
      </div>
      {!large && !reviewing && !importing && !!files.length && (
        <button
          className={s.exports}
          type="button"
          onClick={() => go("imports")}
        >
          <FileText size={20} aria-hidden />
          需导入文件 <span>
            {files.map((a) => a.title).join("、")}
          </span> 查看 <CaretRight aria-hidden />
        </button>
      )}
      {importing && !!chosen.length && (
        <p className={s.hint}>
          选择文件仅收录该文件，未确认的应用不会一起读取。
        </p>
      )}
    </>,
    reviewing ? (
      <>
        <button className={s.text} onClick={() => go("apps")} type="button">
          返回列表
        </button>
        <button
          className={s.primary}
          type="button"
          disabled={!selected.length}
          onClick={() =>
            submit(selected.map((a) => ({ app: a.key, mode: "native" })))
          }
        >
          确认收录一次
        </button>
      </>
    ) : (
      <>
        {skip}
        {add}
        {(!importing || !!selected.length) && (
          <button
            className={s.primary}
            type="button"
            disabled={!selected.length}
            onClick={() => {
              if (large || importing) go("review");
              else
                submit(selected.map((a) => ({ app: a.key, mode: "native" })));
            }}
          >
            {large || importing ? "核对已选" : "确认收录一次"}
          </button>
        )}
      </>
    ),
  );
}
