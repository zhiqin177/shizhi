// @vitest-environment node
// No browser, device, service call or microphone. Only the desktop wire contract.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { allowed, gateway } from "@/lib/gateway";
import {
  confirmQwen,
  outputLabel,
  previewQwen,
  readOutput,
  sameOutput,
  type VoiceOutput,
} from "@/lib/qwen-voice";
import { readInput, routeName, sameInput } from "@/lib/voice-input";

const base = "/api/v1/desk/";
const read = base + "settings/voice/output";
const root = base + "reading/voice/qwen/";
const cfg: VoiceOutput = {
  schema_version: "voice.output.v1",
  service: "bailian",
  legacy: false,
  model: "qwen3-tts-flash",
  revision: "1".repeat(32),
  target: "https://dashscope.aliyuncs.com/compatible-mode/v1",
};
const id = "2".repeat(32);
const text = "一段虚构资讯。";
const offer = {
  kind: "speak" as const,
  id,
  revision: cfg.revision,
  text,
  milliseconds: 0,
};
const signal = new AbortController().signal;

function wire(...packets: unknown[]) {
  const requests: { path: string; method: string; body?: object }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, opts: RequestInit) => {
      expect(opts.credentials).toBe("same-origin");
      expect(opts.cache).toBe("no-store");
      expect(opts.redirect).toBe("error");
      requests.push({
        path,
        method: String(opts.method),
        body: opts.body ? JSON.parse(String(opts.body)) : undefined,
      });
      const packet = packets.shift();
      if (packet === undefined) throw new Error("unexpected request");
      return Response.json(packet);
    }),
  );
  return requests;
}
beforeEach(() => {
  vi.stubGlobal("location", { pathname: "/today" });
  vi.stubGlobal("window", new EventTarget());
  wire();
});
afterEach(() => vi.unstubAllGlobals());

