import { useEffect, useEffectEvent, useRef, useState } from "react";
import { explain, ReadError } from "@/lib/client";
import type { InputResponse } from "./composer-client";
import {
  lookup,
  openTopic,
  olderTurns,
  readCurrent,
  readTopics,
  resolveLookup,
  resolveTurn,
  sendQuestion,
} from "./client";
import {
  pinAction,
  pinSchema,
  validQuestion,
  type Cite,
  type CompanionLocation,
  type CompanionPin,
  type Current,
  type Dialogue,
  type Lookup,
  type Target,
  type Topic,
  type Topics,
  type Turn,
} from "./contracts";

export type RailOptions = {
  page: "today" | "reading";
  /** Only a confirmed server pin. An article ID or arbitrary selected text is insufficient. */
  pin?: CompanionPin | null;
  /** Only increments after the reader explicitly asks about a verified quote. */
  pinRequest?: number;
  /** Makes a separate, user-selected, read-only text search available on Today. */
  allowLibraryLookup?: boolean;
  /** Enabled by the signed-in product host, never by an exercise fixture. */
  modelReading?: boolean;
  voiceInput?: boolean;
  voiceContext?: string;
  onLocate?: (
    location: CompanionLocation,
    signal: AbortSignal,
  ) => boolean | Promise<boolean>;
  onAccessLost?: (problem: ReadError) => void;
};

type Draft = {
  target: Target;
  focus: Focus;
  version: number;
  question: string;
  mode: "text" | "transcript";
  approved: string | null;
};
type State = { version: number; current?: Current };
type Focus = "current" | "new" | "library";
type Alert = { message: string; reload: boolean; denied?: boolean };
const oldSource = "原文已变化，请重新选择，或从历史里打开其他会话。";

async function restore(signal: AbortSignal): Promise<State> {
  try {
    const current = await readCurrent(signal);
    return { version: current.version, current };
  } catch (error) {
    // A withdrawn current article can block /current. A real history revision
    // lets the owner explicitly switch away without redisplaying stale text.
    if (signal.aborted || explain(error).status !== 409) throw error;
    const { version } = await readTopics(signal);
    return { version };
  }
}

function describe(error: ReadError, writing: boolean): Alert {
  if (error.code === "vectors_unavailable")
    return { message: error.message, reload: false };
  if (error.unauthorized)
    return {
      message: "登录或权限已失效，请重新打开拾知。",
      denied: true,
      reload: false,
    };
  if (error.status === 404)
    return { message: "此版本未接通伴读，或原记录已失效。", reload: true };
  if (error.status === 409)
    return { message: "会话或原文已变化，请重新读取后核对。", reload: true };
  if (error.status === 422 || error.status === 413)
    return { message: "请核对选段和问题，去掉敏感信息与换行。", reload: false };
  return {
    message: writing
      ? "未能确认是否已保存。请先重新读取，避免重复提问。"
      : "暂时读不到本机伴读，请重新读取。",
    reload: true,
  };
}

function choose(
  focus: Focus,
  current: Current | undefined,
  pin: CompanionPin | null,
): Target | null {
  const d = current?.dialogue;
  if (focus === "library") return { kind: "library" };
  if (focus === "current" && d)
    return {
      kind: "dialogue",
      id: d.id,
      version: d.version,
      pinId: d.pin.id,
      count: d.turn_count,
      label: current.title,
      scope: d.has_draft || !d.turn_count ? d.scope : "follow_up",
    };
  return pin ? { kind: "pin", pin } : null;
}

export function targetLabel(target: Target | null) {
  if (target?.kind === "library") return "本机资料库 · 单次查证";
  if (target?.kind === "dialogue") return "会话 · " + target.label;
  if (target?.kind === "pin")
    return (
      { selection: "选文", paragraph: "本段", article: "本文", source: "出处" }[
        target.pin.scope
      ] +
      " · " +
      target.pin.label
    );
  return "未选原文";
}

