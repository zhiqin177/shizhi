// Only an explicitly selected, short recording. Never play it or give the
// model a File, its name, container metadata, or a handle to a device.
export const clipAccept =
  ".wav,.m4a,audio/wav,audio/x-wav,audio/mp4,audio/x-m4a";
const rate = 16_000;
const seconds = 20;
const bytes = 4 * 1024 * 1024;

function rejectClip(): never {
  throw Error("invalid_clip");
}

export function clipKind(file: File) {
  if (
    !file.size ||
    file.size > bytes ||
    file.name.length > 180 ||
    file.name !== file.name.trim() ||
    /[\p{Cc}\p{Cf}\p{Surrogate}/\\:]/u.test(file.name) ||
    file.name.startsWith(".")
  )
    return;
  const mime = file.type.toLowerCase();
  if (
    /\.wav$/i.test(file.name) &&
    ["", "audio/wav", "audio/wave", "audio/x-wav"].includes(mime)
  )
    return "WAV";
  if (
    /\.m4a$/i.test(file.name) &&
    ["", "audio/mp4", "audio/m4a", "audio/x-m4a"].includes(mime)
  )
    return "M4A";
}

// Check the uncompressed frame count before asking a native decoder to
// allocate the result. A RIFF tag alone does not prove this is short audio.
function wave(view: DataView) {
  if (
    view.getUint32(0) !== 0x52494646 ||
    view.getUint32(4, true) !== view.byteLength - 8 ||
    view.getUint32(8) !== 0x57415645
  )
    rejectClip();
  let frame = 0;
  let perSecond = 0;
  let payload = 0;
  let count = 0;
  for (let start = 12; start < view.byteLength;) {
    const type = view.getUint32(start);
    const size = view.getUint32(start + 4, true);
    const body = start + 8;
    start = body + size + (size % 2);
    if (start > view.byteLength || ++count > 1024) rejectClip();
    if (type === 0x666d7420) {
      // fmt
      if (size < 16 || frame) rejectClip();
      const format = view.getUint16(body, true);
      const channels = view.getUint16(body + 2, true);
      const hz = view.getUint32(body + 4, true);
      const bits = view.getUint16(body + 14, true);
      frame = (channels * bits) / 8;
      perSecond = hz * frame;
      if (
        (format !== 1 && format !== 3) ||
        (channels !== 1 && channels !== 2) ||
        ![8, 16, 24, 32].includes(bits) ||
        hz < 8000 ||
        hz > 192000 ||
        view.getUint32(body + 8, true) !== perSecond ||
        view.getUint16(body + 12, true) !== frame
      )
        rejectClip();
    } else if (type === 0x64617461) {
      // data
      if (payload || !size) rejectClip();
      payload = size;
    }
  }
  if (!frame || !payload || payload % frame || payload > perSecond * seconds)
    rejectClip();
}

// Require one audio track and a bounded duration before decoding a compressed
// container. Reject fragmented, unbounded and mixed video/audio containers.
function m4a(view: DataView) {
  function box(
    [from, end]: [number, number],
    target: number,
  ): [number, number] {
    let found: [number, number] | undefined;
    let count = 0;
    while (from < end) {
      const size = view.getUint32(from);
      if (size < 8 || from + size > end || ++count > 1024) rejectClip();
      const type = view.getUint32(from + 4);
      if (type === 0x6d6f6f66 || type === 0x6d766578) rejectClip(); // moof, mvex
      if (type === target) {
        if (found) rejectClip();
        found = [from + 8, from + size];
      }
      from += size;
    }
    return found ?? rejectClip();
  }
  if (view.getUint32(4) !== 0x66747970) rejectClip(); // ftyp
  const movie = box([0, view.byteLength], 0x6d6f6f76); // moov
  const track = box(movie, 0x7472616b); // trak
  const media = box(track, 0x6d646961); // mdia
  const [handler, end] = box(media, 0x68646c72); // hdlr
  if (handler + 12 > end || view.getUint32(handler + 8) !== 0x736f756e)
    rejectClip(); // soun
  const [header, limit] = box(media, 0x6d646864); // mdhd
  const version = view.getUint8(header);
  if (version > 1 || header + (version ? 32 : 20) > limit) rejectClip();
  const scale = view.getUint32(header + (version ? 20 : 12));
  const duration = version
    ? Number(view.getBigUint64(header + 24))
    : view.getUint32(header + 16);
  if (!duration || !scale || duration > seconds * scale) rejectClip();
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

function mono(audio: Decoded, signal: AbortSignal) {
  const { length, numberOfChannels } = audio;
  if (
    !Number.isSafeInteger(length) ||
    length <= 0 ||
    length > rate * seconds ||
    audio.sampleRate !== rate ||
    (numberOfChannels !== 1 && numberOfChannels !== 2)
  )
    rejectClip();
  const left = audio.getChannelData(0);
  const right = numberOfChannels === 2 ? audio.getChannelData(1) : left;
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
    for (let i = 0; i < length; i++) {
      const sample = (left[i] + right[i]) / 2;
      if (!Number.isFinite(sample)) rejectClip();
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

export async function readClip(
  file: File,
  signal: AbortSignal,
  decode: DecodeClip,
) {
  signal.throwIfAborted();
  const kind = clipKind(file);
  if (!kind) rejectClip();
  const raw = await file.arrayBuffer();
  try {
    signal.throwIfAborted();
    if (raw.byteLength !== file.size || raw.byteLength < 44) rejectClip();
    const view = new DataView(raw);
    if (kind === "M4A") m4a(view);
    else wave(view);
    const audio = await decode(raw);
    try {
      signal.throwIfAborted();
      return mono(audio, signal);
    } finally {
      for (let i = 0; i < audio.numberOfChannels; i++)
        audio.getChannelData(i).fill(0);
    }
  } finally {
    // A real decoder may have transferred the buffer already.
    if (raw.byteLength) new Uint8Array(raw).fill(0);
  }
}