describe("朗读与转写单独选择", () => {
  it("朗读配置只开放正式桌面 GET", async () => {
    for (const method of [
      "GET",
      "PUT",
      "PATCH",
      "POST",
      "DELETE",
      "OPTIONS",
      "HEAD",
    ]) {
      expect(allowed(read, method, new URLSearchParams())).toBe(
        method === "GET",
      );
      expect(allowed(read, method, new URLSearchParams("to=other"))).toBe(
        false,
      );
      expect(
        allowed(
          read.replace("/desk/", "/phone/"),
          method,
          new URLSearchParams(),
        ),
      ).toBe(false);
    }
    const host = "127.0.0.1:43219";
    const origin = "http://" + host;
    for (const mode of [{ demo: true }, { demo: false, development: true }]) {
      const result = await gateway(
        new Request(origin + read, { headers: { host, origin } }),
        mode,
      );
      expect(result.status).toBe(403);
      expect((await result.json()).error.code).toBe("restricted_mode");
    }
    expect(fetch).not.toHaveBeenCalled();
  });

  it("看配置没有费用或录音，确认时只发送这次预览的票据", async () => {
    const requests = wire(cfg, offer, {
      kind: "speak",
      audio: "AQI=",
      id,
      transcript: "",
    });
    const route = await readOutput(signal);
    expect(outputLabel(route)).toBe("阿里云百炼 · 北京");
    expect(route).toEqual(cfg);
    expect(requests).toEqual([{ path: read, method: "GET" }]);
    const ticket = await previewQwen(route, signal, { text });
    expect(requests[1]).toEqual({
      path: root + "preview",
      method: "POST",
      body: { revision: cfg.revision, output: cfg, kind: "speak", text },
    });
    expect((await confirmQwen(ticket, signal)).audio).toBe("AQI=");
    expect(requests[2]).toEqual({
      path: root + "confirm",
      method: "POST",
      body: { id, confirm: true, accept_metered: true },
    });
  });

  it("本机朗读不能发出线上预览，朗读不能用于上传录音", async () => {
    await expect(
      previewQwen(
        { ...cfg, service: "local", model: "local", target: "" },
        signal,
        { text },
      ),
    ).rejects.toMatchObject({ status: 403 });
    await expect(
      previewQwen(cfg, signal, { wav: new Uint8Array(4000), microphone: id }),
    ).rejects.toMatchObject({ status: 403 });
    expect(fetch).not.toHaveBeenCalled();
  });

  it.each([
    { revision: id },
    { service: "custom" as const },
    { model: "other" },
    { target: "https://else.example.com/v1" },
    { legacy: true },
  ])("朗读批准绑定版本、服务、模式、目标和模型 %o", (update) => {
    expect(sameOutput(cfg, { ...cfg, ...update })).toBe(false);
  });

  it.each([
    { target: "https://unrelated.example.com/v1" },
    { legacy: true },
    { service: "local" },
    { unknown: "metadata" },
    { service: "custom", target: "http://localhost" },
    { service: "custom", target: "https://example.com?q=blocked" },
  ])("拒绝错误目标与额外字段 %o", async (update) => {
    wire({ ...cfg, ...update });
    await expect(readOutput(signal)).rejects.toMatchObject({ code: "stale" });
  });

  it.each(["bailian", "ark", "aihubmix"])(
    "旧接口 %s 改成通用地址后仅采用与已验证偏好完全一致的朗读目标",
    async (service) => {
      const route = {
        ...cfg,
        service,
        model: "fiction-voice",
        target: "https://speech.example.com:8443/custom/v2",
      };
      const settings = {
        schema_version: "model.hub.v1",
        revision: id,
        config_revision: id,
        metered_allowed: true,
        services: [
          {
            id: service,
            name: "自定语音",
            base_url: route.target,
            enabled: true,
            has_key: true,
            models: [
              {
                id: route.model,
                manual: true,
                tasks: ["voice_output"],
                verified: ["voice_output"],
                denied: [],
                extra: [],
              },
            ],
          },
        ],
        tasks: [
          "chat",
          "text",
          "vision",
          "retrieval",
          "rerank",
          "voice_input",
          "voice_output",
        ].map((task) => ({
          task,
          service: task === "voice_output" ? service : "local",
          model: task === "voice_output" ? route.model : "local",
          fallback: false,
          local_options: [{ id: "local", label: "本机", selectable: true }],
        })),
      };
      const calls = wire(route, settings);
      const selected = await readOutput(signal);
      expect(selected).toEqual(route);
      expect(outputLabel(selected)).toBe(route.target);
      expect(calls).toEqual([
        { path: read, method: "GET" },
        { path: base + "settings/model-hub", method: "GET" },
      ]);
      for (const mismatch of [
        { ...route, target: "https://else.example.com/custom/v2" },
        { ...route, model: "different-model" },
        { ...route, service: service === "ark" ? "bailian" : "ark" },
      ]) {
        const bad = wire(mismatch, settings);
        await expect(readOutput(signal)).rejects.toMatchObject({
          code: "stale",
        });
        expect(bad.every((c) => c.method === "GET")).toBe(true);
      }
    },
  );
  it("旧千问不授予普通接口权限，输入与朗读可选不同的模型", async () => {
    wire(
      {
        ...cfg,
        legacy: true,
        model: "qwen-audio-3.1-realtime-plus",
        target: "",
      },
      {
        schema_version: "voice.input.v1",
        revision: id,
        config_revision: "4".repeat(32),
        preferred: "api",
        effective: "api",
        model: "whisper-1",
        api_model: "whisper-1",
        api_target: "https://aihubmix.com/v1",
        api_ready: true,
        qwen_ready: false,
        verified: true,
        metered_allowed: true,
      },
    );
    const output = await readOutput(signal);
    const input = await readInput(signal);
    expect(output.legacy).toBe(true);
    expect(output.model).not.toBe(input.model);
    expect(routeName(input)).toBe("AIHubMix · whisper-1");
    expect(sameInput(input, { ...input, api_target: cfg.target })).toBe(false);
  });
});