export function useCompanion(options: RailOptions) {
  const validated = pinSchema.safeParse(options.pin);
  const direct =
    options.voiceInput === true &&
    options.modelReading === true &&
    options.allowLibraryLookup === true;
  const [pinned, pick] = useState<{
    request: number;
    pin: CompanionPin | null;
  }>();
  const originalPin = validated.success ? validated.data : null;
  const pin =
    pinned && pinned.request === (options.pinRequest ?? 0)
      ? pinned.pin
      : originalPin;
  const [exchange, setExchange] = useState<{
    question: string;
    value: InputResponse;
  }>();
  const [submitting, submittingTo] = useState<string>();
  const [dockKey, resetDock] = useState(0);
  const [state, setState] = useState<State>();
  const [view, setFocus] = useState<Focus>("current");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [history, setHistory] = useState<Topics | null>(null);
  const [result, setResult] = useState<{
    question: string;
    answer: Lookup;
  } | null>(null);
  const [lookupRun, setLookupRun] = useState(0);
  const [source, setSource] = useState<CompanionLocation | null>(null);
  const [problem, setProblem] = useState<Alert>();
  const [busy, setBusy] = useState(true);
  const [revision, setRevision] = useState(0);
  const [page, setPage] = useState<{ dialogue: Dialogue; offset: number }>();
  const active = useRef<AbortController | null>(null);
  const current = state?.current;
  // A reload may restore a different conversation. A pending lookup or an
  // explicitly new question must never silently change its destination.
  const [handled, consumePin] = useState(0);
  const intent = pinAction(options.pinRequest, handled, pin, draft?.target);
  const reviewPin = intent === "review";
  const focus = draft?.focus ?? (intent === "select" ? "new" : view);
  const dialogue = focus === "current" ? current?.dialogue : null;
  const target =
    draft?.target ??
    (state
      ? (choose(focus, current, pin) ??
        (direct && (options.pin == null || validated.success)
          ? { kind: "library" as const }
          : null))
      : null);
  const saved = dialogue?.has_draft ? dialogue.draft : "";
  const question = draft?.question ?? saved;
  const transcript = draft?.mode === "transcript";
  const approved =
    transcript &&
    (direct || draft.approved === question) &&
    validQuestion(question);
  const expired =
    !!draft &&
    !!state &&
    (draft.version !== state.version ||
      (draft.target.kind === "dialogue" &&
        (draft.target.id !== current?.dialogue?.id ||
          draft.target.version !== current?.dialogue?.version)) ||
      (draft.target.kind === "pin" &&
        pin?.id === draft.target.pin.id &&
        pin.version !== draft.target.pin.version));
  const ready = !!state && !busy && !problem?.reload && !problem?.denied;
  const libraryAvailable =
    (direct || options.page === "today") && options.allowLibraryLookup === true;
  const lookupPaused = focus === "library" && !libraryAvailable;
  const canType =
    ready && !!target && !expired && !lookupPaused && !saved && !reviewPin;
  const canSend =
    ready &&
    !!target &&
    !expired &&
    !lookupPaused &&
    !reviewPin &&
    validQuestion(question) &&
    (!transcript || approved);
  const canSwitch = ready && !draft;

  function fail(error: unknown, write = false) {
    const reason = explain(error);
    const notice = describe(reason, write);
    setProblem(notice);
    setHistory(null);
    setSource(null);
    if (notice.denied || notice.reload) {
      setExchange(undefined);
      setState(undefined);
      setPage(undefined);
      setResult(null);
      setFocus("current");
    }
    if (notice.denied) {
      setDraft(null);
      options.onAccessLost?.(reason);
    } else setDraft((d) => (d ? { ...d, approved: null } : null));
  }
  function accept(next: State) {
    setExchange(undefined);
    setState(next);
    setProblem(
      next.current ? undefined : { message: oldSource, reload: false },
    );
    setFocus("current");
    setHistory(null);
    setResult(null);
    setPage(undefined);
    setSource(null);
  }
  const restored = useEffectEvent(accept);
  const rejected = useEffectEvent(fail);
  useEffect(() => {
    const request = new AbortController();
    active.current = request;
    void restore(request.signal)
      .then((data) => {
        if (!request.signal.aborted) restored(data);
      })
      .catch((error) => {
        if (!request.signal.aborted) rejected(error);
      })
      .finally(() => {
        if (active.current === request) {
          active.current = null;
          setBusy(false);
        }
      });
    return () => {
      active.current?.abort();
      active.current = null;
    };
  }, [revision]);

  // One operation at a time, including before React has painted "disabled".
  function run<T>(
    work: (s: AbortSignal) => Promise<T>,
    install: (value: T) => void,
    write = false,
  ) {
    if (active.current || !ready) return;
    const request = new AbortController();
    active.current = request;
    setBusy(true);
    setProblem(undefined);
    void work(request.signal)
      .then((value) => {
        if (!request.signal.aborted) install(value);
      })
      .catch((error) => {
        if (!request.signal.aborted) fail(error, write);
      })
      .finally(() => {
        if (active.current === request) {
          active.current = null;
          setBusy(false);
        }
      });
  }
  function reload() {
    if (active.current || problem?.denied) return;
    setProblem(undefined);
    setBusy(true);
    setRevision((n) => n + 1);
  }
  function edit(
    value: string,
    mode: Draft["mode"] = transcript ? "transcript" : "text",
  ) {
    if (
      !target ||
      !state ||
      !canType ||
      (mode === "transcript" &&
        target.kind === "library" &&
        !options.voiceInput)
    )
      return;
    setDraft(
      !value && (direct || mode === "text")
        ? null
        : {
            target,
            focus,
            version: state.version,
            question: value,
            mode,
            approved: null,
          },
    );
  }
  function acceptVoice(text: string) {
    if (!options.voiceInput || !ready || !state || expired || saved || !text)
      return;
    if (target) {
      if (canType)
        edit([question.trim(), text].filter(Boolean).join(" "), "transcript");
      return;
    }
    // The older standalone surface requires a separate text review. The signed-in
    // dock already has a target and confirms the final text on explicit send.
    if (!libraryAvailable || options.pin != null || draft) return;
    setFocus("library");
    setDraft({
      target: { kind: "library" },
      focus: "library",
      version: state.version,
      question: text,
      mode: "transcript",
      approved: null,
    });
  }
  function clear() {
    if (!busy) setDraft(null);
  }
  function approve(checked: boolean) {
    if (draft && transcript && ready && !expired)
      setDraft({
        ...draft,
        approved:
          checked && validQuestion(draft.question) ? draft.question : null,
      });
  }
  function change(next: Focus) {
    if (!canSwitch || (next === "library" && !libraryAvailable)) return;
    consumePin(options.pinRequest ?? 0);
    setHistory(null);
    setPage(undefined);
    setResult(null);
    setProblem(undefined);
    setFocus(next);
    setExchange(undefined);
  }
  function retarget(next: CompanionPin | null) {
    if (!direct || !ready || !state || saved || expired) return;
    consumePin(options.pinRequest ?? 0);
    pick({ request: options.pinRequest ?? 0, pin: next });
    setFocus("new");
    setPage(undefined);
    setSource(null);
    setHistory(null);
    if (draft)
      setDraft({
        ...draft,
        focus: "new",
        target: next ? { kind: "pin", pin: next } : { kind: "library" },
        approved: null,
      });
  }
  function directSend(
    destination: string,
    work: (signal: AbortSignal) => Promise<InputResponse>,
    done: () => void,
    failed: (reason: ReadError) => void,
  ) {
    if (!direct || !canSend || !ready || active.current || !state || saved)
      return;
    const operation = new AbortController();
    active.current = operation;
    setBusy(true);
    setProblem(undefined);
    submittingTo(destination);
    consumePin(options.pinRequest ?? 0);
    void work(operation.signal)
      .then((value) => {
        if (operation.signal.aborted) return;
        setDraft(null);
        setResult(value.lookup ? { question, answer: value.lookup } : null);
        setExchange(value.lookup ? undefined : { question, value });
        setLookupRun((n) => n + 1);
        done();
      })
      .catch((error) => {
        if (operation.signal.aborted) return;
        const reason = explain(error);
        if (reason.unauthorized) fail(reason);
        else failed(reason);
      })
      .finally(() => {
        if (active.current === operation) {
          active.current = null;
          setBusy(false);
          submittingTo(undefined);
        }
      });
  }
  function send() {
    if (!state || !canSend || !target) return;
    consumePin(options.pinRequest ?? 0);
    if (target.kind === "library") {
      if (
        !options.allowLibraryLookup ||
        (transcript && (!options.voiceInput || !approved))
      )
        return;
      run(
        (s) => lookup(s, question),
        (answer) => {
          setExchange(undefined);
          setResult({ question, answer });
          setLookupRun((n) => n + 1);
          setDraft(null);
        },
      );
      return;
    }
    const submission = transcript
      ? {
          mode: "transcript" as const,
          question,
          confirmedText: direct ? question : (draft.approved ?? ""),
        }
      : { mode: "text" as const, question };
    run(
      (s) => sendQuestion(s, state.version, target, submission),
      (next) => {
        setDraft(null);
        accept({ current: next, version: next.version });
      },
      true,
    );
  }
  function list() {
    if (!state || !canSwitch) return;
    run(
      (s) => readTopics(s, history?.items.length ?? 0),
      (next) => {
        if (
          next.version !== state.version ||
          history?.items.some((a) => next.items.some((b) => b.id === a.id))
        )
          throw new ReadError("stale", 409);
        setHistory({
          ...next,
          items: [...(history?.items ?? []), ...next.items],
        });
      },
    );
  }
  function open(item: Topic) {
    if (!history || !canSwitch || !item.available) return;
    if (direct) resetDock((n) => n + 1);
    consumePin(options.pinRequest ?? 0);
    if (
      item.current &&
      current?.dialogue?.id === item.id &&
      current.dialogue.version === item.version
    ) {
      run(
        (s) => readCurrent(s),
        (next) => {
          if (
            next.version !== history.version ||
            next.dialogue?.id !== item.id ||
            next.dialogue.version !== item.version
          )
            throw new ReadError("stale", 409);
          accept({ version: next.version, current: next });
        },
      );
      return;
    }
    run(
      (s) => openTopic(s, history.version, item),
      (next) => accept({ current: next, version: next.version }),
      true,
    );
  }
  function readPage(offset: number) {
    if (!current || !dialogue || offset < 0 || offset >= dialogue.turn_count)
      return;
    run(
      (s) => olderTurns(s, current, offset),
      (d) => setPage({ dialogue: d, offset }),
    );
  }
  function locate(hit: Turn | Cite) {
    const callback = options.onLocate;
    run(async (signal) => {
      const location =
        "number" in hit && current
          ? await resolveTurn(signal, current, hit)
          : "edition_id" in hit
            ? await resolveLookup(signal, hit)
            : null;
      if (!location || signal.aborted) throw new ReadError("stale", 409);
      if (callback) {
        if (!(await callback(location, signal)))
          throw new ReadError("stale", 409);
        return null;
      }
      return location;
    }, setSource);
  }
  return {
    ready,
    busy,
    problem,
    reload,
    dialogue: intent === "select" ? null : (page?.dialogue ?? dialogue),
    offset: intent === "select" ? 0 : (page?.offset ?? 0),
    reviewPin,
    keepDraft: () => {
      if (!reviewPin || busy) return;
      consumePin(options.pinRequest ?? 0);
      setDraft((d) => d && { ...d, approved: null });
    },
    readPage,
    focus,
    target,
    question,
    transcript,
    approved,
    edit,
    clear,
    approve,
    canSend,
    send,
    history,
    list,
    open,
    closeHistory: () => {
      if (!busy) setHistory(null);
    },
    canSwitch,
    change,
    libraryAvailable,
    result: intent === "select" ? null : result,
    locate,
    source,
    closeSource: () => setSource(null),
    hasCurrent: !!current?.dialogue,
    modelReading:
      options.modelReading === true && !reviewPin && !lookupPaused && !problem,
    direct,
    dockKey,
    fresh: () => {
      if (canSwitch) {
        change("new");
        pick({ request: options.pinRequest ?? 0, pin: null });
        resetDock((n) => n + 1);
      }
    },
    exchange: intent === "select" ? undefined : exchange,
    directSend,
    submitting,
    retarget,
    originalPin,
    sessionVersion: state?.version,
    lookupRun,
    onModelAccessLost: (error: ReadError) => fail(error),
    voiceInput: options.voiceInput === true,
    voiceKey: JSON.stringify([
      options.pinRequest,
      options.voiceContext,
      options.page,
      state?.version,
      pin?.id,
      pin?.version,
      focus,
      target?.kind,
      target?.kind === "dialogue" ? [target.id, target.version] : null,
    ]),
    acceptVoice,
    hasDraft: !!draft,
    expired,
    protectedDraft: !!saved,
    canType,
    lookupPaused,
    differentPin: !!pin && !!dialogue && dialogue.pin.id !== pin.id,
    lockedElsewhere:
      !!draft &&
      ((target?.kind === "pin" &&
        (target.pin.id !== pin?.id || target.pin.version !== pin?.version)) ||
        (target?.kind === "dialogue" && !!pin && pin.id !== target.pinId)),
    invalidPin: !!state && options.pin != null && !pin,
  };
}
