import { readSpeed } from "./readout-speed";

// Speak only on an explicit action. Never submit to a default or remote voice.
// Keep just one short utterance in the browser and discard it on a context change.
export type ReadoutStatus =
  "starting" | "playing" | "idle" | "unavailable" | "failed";
let current: (() => void) | undefined;

export function stopReadout() {
  current?.();
}

function installed(synth: SpeechSynthesis) {
  return synth
    .getVoices()
    .find(
      (voice) =>
        voice.localService === true &&
        /^(?:zh|cmn)(?:[-_]Hans)?(?:[-_]CN)?$/i.test(voice.lang) &&
        !!voice.voiceURI,
    );
}

function* phrases(text: string) {
  let line = "";
  for (const c of text) {
    // Speech engines may interpret markup. Pass only plain spoken text.
    if (c === "<" || c === ">") line += c === "<" ? "小于" : "大于";
    else if (/\p{Cc}|\p{Cf}/u.test(c)) line += " ";
    else line += c;
    if (line.length >= 120 || (line.length >= 24 && /[。！？.!?\n]/.test(c))) {
      if (line.trim()) yield line.trim();
      line = "";
    }
  }
  if (line.trim()) yield line.trim();
}

export function playLocal(
  text: string,
  signal: AbortSignal,
  report: (state: ReadoutStatus) => void,
) {
  stopReadout();
  if (signal.aborted || document.hidden || !text.trim()) return report("idle");
  let synth: SpeechSynthesis;
  try {
    synth = window.speechSynthesis;
    if (
      !synth ||
      window.top !== window ||
      typeof SpeechSynthesisUtterance !== "function" ||
      typeof synth.getVoices !== "function" ||
      typeof synth.cancel !== "function"
    ) {
      report("unavailable");
      return;
    }
    if (synth.speaking || synth.pending) {
      report("failed");
      return;
    }
  } catch {
    report("unavailable");
    return;
  }
  const parts = phrases(text);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let active: SpeechSynthesisUtterance | undefined;
  let voiceId = "";
  const hide = () => {
    if (document.hidden) stop();
  };
  const stop = () => end("idle");
  function unbind() {
    clearTimeout(timer);
    if (active) active.onend = active.onstart = active.onerror = null;
    active = undefined;
  }
  function end(state: ReadoutStatus) {
    if (current !== stop) return;
    current = undefined;
    const speaking = !!active;
    unbind();
    parts.return(undefined);
    signal.removeEventListener("abort", stop);
    document.removeEventListener("visibilitychange", hide);
    for (const event of ["pagehide", "offline", "popstate", "hashchange"])
      window.removeEventListener(event, stop);
    synth.removeEventListener?.("voiceschanged", begin);
    if (speaking) {
      try {
        synth.cancel();
      } catch {
        state = "failed";
      }
    }
    report(state);
  }
  function speak() {
    if (current !== stop) return;
    if (signal.aborted || document.hidden) return stop();
    try {
      const item = parts.next();
      if (item.done) return stop();
      const voice = installed(synth);
      if (!voice || voice.voiceURI !== voiceId) return end("unavailable");
      const phrase = new SpeechSynthesisUtterance(item.value);
      phrase.rate = readSpeed();
      phrase.voice = voice;
      phrase.lang = voice.lang;
      if (phrase.voice !== voice || !voice.localService)
        return end("unavailable");
      active = phrase;
      phrase.onstart = () => {
        if (active === phrase) report("playing");
      };
      phrase.onerror = () => {
        if (active === phrase) end("failed");
      };
      phrase.onend = () => {
        if (active !== phrase) return;
        unbind();
        queueMicrotask(speak);
      };
      timer = setTimeout(
        () => end("failed"),
        Math.ceil(65000 / Math.min(1, phrase.rate || 1)),
      );
      synth.speak(phrase);
    } catch {
      end("failed");
    }
  }
  function begin() {
    if (current !== stop || voiceId) return;
    try {
      const voice = installed(synth);
      if (!voice) return;
      voiceId = voice.voiceURI;
      clearTimeout(timer);
      synth.removeEventListener?.("voiceschanged", begin);
      speak();
    } catch {
      end("unavailable");
    }
  }
  current = stop;
  signal.addEventListener("abort", stop, { once: true });
  document.addEventListener("visibilitychange", hide);
  for (const event of ["pagehide", "offline", "popstate", "hashchange"])
    window.addEventListener(event, stop);
  report("starting");
  timer = setTimeout(() => end("unavailable"), 1800);
  synth.addEventListener?.("voiceschanged", begin);
  begin();
}
