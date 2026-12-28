import {
  captureWave,
  captureWaveAvailable,
  listenOffline,
  offlineSpeechAvailable,
} from "@/lib/offline-speech";
import { offlineDecode } from "./local-clip";
import {
  browserModel,
  LocalFailure,
  questionSchema,
  ready,
  transcribe,
} from "./local-model";

type Mode = "speech" | "audio";
export type LocalSupport = { audio: boolean; text: boolean; live?: Mode };

export async function localSupport(signal: AbortSignal): Promise<LocalSupport> {
  const model = browserModel();
  const [text, audio, speech] = await Promise.all([
    ready(model, "text", signal),
    typeof OfflineAudioContext === "function" && ready(model, "audio", signal),
    offlineSpeechAvailable(signal),
  ]);
  signal.throwIfAborted();
  return {
    text,
    audio,
    live: speech
      ? "speech"
      : audio && captureWaveAvailable()
        ? "audio"
        : undefined,
  };
}

// Neither recorder receives the article or a device credential. The result
// is always an editable draft. Asking, quoting or looking up text is separate.
export async function voiceDraft(
  mode: Mode,
  signal: AbortSignal,
  started: (stop: () => void) => void,
  processing: () => void,
) {
  signal.throwIfAborted();
  let text: string;
  if (mode === "speech") {
    const input = listenOffline(signal, () => started(input.stop));
    text = await input.result;
  } else {
    const model = browserModel();
    const supported = mode === "audio" && (await ready(model, "audio", signal));
    signal.throwIfAborted();
    if (!supported) throw new LocalFailure("unavailable");
    const input = captureWave(signal, () => started(input.stop));
    const sample = await input.result;
    signal.throwIfAborted();
    processing();
    text = await transcribe(model, sample, offlineDecode, signal);
  }
  signal.throwIfAborted();
  if (!questionSchema.safeParse(text).success)
    throw new LocalFailure("invalid");
  return text;
}
