import {
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { ReadError } from "@/lib/client";
import { stopReadout } from "@/lib/local-readout";
import { captureWaveAvailable } from "@/lib/offline-speech";
import { dictate, prepareVoice, readVoice, voiceMessage } from "@/lib/voice";
import {
  inputChange,
  readInput,
  sameInput,
  transcribeInput,
  type VoiceInput,
} from "@/lib/voice-input";

type Recording = {
  scope: string;
  started: number;
} & (
  | { phase: "opening"; route?: VoiceInput }
  | { phase: "live" | "stopped" | "working"; route: VoiceInput }
);
const quiet = () => Array<number>(26).fill(0);

export function useInputVoice(
  scope: string,
  onDraft: (text: string) => void,
  notice: (msg: string) => void,
  accessLost: (err: ReadError) => void,
) {
  const [route, setRoute] = useState<VoiceInput>();
  const [record, setRecord] = useState<Recording>();
  const [levels, update] = useState(quiet);
  const [seconds, tick] = useState(0);
  const op = useRef<AbortController | null>(null);
  const end = useRef<(() => void) | null>(null);
  const live = record?.scope === scope ? record : undefined;
  if (record && !live) setRecord(undefined);

  const inform = useEffectEvent(notice);
  const denied = useEffectEvent(accessLost);
  const deliver = useRef<(text: string) => void>(onDraft);
  useLayoutEffect(() => {
    deliver.current = onDraft;
  });
  function abort() {
    op.current?.abort();
    op.current = null;
    end.current = null;
  }
  function cancel() {
    abort();
    setRecord(undefined);
    notice("已取消录音，草稿未变。");
  }
  function finish() {
    const stop = end.current;
    if (!stop) return;
    end.current = null;
    stop();
  }
  useLayoutEffect(() => {
    return abort;
  }, [scope]);
  useEffect(() => {
    let pending: AbortController | undefined;
    function refresh() {
      pending?.abort();
      const task = new AbortController();
      pending = task;
      void readInput(task.signal).then(
        (next) => {
          if (!task.signal.aborted) setRoute(next);
        },
        (error) => {
          if (
            !task.signal.aborted &&
            error instanceof ReadError &&
            error.status === 401
          )
            denied(error);
        },
      );
    }
    function changed() {
      if (op.current) {
        abort();
        setRecord(undefined);
        inform("语音设置已变化，已停止这次输入。");
      }
      refresh();
    }
    refresh();
    window.addEventListener("focus", refresh);
    window.addEventListener(inputChange, changed);
    let channel: BroadcastChannel | undefined;
    try {
      channel = new BroadcastChannel("shizhi.voice.permission.v1");
      channel.onmessage = changed;
    } catch {
      // The route and microphone revision are checked again on every dispatch.
    }
    return () => {
      channel?.close();
      pending?.abort();
      window.removeEventListener("focus", refresh);
      window.removeEventListener(inputChange, changed);
    };
  }, [scope]);
  const started = live?.started;
  const phase = live?.phase;
  useEffect(() => {
    if (!phase) return;
    const id =
      phase === "live" && started
        ? window.setInterval(() => {
            tick(
              Math.min(20, Math.floor((performance.now() - started) / 1000)),
            );
          }, 250)
        : undefined;
    const key = (e: KeyboardEvent) => {
      if (
        e.isComposing ||
        e.repeat ||
        e.altKey ||
        e.ctrlKey ||
        e.metaKey ||
        e.shiftKey ||
        e.keyCode === 229
      )
        return;
      if (e.key === "Escape" || e.key === "Enter") {
        e.preventDefault();
        e.stopPropagation();
        if (e.key === "Enter") {
          if (
            (e.target as HTMLElement | null)?.closest?.("[data-cancel-audio]")
          ) {
            abort();
            setRecord(undefined);
            inform("已取消录音，草稿未变。");
          } else finish();
        } else {
          abort();
          setRecord(undefined);
          inform("已取消录音，草稿未变。");
        }
      }
    };
    window.addEventListener("keydown", key, true);
    return () => {
      clearInterval(id);
      window.removeEventListener("keydown", key, true);
    };
  }, [phase, started]);

  async function start() {
    if (op.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    op.current = controller;
    stopReadout();
    tick(0);
    update(quiet());
    notice("");
    setRecord({ scope, phase: "opening", route, started: 0 });
    try {
      const [g, current] = await Promise.all([
        readVoice(signal),
        readInput(signal),
      ]);
      signal.throwIfAborted();
      setRoute(current);
      if (!g.enabled) {
        notice("请先在「权限管理」中允许使用麦克风。");
        return;
      }
      if (
        current.effective !== "local" &&
        (!route || !sameInput(route, current))
      ) {
        throw new ReadError("stale", 409);
      }
      setRecord({ scope, phase: "opening", route: current, started: 0 });
      const remote = current.effective !== "local";
      if (remote && !captureWaveAvailable())
        throw new ReadError("voice_device");
      const engine = remote ? "mac" : await prepareVoice(g, signal);
      signal.throwIfAborted();
      let explicit = false;
      let fallback = false;
      function working() {
        if (!signal.aborted)
          setRecord({ scope, phase: "working", route: current, started: 0 });
      }
      const text = await dictate(
        g,
        engine,
        signal,
        (stop) => {
          if (signal.aborted) return;
          end.current = () => {
            explicit = true;
            stop();
          };
          setRecord({
            scope,
            phase: "live",
            route: current,
            started: performance.now(),
          });
        },
        () => {
          if (!remote || explicit) working();
        },
        {
          meter: (level) => {
            if (!signal.aborted) update((list) => [...list.slice(1), level]);
          },
          convert: remote
            ? async (file, active) => {
                // The duration limit stops recording. It is never consent to send audio.
                if (!explicit) {
                  active.throwIfAborted();
                  tick(20);
                  setRecord({
                    scope,
                    phase: "stopped",
                    route: current,
                    started: 0,
                  });
                  await new Promise<void>((resolve, reject) => {
                    const drop = () => reject(new ReadError("voice_off", 403));
                    active.addEventListener("abort", drop, { once: true });
                    end.current = () => {
                      active.removeEventListener("abort", drop);
                      resolve();
                    };
                  });
                  working();
                }
                active.throwIfAborted();
                const out = await transcribeInput(current, g, file, active);
                fallback = out.fallback;
                return out.text;
              }
            : undefined,
        },
      );
      if (!signal.aborted && op.current === controller) {
        deliver.current(text);
        notice(fallback ? "模型暂不可用，已在本机转写。" : "");
      }
    } catch (error) {
      if (!signal.aborted && op.current === controller) {
        if (error instanceof ReadError && error.status === 401)
          accessLost(error);
        else notice(voiceMessage(error));
      }
    } finally {
      if (op.current === controller) {
        controller.abort();
        op.current = null;
        end.current = null;
        setRecord(undefined);
      }
    }
  }
  return { record: live, route, start, cancel, stop: finish, seconds, levels };
}
