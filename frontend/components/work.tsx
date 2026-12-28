"use client";

import { DeskLink, Sidebar, useWorkKey, useFirstRead } from "./desk-navigation";
import Link from "next/link";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { client, explain, ReadError } from "@/lib/client";
import { stamp } from "@/lib/today";
import { goToLogin } from "./use-desk";
import { QuickCreate, WorkFind } from "./tools";
import { Logo } from "./brand";
import { useJourney } from "./library-journey";
import { Modal } from "./dialog";
import {
  ArrowsClockwise,
  ArrowLeft,
  CaretRight,
  CheckCircle,
  Laptop,
  List,
  SignOut,
  SunHorizon,
  WarningCircle,
} from "./icons";
import { sections, WorkLinks, type Section } from "./work-links";
import { needsCheck, WorkspaceContext } from "./use-work";

type WorkProps = {
  section: Section;
  reading?: boolean;
  child?: string;
  children: ReactNode;
};

export function Workspace(props: WorkProps) {
  // Next keeps client state when only the query changes. A different query
  // must take its own session, data, and initial filters together.
  const key = useWorkKey();
  return <WorkPage key={key} {...props} />;
}

function WorkPage({ section, child, children, reading }: WorkProps) {
  const { clear, state } = useJourney();
  const first = useFirstRead("workspace", client.workspace);
  const started = useRef(first);
  const [discovery, setDiscovery] = useState(
    !!first?.data?.discovery_enabled && !first?.data?.demonstration,
  );
  const [demo, setMode] = useState<boolean | undefined>(
    first?.data?.demonstration,
  );
  const [menu, showMenu] = useState(false);
  const [error, setError] = useState<ReadError | undefined>(first?.error);
  const [leaving, setLeaving] = useState(false);
  const ending = useRef(false);
  const peers = useRef<BroadcastChannel | null>(null);
  const active = useRef<AbortController | null>(null);
  const deny = useCallback(
    (fault: ReadError) => {
      clear();
      active.current?.abort();
      setMode(undefined);
      showMenu(false);
      if (fault.status === 401) goToLogin(true);
      else setError(fault);
    },
    [clear],
  );
  const context = useMemo(
    () => ({ demo: demo === true, discovery, deny }),
    [demo, discovery, deny],
  );
  useEffect(() => {
    let alive = true;
    const channel =
      typeof BroadcastChannel === "undefined"
        ? null
        : new BroadcastChannel("shizhi-session");
    peers.current = channel;
    function signedOut(e: MessageEvent) {
      if (e.data === "signed-out") deny(new ReadError("login_required", 401));
    }
    async function resume() {
      if (!alive || ending.current || document.hidden) return;
      active.current?.abort();
      const ctrl = new AbortController();
      active.current = ctrl;
      const signal = ctrl.signal;
      try {
        const info = await client.workspace(signal);
        if (!signal.aborted) {
          setMode(info.demonstration);
          setDiscovery(!info.demonstration && !!info.discovery_enabled);
          setError(undefined);
        }
      } catch (e) {
        if (signal.aborted) return;
        const problem = explain(e);
        if (problem.unauthorized) deny(problem);
        else setError(problem);
      }
    }
    function hide(e: PageTransitionEvent) {
      active.current?.abort();
      if (e.persisted) {
        setMode(undefined);
        showMenu(false);
      }
    }
    function restore(e: PageTransitionEvent) {
      if (e.persisted) void resume();
    }
    channel?.addEventListener("message", signedOut);
    window.addEventListener("pagehide", hide);
    window.addEventListener("pageshow", restore);
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", resume);
    queueMicrotask(() => {
      if (!alive) return;
      const initial = started.current;
      started.current = undefined;
      if (!initial) void resume();
      else if (initial.error?.unauthorized) deny(initial.error);
    });
    return () => {
      alive = false;
      channel?.close();
      active.current?.abort();
      window.removeEventListener("pagehide", hide);
      window.removeEventListener("pageshow", restore);
      window.removeEventListener("online", resume);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [deny]);
  async function logout() {
    if (ending.current) return;
    ending.current = true;
    active.current?.abort();
    setLeaving(true);
    try {
      const session = await client.logout();
      if (session.authenticated) throw new ReadError("stale");
    } catch (e) {
      const reason = explain(e);
      if (reason.status !== 401) {
        ending.current = false;
        setLeaving(false);
        showMenu(false);
        if (reason.status === 403) deny(reason);
        else setError(reason);
        return;
      }
    }
    setMode(undefined);
    peers.current?.postMessage("signed-out");
    goToLogin();
  }
  const title = sections[section];
  const fromToday =
    section === "library" &&
    state.pending &&
    "entry" in state.pending &&
    state.pending.pane !== undefined &&
    state.path === "/library/" + state.pending.entry;
  const fromNews =
    section === "library" &&
    state.pending &&
    "article" in state.pending &&
    state.path === "/library/" + state.pending.report;
  const parent = fromToday ? "/today" : fromNews ? "/news" : "/" + section;
  if (demo === undefined)
    return (
      <main className="sr-feedback">
        <Logo />
        {error ? (
          <ReadState error={error} />
        ) : (
          <p role="status">正在打开{reading ? "今日阅读" : title}…</p>
        )}
      </main>
    );
  if (reading)
    return (
      <WorkspaceContext.Provider value={context}>
        {error && <ReadState error={error} />}
        {children}
      </WorkspaceContext.Provider>
    );
  const nav = (
    <nav aria-label="工作台导航" className="nav-links">
      <DeskLink href="/today" close={() => showMenu(false)}>
        <SunHorizon aria-hidden />
        今日
      </DeskLink>
      <WorkLinks current={section} close={() => showMenu(false)} />
    </nav>
  );
  return (
    <WorkspaceContext.Provider value={context}>
      <div className="desk work">
        <a className="skip" href="#main">
          跳到主要内容
        </a>
        <Sidebar>
          <Logo />
          {nav}
          <div className="side-bottom">
            <div className="account">
              <span>
                <Laptop size={19} aria-hidden />
              </span>
              <span>
                我的工作台<small>{demo ? "虚构体验" : "本机私有"}</small>
              </span>
              <button
                className="icon-button"
                onClick={logout}
                disabled={leaving}
                title="退出登录"
                aria-label="退出登录"
              >
                <SignOut size={19} />
              </button>
            </div>
          </div>
        </Sidebar>
        <div className="workspace">
          <header className="topbar">
            <div className="topbar-inner">
              <button
                className="mobile-only icon-button"
                onClick={() => showMenu(true)}
                aria-label="打开导航"
              >
                <List size={23} />
              </button>
              <div className="crumb">
                {child ? (
                  <>
                    <Link
                      prefetch={false}
                      href={parent}
                      onNavigate={(event) => {
                        if (!fromToday && !fromNews) return;
                        // Only the matching push from a live view owns this
                        // history entry. Direct links still go to the library.
                        event.preventDefault();
                        history.back();
                      }}
                    >
                      <ArrowLeft size={16} aria-hidden />
                      {fromToday ? "今日" : fromNews ? "返回 AI 观察" : title}
                    </Link>
                    <CaretRight size={13} aria-hidden />
                    <span>{child}</span>
                  </>
                ) : (
                  <>
                    <span className="mobile-only">
                      <Logo />
                    </span>
                    <span className="wide-only">我的工作台</span>
                    <CaretRight size={13} aria-hidden />
                    <span>{title}</span>
                  </>
                )}
              </div>
              <WorkFind catalogue={section === "library" && !child} />
              <span className="work-mode">
                {demo ? "虚构体验" : "本机私有"}
              </span>
              <button
                className="outline-action refresh"
                aria-label="刷新已有内容"
                onClick={() => location.reload()}
              >
                <ArrowsClockwise size={17} aria-hidden />
                <span>刷新</span>
              </button>
              <QuickCreate demo={demo} />
            </div>
          </header>
          <main id="main" tabIndex={-1} className="work-main">
            {error && <ReadState error={error} />}
            {children}
          </main>
        </div>
        {menu && (
          <Modal
            title="导航"
            variant="nav-drawer"
            onClose={() => showMenu(false)}
          >
            <Logo />
            {nav}
            <button className="sync-link" onClick={logout} disabled={leaving}>
              <SignOut />
              退出登录
            </button>
          </Modal>
        )}
      </div>
    </WorkspaceContext.Provider>
  );
}

export function Heading({
  title,
  subtitle,
  children,
  overline,
}: {
  title: string;
  subtitle?: ReactNode;
  children?: ReactNode;
  overline?: ReactNode;
}) {
  return (
    <div className="work-heading">
      <div>
        {overline && <div className="work-meta">{overline}</div>}
        <h1>{title}</h1>
        {subtitle && <p>{subtitle}</p>}
      </div>
      {children && <div className="work-actions">{children}</div>}
    </div>
  );
}
export function ReadState({
  error,
  reload = () => location.reload(),
  back,
}: {
  error?: ReadError;
  reload?: () => void;
  back?: Section;
}) {
  if (!error)
    return (
      <div className="work-loading" role="status">
        <ArrowsClockwise size={18} className="spin" aria-hidden />
        正在读取本机记录…
      </div>
    );
  const missing = error.status === 404;
  return (
    <div className="work-note caution" role="alert">
      <WarningCircle aria-hidden size={20} />
      <div>{missing ? "这条记录已不可用。" : error.message}</div>
      {missing && back ? (
        <a className="text-link" href={"/" + back}>
          返回{sections[back]}
        </a>
      ) : (
        <button type="button" className="text-link" onClick={reload}>
          重新读取
        </button>
      )}
    </div>
  );
}
export function Result({ children }: { children: ReactNode }) {
  return children ? (
    <div className="work-note" role="status">
      <CheckCircle aria-hidden size={19} />
      <div>{children}</div>
    </div>
  ) : null;
}
export function ActionError({
  error,
  recheck = () => location.reload(),
}: {
  error: ReadError | null;
  recheck?: () => void;
}) {
  if (!error) return null;
  const blocked = needsCheck(error) || error.status === 404;
  return (
    <div role="alert" className="work-note caution">
      <WarningCircle size={19} aria-hidden />
      <div>
        {error.status === 404 ? "这条记录已不可用。" : error.message}
        {blocked && " 请先核对当前记录，系统不会自动重复提交。"}
      </div>
      {blocked && (
        <button className="text-link" type="button" onClick={recheck}>
          重新读取
        </button>
      )}
    </div>
  );
}
export function PollNotice({
  poll,
}: {
  poll: {
    fault: { last: number; error: ReadError; count: number } | null;
    reconnect: () => void;
  };
}) {
  const { fault } = poll;
  if (!fault) return null;
  return (
    <div className="work-note caution" role="status">
      <WarningCircle size={18} aria-hidden />
      <div>
        上次读取于 {stamp(fault.last)}。
        {fault.count >= 3 ? "自动检查已停止。" : "暂时无法读取，稍后会再查。"}
        不会重复提交。
      </div>
      {fault.count >= 3 && (
        <button className="text-link" type="button" onClick={poll.reconnect}>
          重新连接
        </button>
      )}
    </div>
  );
}
export function Confirm({
  title,
  children,
  close,
  action,
  busy,
  blocked,
  error,
  submit,
  danger,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
  action: string;
  busy: boolean;
  blocked: boolean;
  error: ReadError | null;
  submit: () => void;
  danger?: boolean;
}) {
  return (
    <Modal
      title={title}
      onClose={() => {
        if (!busy) close();
      }}
      variant="work-dialog compact"
    >
      <div className="work-stack">
        {children}
        <ActionError error={error} />
        <div className="work-actions end">
          <button
            className="outline-action"
            type="button"
            disabled={busy}
            onClick={close}
          >
            取消
          </button>
          <button
            className={"work-button" + (danger ? " danger" : "")}
            type="button"
            disabled={busy || blocked}
            onClick={submit}
          >
            {busy ? "正在保存…" : action}
          </button>
        </div>
      </div>
    </Modal>
  );
}
