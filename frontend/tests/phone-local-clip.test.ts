// @vitest-environment node
// Synthetic in-memory containers and a fake decoder. No real audio or signals.
import { afterEach, describe, expect, it, vi } from "vitest";
import { clipKind, readClip, type DecodeClip } from "@/phone/local-clip";
import { ask, transcribe, type LocalModel } from "@/phone/local-model";

const audio = (name = "fixture.wav", mime = "audio/wav") => {
  const bytes = new ArrayBuffer(52);
  const wav = new DataView(bytes);
  wav.setUint32(0, 0x52494646);
  wav.setUint32(4, 44, true);
  wav.setUint32(8, 0x57415645);
  wav.setUint32(12, 0x666d7420);
  wav.setUint32(16, 16, true);
  wav.setUint16(20, 1, true);
  wav.setUint16(22, 1, true);
  wav.setUint32(24, 16000, true);
  wav.setUint32(28, 32000, true);
  wav.setUint16(32, 2, true);
  wav.setUint16(34, 16, true);
  wav.setUint32(36, 0x64617461);
  wav.setUint32(40, 8, true);
  wav.setInt16(44, 16384, true);
  return new File([bytes], name, { type: mime });
};

function compressed(track = "soun", duration = 20) {
  const box = (name: string, ...children: Uint8Array[]) => {
    const out = new Uint8Array(
      8 + children.reduce((total, b) => total + b.length, 0),
    );
    new DataView(out.buffer).setUint32(0, out.length);
    out.set(new TextEncoder().encode(name), 4);
    let index = 8;
    for (const child of children) {
      out.set(child, index);
      index += child.length;
    }
    return out;
  };
  const header = new Uint8Array(20);
  new DataView(header.buffer).setUint32(12, 16000);
  new DataView(header.buffer).setUint32(16, 16000 * duration);
  const media = box(
    "mdia",
    box("hdlr", new Uint8Array(8), new TextEncoder().encode(track)),
    box("mdhd", header),
  );
  return new File(
    [
      box("ftyp", new Uint8Array(12)),
      box("moov", box("trak", media)),
      box("mdat", new Uint8Array(32)),
    ],
    "测试.M4A",
    { type: "audio/mp4" },
  );
}

function decoded(length = 4) {
  const left = new Float32Array(length).fill(0.25);
  const right = new Float32Array(length).fill(0.75);
  return {
    length,
    sampleRate: 16000,
    numberOfChannels: 2,
    getChannelData: (index: number) => (index === 0 ? left : right),
  };
}
type Session = Awaited<ReturnType<LocalModel["create"]>>;
function mocks() {
  const prompt = vi.fn<Session["prompt"]>(
    async () => '{"text":"  虚构问题  "}',
  );
  const destroy = vi.fn();
  const decode = vi.fn<DecodeClip>(async () => decoded());
  const model = {
    availability: vi.fn<LocalModel["availability"]>(async () => "available"),
    create: vi.fn<LocalModel["create"]>(async () => ({ prompt, destroy })),
  };
  return { model, decode, prompt, destroy };
}

const signal = () => new AbortController().signal;
afterEach(() => vi.useRealTimers());

