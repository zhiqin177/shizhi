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
import { ProjectSetup } from "./project-start";
import {
  collectAndRecognize,
  grantForProjects,
  type ProjectHints,
} from "@/lib/project-hints";
import { IntakeDialog, useIntakeStep } from "./intake-window";
import { Modal } from "./dialog";
import { ActionError, ReadState } from "./work";
import { useAction, useRead } from "./use-work";
import { MagnifyingGlass } from "./icons";
import { ImportResults, type Destination } from "./first-use-results";
import s from "./first-use.module.css";

type Props = {
  close: () => void;
  open: (destination: Destination) => void;
  projects: (start: "manual" | "folder" | "list" | "apps", id?: string) => void;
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
        <i className={s.layers} aria-hidden />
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
      <i className={s.nextFile} aria-hidden />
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
      : ["system", "personal"],
  );
  const [chosen, select] = useState<string[]>([]);
  const [query, search] = useState("");
  const [origin, remember] = useState<Origin>(
    initial.scan_enabled ? "apps" : "welcome",
  );
  const [file, selectFile] = useState<Pick>();
  const [beforeFile, rememberFile] = useState<"manual" | "imports">("manual");
  const [receipts, track] = useState<Receipt[]>();
  const allowProjects = process.env.NODE_ENV !== "development";
  const [identify, setIdentify] = useState(allowProjects);
  const [hints, setHints] = useState<ProjectHints>();
  const [unsupported, noteUnsupported] = useState(false);
  const action = useAction();
  const dates = useIntakeStep<Choice[]>();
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
  function chooseDates(choices: Choice[]) {
    if (!choices.length || action.disabled) return;
    action.clear();
    dates.begin(choices);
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
  if (receipts && hints)
    return (
      <ProjectSetup
        start={{
          kind: "hints",
          selection: { data: hints, ids: [], collecting: true },
        }}
        cancel={() => setHints(undefined)}
        complete={(id) => projects("list", id)}
        connect={() => reload()}
      />
    );
  if (receipts)
    return (
      <ImportResults
        rows={receipts}
        projects={allowProjects ? projects : undefined}
        unsupported={unsupported}
        close={close}
        open={open}
        manual={() => reload(true)}
      />
    );
  const stepTime = dates.step;
  if (stepTime) {
    const withProjects =
      allowProjects && stepTime.target.every((c) => c.mode === "native")
        ? identify
        : undefined;
    return (
      <IntakeDialog
        step={stepTime}
        identifyProjects={withProjects}
        action={action}
        recheck={() => reload()}
        confirm={(range) =>
          void action.submit(
            async () =>
              withProjects
                ? collectAndRecognize(view, stepTime.target, range)
                : {
                    rows: await collectOnce(view, stepTime.target, range),
                    projects: undefined,
                  },
            ({ rows, projects }) => {
              track(rows);
              setHints(projects);
              noteUnsupported(!!withProjects && !projects);
            },
          )
        }
      />
    );
  }
  const canRecognize = allowProjects && grants.some(grantForProjects);
  const workspace = (
    <button
      type="button"
      disabled={action.disabled}
      className={s.workspaceLink}
      onClick={() => dismiss(() => projects(canRecognize ? "apps" : "folder"))}
    >
      {canRecognize ? "从已授权应用识别项目" : "选择工作区"}
      <i aria-hidden className={s.nextTime} />
    </button>
  );
  function card(title: string, children: ReactNode, actions: ReactNode) {
    const heading =
      step === "manual"
        ? s.manual
        : step === "file"
          ? file?.mode === "ai_folder"
            ? s.folderTitle
            : s.fileTitle
          : importing
            ? s.fileTitle
            : "";
    return (
      <Modal
        key={step}
        title={title}
        variant={s.card + " " + heading}
        onClose={cancel}
      >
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
            ? "以后启动时只查勾选的位置，可以在「资料来源」关闭。"
            : "请至少选择一个位置。"}
          {allowProjects && (
            <button
              type="button"
              disabled={action.disabled}
              className={s.manualLink}
              onClick={manual}
            >
              手动添加资料
            </button>
          )}
        </p>
      </>,
      <>
        {skip}
        {allowProjects ? workspace : add}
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
        <p>选择导出资料后，再单独选择收录时间。</p>
        <div className={s.options}>
          {(
            [
              [
                "选择文件",
                "选择一份对话记录或报告。",
                s.document,
                () => pick("ai_file"),
              ],
              [
                "选择专用文件夹",
                "只检查第一层，不打开子文件夹。",
                s.folder,
                () => pick("ai_folder"),
              ],
              ...(canRecognize
                ? [
                    [
                      "从应用识别项目",
                      "在已授权的应用中勾选，不重复收录资料。",
                      s.layers,
                      () => dismiss(() => projects("apps")),
                    ] as const,
                  ]
                : []),
              ...(allowProjects
                ? [
                    [
                      "选择项目工作区",
                      "选择上层文件夹，再勾选要整理的项目。",
                      s.tree,
                      () => dismiss(() => projects("folder")),
                    ] as const,
                  ]
                : []),
            ] as const
          ).map(([name, description, icon, select]) => (
            <button
              key={name}
              type="button"
              className={s.option}
              disabled={action.disabled}
              onClick={select}
            >
              <i className={icon} aria-hidden />
              <span>
                {name}
                <small>{description}</small>
              </span>
              <i className={s.nextFile} aria-hidden />
            </button>
          ))}
        </div>
      </>,
      backButton,
    );

  if (step === "file" && file) {
    const folder = file.mode === "ai_folder";
    const source = view.apps.find((a) => a.key === file.app);
    const name =
      file.location.split("/").filter(Boolean).at(-1) ||
      (folder ? "专用文件夹" : "导出文件");
    return card(
      folder ? "核对专用文件夹" : "核对导出文件",
      <>
        <p>
          {folder
            ? "只读取第一层支持的文件，不打开子文件夹。"
            : "只读取所选文件，不检查同目录的其他文件。"}
        </p>
        <div className={s.file}>
          <i aria-hidden className={folder ? s.folder : s.document} />
          <strong>
            {source && source.title + " · "}
            <bdi>{name}</bdi>
          </strong>
          <bdi>{file.location}</bdi>
        </div>
        <p>
          对话只收研究问答，按提问日期筛选。报告按文件修改日期收录全文，请先移除私人信息。
        </p>
        <p className={s.scopeNotice}>下一步选择收录时间，不会开启自动同步。</p>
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
            chooseDates([
              { ...file, ...(file.app === "other" && { name: "手动添加" }) },
            ])
          }
        >
          下一步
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
        {allowProjects && workspace}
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
        ? "需要你提供导出文件"
        : "选择要收录的应用" +
          (large ? " · 共 " + view.apps.length + " 个" : ""),
    <>
      {reviewing ? (
        <p>
          已选 {selected.length} 个应用。只读取下列范围，下一步选择收录时间。
        </p>
      ) : (
        !large && (
          <p>
            {importing
              ? "先选择导出文件，核对后再选择收录时间。"
              : "勾选后，拾知只从这些应用中收录资料。"}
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
        <label className={s.all + " " + s.appAll}>
          <input
            type="checkbox"
            checked={all}
            disabled={!visible.length || action.disabled}
            ref={(el) => {
              if (el) el.indeterminate = count > 0 && !all;
            }}
            onChange={() => select(toggleMatches(chosen, visible).slice(0, 12))}
          />
          {all
            ? "取消全选"
            : chosen.length + visible.length - count > 12
              ? "最多选 12 项"
              : "全选"}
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
              <label key={a.key} className={s.row + " " + s.appLine}>
                <input
                  type="checkbox"
                  disabled={
                    action.disabled ||
                    (!chosen.includes(a.key) && chosen.length >= 12)
                  }
                  checked={chosen.includes(a.key)}
                  onChange={() => select(toggleMatches(chosen, [a]))}
                />
                <AppMark app={a} />
                <span>
                  {a.native === "codex_history" ? "Codex" : a.title}
                  {chosen.includes(a.key) && <small>{scopeFor(a)}</small>}
                </span>
                {!chosen.includes(a.key) && (
                  <small className={s.role}>
                    {a.native === "grok_daily"
                      ? "本机日报，不含普通聊天"
                      : a.native === "claude_history"
                        ? "主会话研究问答"
                        : "本机研究问答"}
                  </small>
                )}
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
      {!importing && !reviewing && allowProjects && (
        <button className={s.otherImport} type="button" onClick={manual}>
          手动添加资料
        </button>
      )}
      {!large && !reviewing && !importing && !!files.length && (
        <button
          className={s.exports}
          type="button"
          onClick={() => go("imports")}
        >
          <i className={s.exportFile} aria-hidden />
          需导入文件 <span>
            {files.map((a) => a.title).join("、")}
          </span> 查看 <i className={s.nextTime} aria-hidden />
        </button>
      )}
      {allowProjects && !importing && (
        <div className={s.withProjects}>
          <label>
            <input
              type="checkbox"
              checked={identify}
              disabled={action.disabled}
              onChange={(e) => setIdentify(e.target.checked)}
            />
            同时识别在研项目
          </label>
          <small>
            {identify
              ? "先列出所选应用中的项目。勾选并确认后，核对项目文件夹和源文件信息，符合条件的直接加入在研。不读代码正文。"
              : "只收录所选资料。以后可在「在研项目」中单独识别。"}
          </small>
        </div>
      )}
      {importing && !!chosen.length && (
        <p className={s.scopeNotice}>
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
            chooseDates(selected.map((a) => ({ app: a.key, mode: "native" })))
          }
        >
          下一步
        </button>
      </>
    ) : (
      <>
        {skip}
        {importing || !allowProjects ? add : workspace}
        {(!importing || !!selected.length) && (
          <button
            className={s.primary}
            type="button"
            disabled={!selected.length}
            onClick={() => {
              if (large || importing) go("review");
              else
                chooseDates(
                  selected.map((a) => ({ app: a.key, mode: "native" })),
                );
            }}
          >
            {large || importing ? "核对已选" : "下一步"}
          </button>
        )}
      </>
    ),
  );
}
