import { useLayoutEffect, useRef, useState } from "react";
import { playLocal, type ReadoutStatus } from "@/lib/local-readout";

export function LocalReadout({
  text,
  title = "朗读回答",
  className,
  scope,
  signal,
}: {
  text: string;
  title?: string;
  className: string;
  scope?: string;
  signal?: AbortSignal;
}) {
  const [status, set] = useState<ReadoutStatus>("idle");
  const active = useRef<AbortController | null>(null);
  useLayoutEffect(() => {
    const invalidate = () => active.current?.abort();
    signal?.addEventListener("abort", invalidate, { once: true });
    return () => {
      signal?.removeEventListener("abort", invalidate);
      invalidate();
    };
  }, [scope, signal, text]);

  function toggle() {
    if (active.current) {
      active.current.abort();
      return;
    }
    if (signal?.aborted) return;
    const current = new AbortController();
    active.current = current;
    playLocal(text, current.signal, (next) => {
      if (active.current !== current) return;
      if (next !== "playing" && next !== "starting") active.current = null;
      set(next);
    });
  }
  const on = status === "starting" || status === "playing";
  return (
    <>
      <button
        type="button"
        className={className}
        onClick={toggle}
        aria-pressed={on}
        title="只用此设备已有的本机中文语音"
      >
        {on ? "停止朗读" : title}
      </button>
      {(status === "unavailable" || status === "failed") && (
        <small role="status">
          {status === "unavailable"
            ? "浏览器未提供本机中文语音，未使用在线朗读。"
            : "本次朗读已停止。请稍后重试。"}
        </small>
      )}
    </>
  );
}