describe("bounded offline audio files", () => {
  it.each([
    ["空白", new File([], "empty.wav")],
    ["过大", new File([new Uint8Array(4 * 1024 * 1024 + 1)], "long.wav")],
    ["路径", audio("file/name.wav")],
    ["反斜线", audio("file\\name.wav")],
    ["双向控制", audio("file\u202ename.wav")],
    ["隐藏", audio(".file.wav")],
    ["双扩展", audio("file.wav.js")],
    ["过长", audio("f".repeat(180) + ".wav")],
    ["其他类型", audio("file.wav", "text/html")],
    ["不匹配", audio("file.wav", "audio/mp4")],
  ])("rejects %s before reading bytes", async (_, file) => {
    const bytes = vi.spyOn(file, "arrayBuffer");
    const { model, decode } = mocks();
    expect(clipKind(file)).toBeUndefined();
    await expect(
      transcribe(model, file, decode, signal()),
    ).rejects.toMatchObject({ reason: "clip" });
    expect(bytes).not.toHaveBeenCalled();
    expect(decode).not.toHaveBeenCalled();
    expect(model.create).not.toHaveBeenCalled();
  });
  it.each([
    [
      "fake WAV",
      new File([new Uint8Array(80)], "fake.wav", { type: "audio/wav" }),
    ],
    ["fake M4A", audio("fake.m4a", "audio/mp4")],
    ["video track", compressed("vide")],
    ["excess duration", compressed("soun", 21)],
    ["empty duration", compressed("soun", 0)],
    ["bad container", new File([new Uint8Array(80)], "test.m4a")],
  ])("rejects %s before decoding", async (_, file) => {
    const { model, decode } = mocks();
    await expect(
      transcribe(model, file, decode, signal()),
    ).rejects.toMatchObject({ reason: "clip" });
    expect(decode).not.toHaveBeenCalled();
    expect(model.availability).not.toHaveBeenCalled();
  });
  it.each(["size", "channels", "format", "sizeOfFrame", "duration"])(
    "refuses forged or oversized WAVE %s before decode",
    async (failure) => {
      const input = await audio().arrayBuffer();
      const wav = new DataView(input);
      if (failure === "size") wav.setUint32(4, 40000, true);
      if (failure === "format") wav.setUint16(20, 0, true);
      if (failure === "channels") wav.setUint16(22, 99, true);
      if (failure === "sizeOfFrame") wav.setUint16(32, 3, true);
      const extra = new Uint8Array(failure === "duration" ? 640000 : 0);
      if (extra.length) {
        wav.setUint32(4, 44 + extra.length, true);
        wav.setUint32(40, 8 + extra.length, true);
      }
      const { model, decode } = mocks();
      await expect(
        transcribe(
          model,
          new File([input, extra], "recording.wav"),
          decode,
          signal(),
        ),
      ).rejects.toMatchObject({ reason: "clip" });
      expect(decode).not.toHaveBeenCalled();
    },
  );
  it.each([
    ["no signal", decoded(0)],
    ["long", decoded(320001)],
    ["too many channels", { ...decoded(), numberOfChannels: 3 }],
    ["unexpected sample rate", { ...decoded(), sampleRate: 44100 }],
    ["silent", { ...decoded(), getChannelData: () => new Float32Array(4) }],
    [
      "invalid samples",
      { ...decoded(), getChannelData: () => new Float32Array(4).fill(NaN) },
    ],
  ])("rejects %s after decoding", async (_, result) => {
    const { model, decode } = mocks();
    decode.mockResolvedValueOnce(result);
    await expect(
      transcribe(model, audio(), decode, signal()),
    ).rejects.toMatchObject({ reason: "clip" });
    expect(model.availability).not.toHaveBeenCalled();
  });
  it("removes filename and container, downmixes to bounded PCM, zeroes writable samples and releases raw bytes", async () => {
    const raw = await compressed().arrayBuffer();
    const source = compressed();
    vi.spyOn(source, "arrayBuffer").mockResolvedValueOnce(raw);
    const result = decoded(320000);
    const blob = await readClip(source, signal(), async () => result);
    expect(blob).not.toBeInstanceOf(File);
    expect(blob.type).toBe("audio/wav");
    expect(blob.size).toBe(640044);
    const header = new DataView(await blob.arrayBuffer());
    expect(header.getUint32(0)).toBe(0x52494646);
    expect(header.getUint16(22, true)).toBe(1);
    expect(header.getUint32(24, true)).toBe(16000);
    expect(header.getInt16(44, true)).toBe(16384);
    expect(new Uint8Array(raw).every((n) => n === 0)).toBe(true);
    expect(result.getChannelData(0).every((n) => n === 0)).toBe(true);
    expect(result.getChannelData(1).every((n) => n === 0)).toBe(true);
  });
});

