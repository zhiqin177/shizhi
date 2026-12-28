// Both selected audio and fresh, in-memory recordings are normalized to
// anonymous mono PCM. Never pass a file name, container or device to a model.
const rate = 16_000;
export const seconds = 20;
export const bytes = 4 * 1024 * 1024;
const maxFrames = seconds * rate;
// Only a live MediaRecorder stopped by this page can have codec / stop
// latency at the boundary. Allow 128 ms at the decoder, never in output.
const liveTailFrames = 2048;
export class RecordingOverrun extends Error {}

export function rejectClip(): never {
  throw Error("invalid_clip");
}

type Decoded = Pick<
  AudioBuffer,
  "length" | "numberOfChannels" | "sampleRate" | "getChannelData"
>;
export type DecodeClip = (raw: ArrayBuffer) => Promise<Decoded>;

// OfflineAudioContext has no device destination. The browser resamples to
// 16 kHz. Supply only mono PCM samples in an anonymous WAV blob.
export const offlineDecode: DecodeClip = (raw) =>
  new OfflineAudioContext(1, 1, rate).decodeAudioData(raw);

function mono(audio: Decoded, signal: AbortSignal, live: boolean) {
  const { length: frames, numberOfChannels } = audio;
  if (
    !Number.isSafeInteger(frames) ||
    frames <= 0 ||
    audio.sampleRate !== rate ||
    (numberOfChannels !== 1 && numberOfChannels !== 2)
  )
    rejectClip();
  if (frames > maxFrames) {
    if (!live) rejectClip();
    if (frames > maxFrames + liveTailFrames) throw new RecordingOverrun();
  }
  const length = Math.min(frames, maxFrames);
  const left = audio.getChannelData(0);
  const right = numberOfChannels === 2 ? audio.getChannelData(1) : left;
  if (left.length !== frames || right.length !== frames) rejectClip();
  const wav = new DataView(new ArrayBuffer(44 + 2 * length));
  wav.setUint32(0, 0x52494646); // RIFF
  wav.setUint32(4, wav.byteLength - 8, true);
  wav.setUint32(8, 0x57415645); // WAVE
  wav.setUint32(12, 0x666d7420); // fmt
  wav.setUint32(16, 16, true);
  wav.setUint16(20, 1, true);
  wav.setUint16(22, 1, true);
  wav.setUint32(24, rate, true);
  wav.setUint32(28, 2 * rate, true);
  wav.setUint16(32, 2, true);
  wav.setUint16(34, 16, true);
  wav.setUint32(36, 0x64617461); // data
  wav.setUint32(40, 2 * length, true);
  try {
    let voiced = false;
    for (let i = 0; i < frames; i++) {
      const sample = (left[i] + right[i]) / 2;
      if (!Number.isFinite(sample)) rejectClip();
      // Check the tail too, but it cannot supply voice or enter the WAV.
      if (i >= length) continue;
      if (Math.abs(sample) > 0.0001) voiced = true;
      wav.setInt16(
        44 + i * 2,
        Math.max(-32768, Math.min(32767, sample * 32768)),
        true,
      );
    }
    if (!voiced) rejectClip();
    signal.throwIfAborted();
    return new Blob([wav], { type: "audio/wav" });
  } finally {
    new Uint8Array(wav.buffer).fill(0);
  }
}

export function normalizeWave(
  raw: ArrayBuffer,
  signal: AbortSignal,
  decode: DecodeClip,
) {
  return normalize(raw, signal, decode, false);
}

export function normalizeRecording(raw: ArrayBuffer, signal: AbortSignal) {
  return normalize(raw, signal, offlineDecode, true);
}

async function normalize(
  raw: ArrayBuffer,
  signal: AbortSignal,
  decode: DecodeClip,
  live: boolean,
) {
  signal.throwIfAborted();
  const audio = await decode(raw);
  try {
    signal.throwIfAborted();
    return mono(audio, signal, live);
  } finally {
    for (let i = 0; i < audio.numberOfChannels; i++)
      audio.getChannelData(i).fill(0);
  }
}
