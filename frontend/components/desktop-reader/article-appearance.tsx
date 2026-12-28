import {
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { explain, type ReadError } from "@/lib/client";
import { revoked } from "@/lib/desk-reads";
import { useAction, useWorkspace } from "../use-work";
import {
  defaults,
  loadAppearance,
  loadAppearanceDraft,
  rememberAppearanceDraft,
  saveAppearance,
  type Appearance,
} from "./appearance";
import {
  isInitial,
  defaultChanges,
  updateChanges,
  readTypography,
  saveTypography,
  serviceAppearance,
  type Typography,
} from "./typography";
import css from "./reader.module.css";

type Patch = Partial<Appearance>;
// Stacked previews share successful browser changes, never a service response
// or a reference to an article after unmount.
const readers = new Set<(value: Appearance, patch: Patch) => void>();

function same(a: Appearance, b: Appearance) {
  return (
    a.font === b.font &&
    a.size === b.size &&
    a.line === b.line &&
    a.paper === b.paper
  );
}

// A browser can start from a different style. Reaching the saved service
// value also clears that field, except for deliberate legacy resets.
function pendingForService(record: Typography | undefined, changes: Patch) {
  if (!record || isInitial(record)) return changes;
  const service = serviceAppearance(record);
  const legacy = defaultChanges(record, service);
  const pending = { ...changes };
  for (const key of Object.keys(changes) as (keyof Appearance)[]) {
    if (changes[key] === service[key] && changes[key] !== legacy[key])
      delete pending[key];
  }
  return pending;
}

export function useArticleAppearance(
  full: boolean,
  night: boolean,
  beforeApply: () => void,
) {
  const [initial] = useState(loadAppearance);
  const [value, set] = useState<Appearance>(() =>
    night ? { ...initial, paper: "dark" } : initial,
  );
  const [saved, setSaved] = useState(true);
  const [draft] = useState(() =>
    full ? loadAppearanceDraft(initial) : undefined,
  );
  const [baseline, setBaseline] = useState(draft?.baseline ?? value);
  const [changed, touch] = useState<Patch>(draft?.changed ?? {});
  const afterSubmit = useRef<Patch | undefined>(undefined);
  const edited = useRef(!!draft);
  const [record, install] = useState<Typography>();
  const [error, failed] = useState<ReadError>();
  const [attempt, retry] = useState(0);
  const [confirmed, confirm] = useState(false);
  const action = useAction();
  const { deny } = useWorkspace();
  const dirty = Object.keys(changed).length > 0;
  const apply = useCallback(
    (next: Appearance, persisted = true) => {
      beforeApply();
      setSaved(persisted);
      set(next);
    },
    [beforeApply],
  );
  const edit = useCallback(
    (next: Appearance, patch: Patch, persisted = true) => {
      edited.current = true;
      if (afterSubmit.current) Object.assign(afterSubmit.current, patch);
      touch((previous) =>
        pendingForService(
          record,
          patch === defaults && record
            ? defaultChanges(record, baseline)
            : updateChanges(baseline, previous, patch),
        ),
      );
      confirm(false);
      apply(next, persisted);
    },
    [apply, baseline, record],
  );
  useLayoutEffect(() => {
    if (full && saved && edited.current && same(loadAppearance(), value))
      rememberAppearanceDraft(baseline, changed);
  }, [full, saved, baseline, changed, value]);
  useLayoutEffect(() => {
    readers.add(edit);
    return () => {
      readers.delete(edit);
    };
  }, [edit]);
  function change(patch: Patch) {
    const next = { ...value, ...patch };
    if (!saveAppearance(next)) return edit(next, patch, false);
    for (const update of readers) update(next, patch);
  }

  const receive = useEffectEvent((data: Typography) => {
    install(data);
    // An explicit local selection (even the desktop defaults) wins on open.
    // A slow read or a conflict retry can only supply the untouched fields.
    if (isInitial(data)) return;
    const service = serviceAppearance(data);
    const remaining = pendingForService(data, changed);
    if (initial !== defaults) {
      if (same(service, value)) setBaseline(value);
      touch(remaining);
      return;
    }
    const base = { ...service, ...(night && { paper: "dark" as const }) };
    setBaseline(base);
    touch(remaining);
    const next = { ...base, ...changed };
    if (same(next, value)) return;
    const persist = edited.current && saved && same(loadAppearance(), value);
    apply(next, persist ? saveAppearance(next) : saved);
  });
  useEffect(() => {
    // Only the full reading page uses the authenticated settings service.
    // Standalone articles and catalogue previews stay browser-only.
    if (!full) return;
    const controller = new AbortController();
    const { signal } = controller;
    void readTypography(signal).then(
      (data) => {
        if (!signal.aborted) receive(data);
      },
      (reason) => {
        if (signal.aborted) return;
        const fault = explain(reason);
        if (revoked(fault)) deny(fault);
        failed(fault);
      },
    );
    return () => controller.abort();
  }, [full, attempt, deny]);

  function reload() {
    if (action.busy) return;
    action.clear();
    failed(undefined);
    install(undefined);
    confirm(false);
    retry((n) => n + 1);
  }
  function submit() {
    if (!record || action.disabled || (!dirty && !isInitial(record))) return;
    const later: Patch = {};
    afterSubmit.current = later;
    const selection = isInitial(record)
      ? value
      : { ...serviceAppearance(record), ...changed };
    void action
      .submit(
        () => saveTypography(record, selection, changed),
        (accepted) => {
          install(accepted);
          // A response acknowledges only the edit that was actually sent.
          setBaseline(value);
          const pending = pendingForService(
            accepted,
            updateChanges(value, {}, later),
          );
          touch(pending);
          confirm(!Object.keys(pending).length);
        },
      )
      .finally(() => {
        if (afterSubmit.current === later) afterSubmit.current = undefined;
      });
  }
  const different =
    !!record && !isInitial(record) && !same(value, serviceAppearance(record));
  function adopt() {
    if (!record || action.busy) return;
    const next = serviceAppearance(record);
    apply(next, saveAppearance(next));
    setBaseline(next);
    touch({});
    confirm(false);
  }
  const local = saved ? "浏览器" : "当前文章";
  function message() {
    if (action.busy) return "正在保存到本机服务…";
    if (action.error)
      return (
        (action.error.status === 409
          ? "排版版本已变化。"
          : "未能确认保存结果。") +
        "已保留" +
        local +
        "中的选择，请重新核对。"
      );
    if (error) {
      if (error.status === 404)
        return "当前服务未提供阅读排版，调整仅在" + local + "中生效。";
      if (error.unauthorized)
        return "当前会话无权同步排版，调整仅在" + local + "中生效。";
      return "未能读取本机服务的排版，调整仅在" + local + "中生效。";
    }
    if (!record) return "正在核对本机服务的排版，仍可调整正文。";
    if (dirty)
      return (
        (saved
          ? "排版草稿已保留在浏览器，尚未保存到本机服务。"
          : "当前文章中的调整尚未保存到本机服务。") +
        (isInitial(record)
          ? "首次保存会采用当前样式。"
          : "只保存本次调整的选项。")
      );
    if (confirmed)
      return (
        "排版已保存到本机服务。" + (different ? "当前仍有不同的本地选项。" : "")
      );
    if (isInitial(record)) return "本机服务还没有保存过排版。可保存当前样式。";
    if (different)
      return "当前使用本地排版，与本机服务不同。调整后可保存改动。";
    return "当前排版与本机服务一致。";
  }
  const service = full ? (
    <>
      <p className={css.hint} role={action.error || error ? "alert" : "status"}>
        {message()}
      </p>
      <div className={css.choices}>
        {error || action.error ? (
          <button type="button" onClick={reload}>
            重新核对排版
          </button>
        ) : (
          <>
            {different && !dirty && (
              <button type="button" disabled={action.busy} onClick={adopt}>
                采用服务排版
              </button>
            )}
            <button
              type="button"
              onClick={submit}
              disabled={
                !record || action.disabled || (!dirty && !isInitial(record))
              }
            >
              {action.busy ? "正在保存…" : "保存排版"}
            </button>
          </>
        )}
      </div>
    </>
  ) : undefined;
  return { value, saved, change, service };
}
