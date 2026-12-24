"use client";

import { useEffect, useRef, useState } from "react";
import {
  type Candidate,
  type Source,
  type DiscoveryView,
  decision,
  discoveryView,
  read,
  write,
  connection,
  picked,
} from "@/lib/operations";
import { ReadError } from "@/lib/client";
import { useAction, useRead } from "./use-work";
import { ReadState, ActionError } from "./work";
import { Modal } from "./dialog";
import { AppIcon } from "./app-icon";
import { ScanConsent } from "./scan-consent";
import {
  ArrowRight,
  CaretRight,
  Check,
  CheckCircle,
  FolderOpen,
  MagnifyingGlass,
  Plus,
  ShieldCheck,
  X,
} from "./icons";

type FileChoice = {
  app: string;
  mode: "ai_file" | "ai_folder";
  name?: string;
  location: string;
};
type Choice = { app: string; mode: "native" } | FileChoice;
type Page = { step: "select" | "review" } | { step: "file"; app: string };
type Props = {
  grants: Source[];
  onSnapshot?: (items: Candidate[]) => void;
  refresh: () => void;
  complete: (message: string) => void;
};

const letters: Record<string, string> = {
  codex: "Cx",
  workbuddy: "W",
  claude: "C",
  deepseek: "DS",
  gemini_cli: "G",
  grok: "G",
  qwen: "千",
};
function Monogram({ app, title }: { app: string; title: string }) {
  return (
    <span
      className="disc-letter"
      aria-hidden
      data-tone={Array.from(app).reduce((v, c) => v + c.charCodeAt(0), 0) % 5}
    >
      {Object.hasOwn(letters, app)
        ? letters[app]
        : Array.from(title)[0]?.toUpperCase()}
    </span>
  );
}
function installedGrant(app: Candidate, grants: Source[]) {
  return grants.find((g) => g.kind === app.native);
}

export function DiscoveryPanel(props: Props) {
  const { data, error, reload, install } = useRead("discovery", (s) =>
    read("discovery", discoveryView, s),
  );
  const { onSnapshot } = props;
  useEffect(() => {
    if (data) onSnapshot?.(data.apps);
  }, [data, onSnapshot]);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    function follow() {
      if (data && window.location.hash === "#discover") {
        setOpen(!!data.scanned_at);
        window.history.replaceState(
          window.history.state,
          "",
          window.location.pathname + window.location.search,
        );
      }
    }
    window.addEventListener("hashchange", follow);
    const id = window.requestAnimationFrame(follow);
    return () => {
      window.removeEventListener("hashchange", follow);
      window.cancelAnimationFrame(id);
    };
  }, [data]);
  if (!data) return <ReadState error={error} reload={reload} />;
  const view = data;
  const active = view.apps.filter((a) =>
    props.grants.some(
      (g) => g.enabled && (g.app_key === a.key || a.native === g.kind),
    ),
  ).length;
  const direct = view.apps.filter(
    (a) => a.native && !installedGrant(a, props.grants),
  ).length;
  const files = view.apps.filter(
    (a) => !a.native && !props.grants.some((g) => g.app_key === a.key),
  ).length;
  const summary = [
    active && active + " 个已接入",
    direct && direct + " 个可选本机历史",
    files && files + " 个需指定文件",
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <>
      <ScanConsent
        version={view.version}
        view={view}
        summary={summary}
        onChoose={() => setOpen(true)}
        onChange={(result, show) => {
          install(result);
          setOpen(show);
        }}
        onRecheck={reload}
      />
      {open && <Chooser {...props} view={view} close={() => setOpen(false)} />}
    </>
  );
}

