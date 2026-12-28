"use client";

import { useEffect, useRef, useState } from "react";
import {
  locationDestination,
  promptLocations,
  storeLocations,
  sameLocations,
} from "@/lib/scan-locations";
import {
  decision,
  discoveryView,
  write,
  type DiscoveryView,
  type ScanLocation,
} from "@/lib/operations";
import { stamp } from "@/lib/today";
import { ReadError } from "@/lib/client";
import { useAction, useRead } from "./use-work";
import {
  ArrowsClockwise,
  ArrowRight,
  Check,
  Laptop,
  ShieldCheck,
} from "./icons";

const places: { key: ScanLocation; title: string }[] = [
  { key: "system", title: "所有用户的应用程序" },
  { key: "personal", title: "我的应用程序" },
  { key: "commands", title: "常用命令行工具" },
];
const defaults: ScanLocation[] = ["system", "personal", "commands"];

type Props = {
  version: number;
  view?: DiscoveryView;
  summary?: string;
  onChange?: (result: DiscoveryView, show: boolean) => void;
  onChoose?: () => void;
  onConnect?: () => void;
  classify?: boolean;
  onPending?: (busy: boolean) => void;
  onRecheck: () => void;
};

type Intent = "enable" | "disable" | "save" | "locations" | "refresh" | "skip";
const progress = {
  enable: "正在扫描所选位置…",
  disable: "正在关闭扫描…",
  save: "正在更新范围并扫描…",
  locations: "正在保存位置，扫描保持关闭…",
  refresh: "正在重新扫描…",
  skip: "正在保存…",
};

export function ScanConsent(props: Props) {
  if (!props.view && props.version > 1) return <ExistingPrompt {...props} />;
  return <ScanOptions {...props} />;
}

function ExistingPrompt(props: Props) {
  const prior = useRead("prompt:locations:" + props.version, (signal) =>
    promptLocations(props.version, signal),
  );
  if (prior.error)
    return (
      <div className="scan-error" role="alert">
        扫描范围已变化或暂时无法核对。
        <button type="button" className="text-link" onClick={props.onRecheck}>
          查看当前状态
        </button>
      </div>
    );
  if (!prior.data) return <p role="status">正在读取已保存的位置…</p>;
  return <ScanOptions {...props} preselected={prior.data} />;
}