describe("transcription is separate from article Q&A", () => {
  it("prompts only with anonymous audio, returns a draft, and sends only the explicit edit in a new text session", async () => {
    const { model, prompt, destroy, decode } = mocks();
    const source = audio("未上传的文件名.wav");
    const draft = await transcribe(model, source, decode, signal());
    expect(draft).toBe("虚构问题");
    expect(prompt).toHaveBeenCalledOnce();
    expect(destroy).toHaveBeenCalledOnce();
    expect(prompt.mock.calls[0][0]).toEqual([
      {
        role: "user",
        content: [
          { type: "text", value: "请转写语音。" },
          { type: "audio", value: expect.any(Blob) },
        ],
      },
    ]);
    const audioValue = prompt.mock.calls[0][0][0].content[1].value;
    expect(audioValue).not.toBeInstanceOf(File);
    expect(JSON.stringify(prompt.mock.calls)).not.toContain(source.name);
    expect(model.create.mock.calls[0][0].expectedInputs.at(-1)).toEqual({
      type: "audio",
    });
    expect(model.create.mock.calls[0][0]).toMatchObject(
      model.availability.mock.calls[0][0],
    );
    prompt.mockResolvedValueOnce(
      JSON.stringify({ answer: "本文只有一句。", citations: [1] }),
    );
    await ask(
      model,
      "本文只有一句。",
      { intent: "ask", question: "修改后的提问" },
      signal(),
    );
    const text = JSON.stringify(prompt.mock.calls[1][0]);
    expect(text).toContain("修改后的提问");
    expect(text).not.toContain(draft);
    expect(text).not.toContain("audio");
    expect(model.create).toHaveBeenCalledTimes(2);
    expect(destroy).toHaveBeenCalledTimes(2);
  });
  it.each([
    { text: "" },
    { text: " " },
    { text: "\ud800" },
    { text: "问".repeat(301) },
    { text: "越权", answer: "回答" },
    { source: "其他" },
  ])("rejects uneditable or mixed output %#", async (body) => {
    const { model, decode, destroy, prompt } = mocks();
    prompt.mockResolvedValueOnce(JSON.stringify(body));
    await expect(
      transcribe(model, audio(), decode, signal()),
    ).rejects.toMatchObject({ reason: "invalid" });
    expect(destroy).toHaveBeenCalledOnce();
    expect(prompt).toHaveBeenCalledOnce();
  });
  it("does not create a model for a late decode or an already closed request", async () => {
    const scope = new AbortController();
    const { model, decode } = mocks();
    const file = audio();
    const read = vi.spyOn(file, "arrayBuffer");
    const started = Promise.withResolvers<void>();
    const late = Promise.withResolvers<ReturnType<typeof decoded>>();
    decode.mockImplementationOnce(() => {
      started.resolve();
      return late.promise;
    });
    const first = transcribe(model, file, decode, scope.signal);
    await started.promise;
    scope.abort();
    await expect(first).rejects.toMatchObject({ name: "AbortError" });
    const lateAudio = decoded();
    late.resolve(lateAudio);
    await late.promise;
    expect(lateAudio.getChannelData(0).every((sample) => sample === 0)).toBe(
      true,
    );
    await expect(
      transcribe(model, file, decode, scope.signal),
    ).rejects.toMatchObject({ name: "AbortError" });
    expect(read).toHaveBeenCalledOnce();
    expect(model.availability).not.toHaveBeenCalled();
  });
  it("stops a hung transcription without leaking late output into a new one", async () => {
    vi.useFakeTimers();
    const { model, decode, destroy, prompt } = mocks();
    const late = Promise.withResolvers<string>();
    prompt.mockReturnValueOnce(late.promise);
    const prior = expect(
      transcribe(model, audio(), decode, signal()),
    ).rejects.toMatchObject({ reason: "timedOut" });
    await vi.advanceTimersByTimeAsync(35000);
    await prior;
    expect(destroy).toHaveBeenCalledOnce();
    expect(prompt.mock.calls[0][1].signal.aborted).toBe(true);
    late.resolve('{"text":"旧草稿"}');
    await late.promise;
    await expect(transcribe(model, audio(), decode, signal())).resolves.toBe(
      "虚构问题",
    );
    expect(destroy).toHaveBeenCalledTimes(2);
    expect(vi.getTimerCount()).toBe(0);
  });
});
