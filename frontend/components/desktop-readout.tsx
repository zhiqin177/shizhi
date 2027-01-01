"use client";

import { type ComponentProps, useSyncExternalStore } from "react";
import { inputChange } from "@/lib/voice-input";
import { readOutput, sameOutput, type VoiceOutput } from "@/lib/qwen-voice";
import { LocalReadout as Local } from "./local-readout";
import { QwenButton } from "./qwen-button";

// All visible passages and replies use the same local setting, never one
// request per paragraph. No text, recording or credential enters this store.
let current: VoiceOutput | undefined;
let request: AbortController | undefined;
let channel: BroadcastChannel | undefined;
const listeners = new Set<() => void>();
const snapshot = () => current;
const none = () => undefined;
const ignore = () => () => {};
function update(next?: VoiceOutput) {
  if (current && next && sameOutput(current, next)) return;
  current = next;
  listeners.forEach((fn) => fn());
}
function refresh() {
  request?.abort();
  const task = new AbortController();
  request = task;
  void readOutput(task.signal).then(
    (next) => {
      if (!task.signal.aborted) update(next);
    },
    () => {
      if (!task.signal.aborted) update();
    },
  );
}
function invalidate() {
  update();
  refresh();
}
function subscribe(fn: () => void) {
  listeners.add(fn);
  if (listeners.size === 1) {
    window.addEventListener(inputChange, invalidate);
    window.addEventListener("focus", refresh);
    try {
      channel = new BroadcastChannel("shizhi.voice.permission.v1");
      channel.onmessage = invalidate;
    } catch {
      // The server checks the saved destination again on preview, dispatch and return.
    }
    refresh();
  }
  return () => {
    listeners.delete(fn);
    if (listeners.size) return;
    request?.abort();
    request = undefined;
    current = undefined;
    window.removeEventListener(inputChange, invalidate);
    window.removeEventListener("focus", refresh);
    channel?.close();
    channel = undefined;
  };
}

export function LocalReadout({
  desktop = true,
  ...props
}: ComponentProps<typeof Local> & { desktop?: boolean }) {
  const enabled = desktop && !!props.text.trim();
  const route = useSyncExternalStore(
    enabled ? subscribe : ignore,
    enabled ? snapshot : none,
    none,
  );
  if (!route || route.service === "local") return <Local {...props} />;
  const online = (
    <QwenButton
      key={route.revision + ":" + props.scope}
      className={props.className}
      text={props.text}
      title={route.legacy ? "千问朗读" : (props.title ?? "朗读回答")}
      signal={props.signal}
      output={route}
    />
  );
  return route.legacy ? (
    <>
      <Local {...props} />
      {online}
    </>
  ) : (
    <>
      {online}
      <Local {...props} title="本机朗读" />
    </>
  );
}