function ScanOptions({
  version,
  view,
  summary,
  onChange,
  onChoose,
  onConnect,
  classify,
  onPending,
  onRecheck,
  preselected,
}: Props & { preselected?: ScanLocation[] }) {
  const action = useAction();
  const [skipped, setSkipped] = useState(false);
  const [intent, setIntent] = useState<Intent>();
  const enabled = !!view?.scan_enabled;
  const scanned = !!view?.scanned_at;
  const [show, setShow] = useState(!enabled);
  const saved = view?.scan_locations.length
    ? view.scan_locations
    : (preselected ?? defaults);
  const [selected, setSelected] = useState<ScanLocation[]>(saved);
  const dirty = !sameLocations(saved, selected);
  const canStore =
    !!view &&
    !!onChange &&
    !enabled &&
    !sameLocations(view.scan_locations, selected);
  const panel = useRef<HTMLElement>(null);
  const inSources = !!view && !!onChoose;
  useEffect(() => {
    if (!inSources) return;
    function follow() {
      const target = locationDestination(new URL(window.location.href));
      if (!target || !panel.current) return;
      setShow(true);
      panel.current.scrollIntoView({ block: "start" });
      panel.current.focus({ preventScroll: true });
      window.history.replaceState(window.history.state, "", target);
    }
    const frame = window.requestAnimationFrame(follow);
    window.addEventListener("hashchange", follow);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("hashchange", follow);
    };
  }, [inSources]);
  const unavailable = selected.length === 0;
  const count = view?.apps.length || 0;
  const choices = places
    .filter((p) => saved.includes(p.key))
    .map((p) => p.title)
    .join("、");
  if (skipped) return null;
  function select(choice: Intent) {
    if (action.disabled) return;
    const enable = choice === "enable" || choice === "save";
    if (enable && unavailable) return;
    if (choice === "locations") {
      if (!canStore || unavailable) return;
      if (
        (scanned || count > 0) &&
        !window.confirm(
          "保存新位置会清除上次发现的应用清单，已接入的来源、同步和资料保留。确认只保存位置并保持扫描关闭？",
        )
      )
        return;
    }
    setIntent(choice);
    onPending?.(true);
    void action
      .submit(
        async () => {
          if (choice === "locations") {
            if (!view || !canStore) throw new ReadError("stale", 409);
            return storeLocations(view, version, selected);
          }
          const input = decision({ version });
          if (choice === "skip")
            return write("discovery", discoveryView, "PATCH", input);
          if (choice === "refresh")
            return write("discovery/rescan", discoveryView, "POST", input);
          const locations = enable ? selected : saved;
          const next = await write("discovery/scan", discoveryView, "PUT", {
            ...input,
            enabled: enable,
            locations,
          });
          if (
            next.scan_enabled !== enable ||
            next.scan_locations.length !== locations.length ||
            !locations.every((v) => next.scan_locations.includes(v))
          )
            throw new ReadError("stale");
          return next;
        },
        (result) => {
          if (choice === "skip") {
            setSkipped(result.dismissed);
            return;
          }
          if (onChange) {
            onChange(
              result,
              choice === "enable" && !scanned && result.apps.length > 0,
            );
            if (choice !== "refresh") {
              setShow(!result.scan_enabled);
              setSelected(result.scan_locations);
            }
          } else {
            window.location.assign(
              result.apps.length ? "/sources#discover" : "/sources",
            );
          }
        },
      )
      .finally(() => onPending?.(false));
  }
  return (
    <section
      className={
        "scan-permission" +
        (view ? " on-sources" : "") +
        (scanned ? " discover-panel" : "")
      }
      ref={panel}
      id={inSources ? "scan-locations" : undefined}
      tabIndex={inSources ? -1 : undefined}
      aria-label="扫描许可"
      aria-busy={action.busy}
    >
      <div className="scan-badge">
        <Laptop size={23} aria-hidden />
      </div>
      <div className="scan-body">
        <div className="scan-head">
          <h2>扫描本机 AI 应用</h2>
          <div className="scan-state">
            {enabled ? "已开启" : "已关闭"}
            <button
              type="button"
              className="source-switch"
              role="switch"
              aria-label="扫描本机 AI 应用"
              aria-checked={enabled}
              onClick={() => select(enabled ? "disable" : "enable")}
              disabled={action.disabled || (!enabled && unavailable)}
            >
              <span />
            </button>
          </div>
        </div>
        {show ? (
          <div>
            <p>
              开启时立即扫描，以后每次启动拾知时检查所选位置。只识别应用名称、标识和图标，不会打开聊天或文档。
            </p>
            <div className="scan-places" role="group" aria-label="扫描范围">
              {places.map(({ key, title }) => {
                const checked = selected.includes(key);
                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={checked}
                    disabled={action.disabled}
                    onClick={() =>
                      setSelected(
                        places
                          .filter((p) =>
                            p.key === key ? !checked : selected.includes(p.key),
                          )
                          .map((p) => p.key),
                      )
                    }
                  >
                    <span aria-hidden>
                      {checked && <Check size={14} weight="bold" />}
                    </span>
                    {title}
                  </button>
                );
              })}
            </div>
            <div className="scan-local">
              <ShieldCheck size={17} aria-hidden />
              {unavailable
                ? "请至少选择一个位置。"
                : enabled && dirty
                  ? "保存前仍按原范围扫描。"
                  : "清单仅保存在本机。读取资料需另行确认。"}
            </div>
            {!enabled && view && onChange && (
              <div className="scan-decisions">
                <button
                  type="button"
                  className="work-button"
                  disabled={action.disabled || !canStore || unavailable}
                  onClick={() => select("locations")}
                >
                  保存位置，保持关闭
                </button>
                <small>不启动扫描，也不改变已授权来源。</small>
              </div>
            )}
            {enabled && (
              <div className="scan-decisions">
                <button
                  type="button"
                  className="work-button"
                  disabled={action.disabled || !dirty || unavailable}
                  onClick={() => select("save")}
                >
                  保存并扫描
                </button>
                <button
                  type="button"
                  className="text-link"
                  disabled={action.busy}
                  onClick={() => {
                    setSelected(saved);
                    setShow(false);
                  }}
                >
                  取消
                </button>
              </div>
            )}
          </div>
        ) : (
          <div className="scan-current">
            <p>每次启动检查{choices}。读取新资料需另行确认。</p>
            <button
              type="button"
              className="text-link"
              onClick={() => setShow(true)}
              disabled={action.busy}
            >
              调整范围
            </button>
          </div>
        )}
        {scanned && view && (
          <div className="scan-results">
            <div>
              <h3>
                {count
                  ? "发现 " + count + " 个本机 AI 应用"
                  : view.partial
                    ? "暂时无法确认有哪些应用"
                    : "所选位置未发现 AI 应用"}
              </h3>
              <p>
                {count
                  ? summary
                  : classify
                    ? "可先手动添加应用并选择用途。"
                    : "可手动指定一个导出文件或专用文件夹。"}
              </p>
              <small>
                {!enabled && "保留上次结果，已接入来源的同步不变。"}
                {intent === "refresh" && !action.busy && !action.error
                  ? "已重新扫描"
                  : "上次扫描"}{" "}
                · {stamp(view.scanned_at)}
                {view.partial && " · 部分位置不可用，结果可能不完整。"}
              </small>
            </div>
            <div className="disc-commands">
              {enabled && (
                <button
                  type="button"
                  className="text-link"
                  disabled={action.disabled || dirty}
                  onClick={() => select("refresh")}
                >
                  <ArrowsClockwise
                    size={17}
                    className={action.busy ? "spin" : ""}
                    aria-hidden
                  />
                  重新扫描
                </button>
              )}
              {onChoose && (
                <button
                  type="button"
                  className="work-button"
                  onClick={onChoose}
                  disabled={action.busy}
                >
                  {count ? "选择应用" : "手动添加"}
                  <ArrowRight size={17} aria-hidden />
                </button>
              )}
            </div>
          </div>
        )}
        {!scanned && (!view || onChoose) && (
          <div className="scan-bottom">
            {view ? (
              <button
                type="button"
                className="text-link"
                disabled={action.busy}
                onClick={onChoose}
              >
                手动添加
              </button>
            ) : (
              <>
                <button
                  type="button"
                  className="text-link"
                  disabled={action.disabled}
                  onClick={() => select("skip")}
                >
                  暂时跳过
                </button>
                <small>稍后可在「资料来源」开启。</small>
              </>
            )}
          </div>
        )}
        {onConnect && (
          <button
            type="button"
            className="text-link"
            disabled={action.disabled}
            onClick={onConnect}
          >
            直接连接导出文件或资料夹
          </button>
        )}
        <div role="status" className="scan-progress">
          {action.busy && intent
            ? progress[intent]
            : intent === "locations" && !action.error && !canStore && !enabled
              ? "位置已保存，扫描仍关闭。"
              : ""}
        </div>
        {action.error && (
          <div className="scan-error" role="alert">
            {action.error.message}{" "}
            <button
              type="button"
              className="text-link"
              onClick={() => {
                action.clear();
                onRecheck();
              }}
            >
              查看当前状态
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