function Chooser({
  grants,
  refresh,
  complete,
  view,
  close,
}: Props & { view: DiscoveryView; close: () => void }) {
  const [page, show] = useState<Page>(
    view.apps.length ? { step: "select" } : { step: "file", app: "other" },
  );
  const [chosen, set] = useState<Choice[]>([]);
  const [auto, allow] = useState(true);
  const [term, search] = useState("");
  const filterField = useRef<HTMLInputElement>(null);
  const [filter, select] = useState<"all" | "history" | "file">("all");
  const action = useAction();
  function app(key: string) {
    return view.apps.find((a) => a.key === key);
  }
  const daily = chosen.some(
    (c) => c.mode === "native" && app(c.app)?.native === "grok_daily",
  );
  function toggle(item: Choice) {
    set((previous) =>
      previous.some((c) => c.app === item.app)
        ? previous.filter((c) => c.app !== item.app)
        : [...previous, item],
    );
  }
  function save() {
    if (!chosen.length || page.step !== "review") return;
    void action.submit(
      async () => {
        const r = await write("discovery/connect", connection, "POST", {
          ...decision(view),
          choices: chosen,
          automatic: daily || auto,
        });
        if (
          r.version <= view.version ||
          r.sources.length !== chosen.length ||
          !chosen.every((c) =>
            r.sources.some(
              (s) =>
                s.app_key === c.app &&
                s.kind === (c.mode === "native" ? app(c.app)?.native : c.mode),
            ),
          )
        )
          throw new ReadError("stale");
        return r;
      },
      ({ sources }) => {
        close();
        complete(
          "已添加 " +
            sources.length +
            " 项来源。展开下方来源可查看同步结果或暂停读取。",
        );
      },
    );
  }
  function cancel() {
    if (action.busy) return;
    close();
    if (action.blocked) refresh();
  }
  function back() {
    action.clear();
    show({ step: "select" });
  }
  const atLimit = chosen.length >= 12;
  if (page.step === "file")
    return (
      <ChooseFile
        view={view}
        initial={page.app}
        chosen={chosen}
        back={view.apps.length || chosen.length ? back : close}
        close={close}
        add={(c) => {
          toggle(c);
          select("all");
          show({ step: "review" });
        }}
      />
    );
  const needle = term.trim().toLocaleLowerCase();
  const shown = view.apps.filter(
    (a) =>
      (filter === "all" || (filter === "history" ? a.native : !a.native)) &&
      [a.title, a.key].some((v) => v.toLocaleLowerCase().includes(needle)),
  );
  if (page.step === "review")
    return (
      <Modal
        key="review"
        title="核对读取范围"
        variant="work-dialog discover-modal disc-review"
        onClose={cancel}
      >
        <div className="disc-scroll" key="review">
          <div className="disc-safety">
            <ShieldCheck aria-hidden size={21} />
            <span>
              只读取以下 {chosen.length}{" "}
              项，资料留在这台电脑。模型外发和项目跟进需另行授权。
            </span>
          </div>
          <label className="work-check">
            <input
              type="checkbox"
              checked={daily || auto}
              disabled={daily || action.disabled}
              onChange={(e) => allow(e.target.checked)}
            />
            <span>
              持续自动同步
              <small>
                {daily
                  ? chosen.length === 1
                    ? "Grok Bot 日报每天 09:00 检查，可随时关闭。"
                    : "日报每天 09:00 检查。其他来源现在同步，运行时每 5 分钟更新。如需手动同步，请分开添加。"
                  : auto
                    ? "确认后立即同步。拾知运行时，每 5 分钟检查一次，可随时暂停。"
                    : "确认后只同步这一次。后续可在来源卡片手动同步。"}
              </small>
            </span>
          </label>
          <ul className="disc-summary">
            {chosen.map((c) => {
              const entry = app(c.app),
                title =
                  entry?.title ??
                  (c.mode !== "native" ? c.name : undefined) ??
                  "其他应用";
              return (
                <li key={c.app}>
                  <AppIcon icon={entry?.icon}>
                    <Monogram app={c.app} title={title} />
                  </AppIcon>
                  <div>
                    <strong>{title}</strong>
                    <p>
                      {c.mode === "native"
                        ? entry?.scope
                        : c.mode === "ai_folder"
                          ? "只读这个专用文件夹的第一层。对话仅收研究问答，文档按全文收录。"
                          : "只读此文件。对话仅收研究问答，文档按全文收录。"}
                    </p>
                    {c.mode !== "native" && <code>{c.location}</code>}
                  </div>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={"移除 " + title}
                    title="取消本次选择"
                    disabled={action.disabled}
                    onClick={() => {
                      toggle(c);
                      action.clear();
                      if (chosen.length === 1) back();
                    }}
                  >
                    <X size={17} aria-hidden />
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
        <ActionError error={action.error} recheck={cancel} />
        <footer className="disc-foot">
          <button
            className="text-link"
            disabled={action.disabled}
            onClick={back}
          >
            返回选择
          </button>
          <button
            className="work-button"
            disabled={!chosen.length || action.disabled}
            onClick={save}
          >
            {action.busy ? "正在添加…" : "确认添加并同步"}
          </button>
        </footer>
      </Modal>
    );
  return (
    <Modal
      key="list"
      title="选择本机 AI 应用"
      variant="work-dialog discover-modal"
      onClose={cancel}
    >
      <div className="disc-scroll">
        <p className="disc-explain">
          只识别了安装信息。勾选后可以核对读取范围，尚未授权的资料不会被打开。
        </p>
        {!!view.apps.length && (
          <div className="app-search">
            <MagnifyingGlass size={18} aria-hidden />
            <input
              type="text"
              maxLength={80}
              value={term}
              onChange={(e) => search(e.target.value)}
              autoComplete="off"
              ref={filterField}
              aria-label="筛选已发现的应用"
              placeholder="输入应用名称"
            />
            {term && (
              <button
                type="button"
                className="icon-button"
                aria-label="清空应用筛选"
                onClick={() => {
                  search("");
                  filterField.current?.focus();
                }}
              >
                <X size={15} />
              </button>
            )}
          </div>
        )}
        <div className="disc-tabs" role="group" aria-label="按读取方式筛选">
          {(["all", "history", "file"] as const).map((v, i) => (
            <button
              key={v}
              aria-pressed={filter === v}
              onClick={() => select(v)}
            >
              {["全部", "本机历史", "指定文件"][i]}
            </button>
          ))}
        </div>
        <div className="disc-grid">
          {chosen.map((c) =>
            c.app === "other" &&
            c.mode !== "native" &&
            filter !== "history" &&
            (c.name || "其他应用").toLocaleLowerCase().includes(needle) ? (
              <button
                key="other"
                className="disc-item"
                aria-pressed={true}
                onClick={() => toggle(c)}
              >
                <Monogram app="other" title={c.name || "其他应用"} />
                <span className="disc-label">
                  <strong>{c.name}</strong>
                  <small>
                    {c.mode === "ai_file" ? "已选文件" : "已选文件夹"}
                  </small>
                </span>
                <span className="disc-check" aria-hidden>
                  <Check size={14} weight="bold" />
                </span>
              </button>
            ) : null,
          )}
          {shown.map((a) => {
            const known = installedGrant(a, grants);
            const fileGrant = grants.find(
              (g) => g.app_key === a.key && g.kind.startsWith("ai_"),
            );
            const choice = chosen.find((c) => c.app === a.key);
            const tag =
              choice && choice.mode !== "native"
                ? choice.mode === "ai_file"
                  ? "已选文件"
                  : "已选文件夹"
                : known
                  ? known.enabled
                    ? "已接入"
                    : "已暂停"
                  : a.native
                    ? a.native === "grok_daily"
                      ? "仅日报"
                      : a.native === "codex_history"
                        ? "仅 Codex 问答"
                        : "本机问答"
                    : fileGrant
                      ? fileGrant.enabled
                        ? "已添加文件，可再选"
                        : "已暂停，可另选文件"
                      : "需指定文件";
            const label = (
              <>
                <AppIcon icon={a.icon}>
                  <Monogram app={a.key} title={a.title} />
                </AppIcon>
                <span className="disc-label">
                  <strong>{a.title}</strong>
                  <small>{tag}</small>
                </span>
              </>
            );
            if (known && !choice)
              return (
                <div key={a.key} className="disc-item disc-known">
                  {label}
                  {known.enabled && <CheckCircle size={20} aria-hidden />}
                </div>
              );
            return (
              <button
                key={a.key}
                className="disc-item"
                aria-pressed={!!choice}
                disabled={atLimit && !choice}
                onClick={() => {
                  if (choice) toggle(choice);
                  else if (a.native) toggle({ app: a.key, mode: "native" });
                  else show({ step: "file", app: a.key });
                }}
              >
                {label}
                {choice || a.native ? (
                  <span aria-hidden className="disc-check">
                    {choice && <Check size={14} weight="bold" />}
                  </span>
                ) : (
                  <CaretRight size={18} aria-hidden />
                )}
              </button>
            );
          })}
        </div>
        {!shown.length &&
          (filter === "history" ||
            !chosen.some(
              (c) =>
                c.app === "other" &&
                c.mode !== "native" &&
                (c.name || "其他应用").toLocaleLowerCase().includes(needle),
            )) && (
            <p className="disc-explain">没有符合条件的应用。可手动指定文件。</p>
          )}
        {view.partial && (
          <p className="work-quiet">
            部分安装位置无法访问。你仍可选择自己导出的资料。
          </p>
        )}
        {grants.length > 0 && (
          <p className="work-quiet">
            已有授权可在「资料来源」的对应卡片上暂停或恢复。
          </p>
        )}
      </div>
      <footer className="disc-foot">
        <button
          className="text-link"
          disabled={atLimit}
          onClick={() => show({ step: "file", app: "other" })}
        >
          <Plus size={16} aria-hidden />
          手动添加
        </button>
        <div>
          <span role="status">
            {atLimit ? "已选满 12 项" : "已选 " + chosen.length + " 项"}
          </span>
          <button
            className="work-button"
            disabled={!chosen.length}
            onClick={() => show({ step: "review" })}
          >
            核对范围
            <ArrowRight aria-hidden size={16} />
          </button>
        </div>
      </footer>
    </Modal>
  );
}

function ChooseFile({
  view,
  initial,
  chosen,
  back,
  close,
  add,
}: {
  view: DiscoveryView;
  initial: string;
  chosen: Choice[];
  back: () => void;
  close: () => void;
  add: (c: FileChoice) => void;
}) {
  const [key, change] = useState(initial);
  const [name, rename] = useState("");
  const [mode, switchMode] = useState<FileChoice["mode"]>("ai_file");
  const [location, path] = useState("");
  const pick = useAction();
  const selected = chosen.some((c) => c.app === key);
  const valid =
    !selected &&
    (key !== "other" || !!name.trim()) &&
    location.trim().startsWith("/") &&
    location.trim().length > 1;
  const folder = mode === "ai_folder";
  function choose() {
    void pick.submit(
      () => write("sources/pick", picked, "POST", { kind: mode }),
      (r) => path(r.location),
    );
  }
  function accept() {
    if (valid && !pick.busy)
      add({
        app: key,
        mode,
        location: location.trim(),
        ...(key === "other" && { name: name.trim() }),
      });
  }
  return (
    <Modal
      title="指定本机资料"
      variant="work-dialog discover-modal disc-review"
      onClose={() => {
        if (!pick.busy) close();
      }}
    >
      <div className="disc-scroll work-stack">
        <label className="work-field">
          所属应用
          <select
            data-initial
            value={key}
            disabled={pick.busy}
            onChange={(e) => {
              change(e.target.value);
              path("");
              pick.clear();
            }}
          >
            <option value="other">其他应用</option>
            {view.apps.map((a) => (
              <option key={a.key} value={a.key}>
                {a.title}
              </option>
            ))}
          </select>
        </label>
        {key === "other" && (
          <label className="work-field">
            应用名称
            <input
              maxLength={36}
              disabled={pick.busy}
              placeholder="填写应用名称"
              autoComplete="off"
              value={name}
              onChange={(e) => rename(e.target.value)}
            />
          </label>
        )}
        {selected && (
          <p className="work-quiet">
            本次已选择该应用。请先返回取消勾选，或在添加后再选其他位置。
          </p>
        )}
        <div className="disc-tabs" role="group" aria-label="资料类型">
          {(["ai_file", "ai_folder"] as const).map((m, i) => (
            <button
              key={m}
              aria-pressed={m === mode}
              disabled={pick.busy}
              onClick={() => {
                if (m !== mode) {
                  switchMode(m);
                  path("");
                  pick.clear();
                }
              }}
            >
              {i ? "专用文件夹" : "单个文件"}
            </button>
          ))}
        </div>
        <div className="disc-path">
          <label className="work-field">
            {folder ? "文件夹路径" : "文件路径"}
            <input
              autoComplete="off"
              spellCheck={false}
              disabled={pick.busy}
              maxLength={1024}
              value={location}
              placeholder="选择位置或粘贴绝对路径"
              onChange={(e) => {
                path(e.target.value);
                pick.clear();
              }}
            />
          </label>
          <button
            className="outline-action"
            onClick={choose}
            disabled={pick.busy}
          >
            <FolderOpen size={17} aria-hidden />
            {pick.busy ? "选择中…" : folder ? "选文件夹" : "选文件"}
          </button>
        </div>
        <p className="work-quiet">
          {folder && "只检查第一层，请使用专用文件夹。"}JSON、JSONL 和 NDJSON
          对话只收研究问答。PDF、DOCX、TXT、Markdown、HTML 和 CSV
          文档会按全文收录，请先移除私人信息。
        </p>
        <ActionError error={pick.error} recheck={pick.clear} />
      </div>
      <footer className="disc-foot">
        <button className="text-link" disabled={pick.busy} onClick={back}>
          {view.apps.length || chosen.length ? "返回选择" : "取消"}
        </button>
        <button
          className="work-button"
          onClick={accept}
          disabled={pick.busy || !valid}
        >
          核对范围
          <ArrowRight size={16} aria-hidden />
        </button>
      </footer>
    </Modal>
  );
}
