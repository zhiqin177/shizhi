// @vitest-environment node
// API and transport contracts. No real device, browser interaction or network.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { allowed, gateway } from "@/lib/gateway";
import { bodyLimit, deadline } from "@/lib/management";
import {
  readInput,
  routeName,
  sameInput,
  setInput,
  transcribeInput,
  type VoiceInput,
  qwenInput,
} from "@/lib/voice-input";
import type { ModelHub } from "@/lib/model-hub";
import { recentErrors } from "@/lib/client";
import {
  attachFile,
  canMention,
  canOrder,
  currentOrder,
  orderPermit,
  prepare,
  readInputs,
  readSources,
  releaseFile,
  sendDraft,
  submit,
  type InputModel,
  type Draft,
  type InputPreview,
} from "@/components/companion-rail/composer-client";

const root = "reading/companion/input",
  speech = "settings/voice/input",
  dictate = "reading/voice/input";
const prefix = "/api/v1/desk/",
  id = "1".repeat(32),
  revision = "a".repeat(64);
const signal = new AbortController().signal;
const methods = [
  [root, ["GET"]],
  [root + "/pins", ["GET"]],
  [root + "/projects", ["GET"]],
  [root + "/preview", ["POST"]],
  [root + "/file", ["POST"]],
  [root + "/remove", ["POST"]],
  [root + "/send", ["POST"]],
  [speech, ["GET", "PUT"]],
  ["settings/api/check", ["POST"]],
  [dictate, ["POST"]],
] as const;
const model: InputModel = {
  provider: "api",
  label: "自选 API",
  model: "fixture-model",
  target: "https://model.invalid/v1",
  ready: true,
  metered: true,
  reason: "",
};
const draft: Draft = {
  provider: "api",
  revision,
  question: "是哪一天？",
  attachment: id,
};
const offer: InputPreview = {
  id,
  binding: revision,
  expires_at: Date.now() + 240000,
  destination: model,
  quotes: [{ ref: "E1", text: "规划会议定在周一。" }],
  partial: true,
  instruction: "",
};
const answer = {
  id,
  kind: "grounded",
  provider: "api",
  model: model.model,
  answer: "周一。",
  quotes: offer.quotes,
  partial: true,
  lookup: null,
};
const config: VoiceInput = {
  schema_version: "voice.input.v1",
  revision: id,
  config_revision: "a".repeat(32),
  preferred: "api",
  effective: "api",
  model: "voice-1",
  api_model: "voice-1",
  api_target: model.target,
  api_ready: true,
  qwen_ready: false,
  metered_allowed: true,
  verified: true,
};
const mic = {
  enabled: true,
  revision: "2".repeat(32),
  schema_version: "voice.local.v1" as const,
};
const transcript = {
  revision: mic.revision,
  config_revision: config.config_revision,
  selection: config.revision,
  engine: "api",
  model: config.model,
  text: "转写草稿",
  fallback: false,
};
const wav = new File([new Uint8Array(4000)], "anything.wav", {
  type: "audio/wav",
});
beforeEach(() => {
  vi.stubGlobal("location", { pathname: "/today" });
  vi.stubGlobal("window", new EventTarget());
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      throw Error("Unexpected network");
    }),
  );
});
function replies(...values: unknown[]) {
  const calls: {
    endpoint: string;
    opts: RequestInit;
    body: Record<string, unknown>;
  }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (endpoint: string, opts: RequestInit) => {
      calls.push({
        endpoint,
        opts,
        body: JSON.parse(String(opts.body ?? "{}")),
      });
      const item = values.shift();
      if (!item) throw Error("Unexpected request");
      return item instanceof Response ? item : Response.json(item);
    }),
  );
  return calls;
}
describe("desktop scope", () => {
  for (const [name, approved] of methods) {
    it("only supports the intended methods for " + name, async () => {
      for (const method of [
        "GET",
        "PATCH",
        "PUT",
        "DELETE",
        "POST",
        "HEAD",
        "OPTIONS",
      ]) {
        const permit = (approved as readonly string[]).includes(method);
        expect(allowed(prefix + name, method, new URLSearchParams())).toBe(
          permit,
        );
        for (const transport of [
          "",
          "journal/",
          "phone/",
          "reader/",
          "desk/other/",
        ]) {
          expect(
            allowed(
              "/api/v1/" + transport + name,
              method,
              new URLSearchParams(),
            ),
          ).toBe(false);
        }
        expect(
          allowed(prefix + name, method, new URLSearchParams("to=invalid")),
        ).toBe(false);
        if (!permit) continue;
        const host = "127.0.0.1:39476",
          origin = "http://" + host;
        const req = new Request(origin + prefix + name, {
          method,
          headers: { host, origin, "X-Shizhi-Action": "1" },
        });
        for (const mode of [
          { demo: true },
          { demo: false, development: true },
        ]) {
          const r = await gateway(req.clone(), mode);
          expect(r.status).toBe(403);
          expect((await r.json()).error.code).toBe("restricted_mode");
        }
        const cross = new Request(origin + prefix + name, {
          method,
          headers: { host, origin: "https://other.invalid" },
        });
        expect((await gateway(cross, { demo: false })).status).toBe(403);
      }
    });
  }
  it("grants the larger body limits only to file and voice uploads", () => {
    expect(bodyLimit(root + "/file", "POST")).toBe(7010000);
    expect(bodyLimit(dictate, "POST")).toBe(854000);
    expect(bodyLimit(root + "/send", "POST")).toBeLessThan(854000);
    expect(deadline(speech, "PUT")).toBeGreaterThan(45000);
    expect(deadline(root + "/send", "POST")).toBeGreaterThan(70000);
  });
});
describe("draft binding", () => {
  it.each([
    ["", true],
    ["请帮我", true],
    ["再看 ", true],
    ["（", true],
    ["mail", false],
    ["user.name", false],
    ["123", false],
    ["@", false],
  ])("recognises @ after %s", (text, expected) => {
    expect(canMention(text)).toBe(expected);
  });
  it("loads current instructions without authorizing anything", async () => {
    const models = [
      {
        ...model,
        provider: "local",
        target: "本机",
        model: "",
        metered: false,
      },
      model,
      { ...model, provider: "deepseek" },
      { ...model, provider: "chatgpt", metered: false },
    ];
    const skills = [
      {
        name: "本机问题",
        skill: "research-recall",
        version: 1,
        enabled: true,
        route: "local",
        scope: "本机",
        draft_id: id,
        draft_version: 2,
        fixed_question: "哪一天？",
      },
    ];
    const data = {
      schema_version: "companion.input.v1",
      revision,
      models,
      skills,
      more_skills: false,
    };
    const list = { items: [{ id, version: 1, label: "节选" }], more: false };
    const requests = replies(data, list, list);
    expect(await readInputs(signal)).toEqual(data);
    expect(await readSources("pins", signal)).toEqual(list);
    expect(await readSources("projects", signal)).toEqual(list);
    expect(requests.every((c) => c.opts.method === "GET" && !c.opts.body)).toBe(
      true,
    );
  });
  it("binds a single immediate submission even before the background preview resolves", async () => {
    const requests = replies(offer, answer);
    expect(await sendDraft(draft, model, undefined, signal)).toEqual(answer);
    expect(requests.map((r) => r.endpoint)).toEqual([
      prefix + root + "/preview",
      prefix + root + "/send",
    ]);
    expect(requests[0].body).toEqual(draft);
    expect(requests[1].body).toMatchObject({ id, draft, binding: revision });
  });
  it("reuses exactly one matching prepared scope", async () => {
    const requests = replies(answer);
    expect(await sendDraft(draft, model, offer, signal)).toEqual(answer);
    expect(requests.map((r) => r.endpoint)).toEqual([prefix + root + "/send"]);
  });
  it("cancels an in-flight scope check before it could send", async () => {
    const controller = new AbortController();
    const requests = replies(offer, answer);
    const task = sendDraft(draft, model, undefined, controller.signal);
    controller.abort();
    await expect(task).rejects.toBeDefined();
    expect(requests.map((r) => r.endpoint)).toEqual([
      prefix + root + "/preview",
    ]);
  });
  it("cannot reuse a scope prepared for a replaced endpoint", async () => {
    const requests = replies(answer);
    await expect(
      sendDraft(
        draft,
        { ...model, target: "https://else.invalid/v1" },
        offer,
        signal,
      ),
    ).rejects.toMatchObject({ status: 409 });
    expect(requests).toHaveLength(0);
  });
  it("never submits a draft when the selected reference has changed", async () => {
    const requests = replies(
      Response.json(
        { error: { code: "stale_preview", message: "outdated" } },
        { status: 409 },
      ),
    );
    await expect(
      sendDraft(draft, model, undefined, signal),
    ).rejects.toMatchObject({ status: 409 });
    expect(requests.map((r) => r.endpoint)).toEqual([
      prefix + root + "/preview",
    ]);
  });
  it("prepares and sends only the exact bound inputs, not the original file", async () => {
    const calls = replies(offer, answer);
    const p = await prepare(draft, model, signal);
    expect(await submit(draft, p, signal)).toEqual(answer);
    expect(calls.map((c) => c.endpoint)).toEqual([
      prefix + root + "/preview",
      prefix + root + "/send",
    ]);
    expect(calls[1].body).toEqual({
      draft,
      id,
      binding: offer.binding,
      expires_at: offer.expires_at,
      confirm: true,
      accept_metered: true,
      public_only: true,
    });
    expect(calls[1].opts).toMatchObject({
      cache: "no-store",
      redirect: "error",
      credentials: "same-origin",
      headers: { "X-Shizhi-Action": "1" },
    });
  });
  it.each([
    { destination: { ...model, target: "https://other.invalid/" } },
    { destination: { ...model, model: "different" } },
    { destination: { ...model, ready: false } },
    { quotes: [] },
    { quotes: [{ ref: "E2", text: "无关内容" }] },
    { instruction: "未选择的指令" },
  ])("cannot accept a different plan %#", async (patch) => {
    const calls = replies({ ...offer, ...patch });
    await expect(prepare(draft, model, signal)).rejects.toMatchObject({
      code: "stale",
    });
    expect(calls).toHaveLength(1);
  });
  it.each([
    { id: "2".repeat(32) },
    { model: "other" },
    { provider: "chatgpt" },
    { partial: false },
    { quotes: [] },
    { quotes: [{ ref: "E1", text: "错引" }] },
    { kind: "general" },
  ])("rejects unrelated answers %#", async (patch) => {
    const calls = replies({ ...answer, ...patch });
    await expect(submit(draft, offer, signal)).rejects.toMatchObject({
      code: "stale",
    });
    expect(calls).toHaveLength(1);
  });
  it("does not retry ambiguous send failures or write the text to diagnostics", async () => {
    const calls = replies(
      Response.json(
        { error: { code: "composer_model_failed", message: "internal" } },
        { status: 503 },
      ),
    );
    await expect(submit(draft, offer, signal)).rejects.toMatchObject({
      code: "composer_model_failed",
    });
    expect(calls).toHaveLength(1);
    const log = JSON.stringify(recentErrors());
    expect(log).not.toContain(draft.question);
    expect(log).not.toContain(offer.quotes[0].text);
  });
  it("requires small supported files; removal uses only the local handle", async () => {
    const f = new File(["一份虚构材料"], "示例.md");
    const meta = {
      id,
      filename: f.name,
      size: 6,
      expires_at: Date.now() + 60000,
    };
    const calls = replies(meta, { removed: true });
    await expect(
      attachFile(new File(["test"], "archive.zip"), signal),
    ).rejects.toMatchObject({ code: "unsafe_file" });
    await expect(
      attachFile(new File([], "empty.txt"), signal),
    ).rejects.toMatchObject({ code: "empty" });
    await expect(
      attachFile(new File([new Uint8Array(5242881)], "large.pdf"), signal),
    ).rejects.toMatchObject({ code: "too_large" });
    expect(await attachFile(f, signal)).toEqual(meta);
    await releaseFile(meta.id);
    expect(calls.map((c) => c.body)).toEqual([
      {
        filename: f.name,
        content: Buffer.from("一份虚构材料").toString("base64"),
      },
      { id, confirm: true },
    ]);
  });
});
describe("audio and text are independent", () => {
  it("switches only after verification and does not grant the microphone", async () => {
    const initial = {
      ...config,
      preferred: "local" as const,
      effective: "local" as const,
      revision: "0".repeat(32),
      model: "",
      verified: false,
    };
    const calls = replies(config);
    const next = await setInput(initial, "api", config.model, signal);
    expect(next).toEqual(config);
    expect(sameInput(initial, next)).toBe(false);
    expect(routeName(next)).toBe("voice-1");
    expect(calls[0].body).toEqual({
      preferred: "api",
      model: "voice-1",
      revision: initial.revision,
      config_revision: initial.config_revision,
      confirm: true,
      accept_metered: true,
      request_id: expect.stringMatching(/^[0-9a-f]{32}$/),
    });
    expect(calls).toHaveLength(1);
  });
  it("only the dedicated verified Qwen route can use the realtime model", async () => {
    const q = {
      ...config,
      effective: "qwen",
      preferred: "qwen",
      model: qwenInput,
      qwen_ready: true,
      revision: "f".repeat(32),
    };
    const calls = replies(q);
    await expect(setInput(config, "qwen", "", signal)).rejects.toMatchObject({
      code: "voice_route_disabled",
    });
    expect(
      await setInput({ ...config, qwen_ready: true }, "qwen", "other", signal),
    ).toEqual(q);
    expect(calls[0].body.model).toBe(qwenInput);
    expect(calls).toHaveLength(1);
  });
  it.each([
    { verified: false },
    { api_ready: false },
    { metered_allowed: false },
    { model: "another" },
  ])("never routes an unverified setting %#", async (patch) => {
    replies({ ...config, ...patch });
    await expect(readInput(signal)).rejects.toMatchObject({ code: "stale" });
  });
  it("returns text only to the caller and never submits a question", async () => {
    const calls = replies(config, transcript, config);
    expect(await transcribeInput(config, mic, wav, signal)).toEqual(transcript);
    expect(calls.map((c) => c.endpoint)).toEqual([
      prefix + speech,
      prefix + dictate,
      prefix + speech,
    ]);
    expect(Object.keys(calls[1].body).sort()).toEqual([
      "accept_metered",
      "config_revision",
      "confirm",
      "engine",
      "model",
      "request_id",
      "revision",
      "selection",
      "wav",
    ]);
  });
  it("retains the explicit local fallback indicator", async () => {
    const fallback = {
      ...transcript,
      engine: "local",
      model: "",
      fallback: true,
    };
    replies(config, fallback, config);
    expect(await transcribeInput(config, mic, wav, signal)).toEqual(fallback);
  });
  it("rejects denied or stale audio before upload", async () => {
    const calls = replies({ ...config, revision: "f".repeat(32) });
    await expect(
      transcribeInput(config, { ...mic, enabled: false }, wav, signal),
    ).rejects.toMatchObject({ code: "voice_off" });
    await expect(
      transcribeInput(config, mic, wav, signal),
    ).rejects.toMatchObject({ code: "stale" });
    expect(calls).toHaveLength(1);
    expect(calls[0].opts.method).toBe("GET");
  });
  it("discards a late response after changing configuration", async () => {
    const calls = replies(config, transcript, {
      ...config,
      config_revision: "9".repeat(32),
    });
    await expect(
      transcribeInput(config, mic, wav, signal),
    ).rejects.toMatchObject({ code: "stale" });
    expect(calls).toHaveLength(3);
  });
});

describe("per-question public attachment ordering", () => {
  const sid = ("s_" + "d".repeat(32)) as `s_${string}`;
  const tasks = ["retrieval", "rerank"] as const;
  const rankHub: ModelHub = {
    schema_version: "model.hub.v1",
    revision: id,
    config_revision: id,
    metered_allowed: true,
    services: [
      {
        id: sid,
        name: "示例排序",
        base_url: "https://sort.example.com/openai/v1",
        has_key: true,
        enabled: true,
        models: [
          {
            id: "fiction-rank",
            manual: false,
            extra: [],
            tasks: [...tasks],
            verified: [...tasks],
            denied: [],
          },
        ],
      },
    ],
    tasks: tasks.map((task) => ({
      task,
      model: "fiction-rank",
      service: sid,
      fallback: false,
      local_options: [{ id: "local", label: "本机", selectable: true }],
    })),
  };
  const plan = {
    ...offer,
    quotes: [...offer.quotes, { ref: "E2", text: "下周一再核对。" }],
  };
  const bound = { ...plan, binding: "b".repeat(64) };
  const permit = orderPermit(rankHub, "rerank", draft, plan);
  it.each(tasks)(
    "only sends %s after checking an exact second local preview",
    async (task) => {
      const allowed = orderPermit(rankHub, task, draft, plan);
      expect(currentOrder(allowed, draft, plan)).toBe(true);
      const calls = replies(bound, answer);
      await expect(
        sendDraft(draft, model, plan, signal, allowed),
      ).resolves.toEqual(answer);
      expect(calls.map((c) => c.endpoint)).toEqual([
        prefix + root + "/preview",
        prefix + root + "/send",
      ]);
      const ordered = {
        ...draft,
        order: {
          task,
          model: "fiction-rank",
          service: sid,
          target: rankHub.services[0].base_url,
          revision: id,
        },
      };
      expect(calls[0].body).toEqual(ordered);
      expect(calls[1].body).toEqual({
        draft: ordered,
        id,
        binding: bound.binding,
        expires_at: bound.expires_at,
        confirm: true,
        accept_metered: true,
        accept_order_metered: true,
        public_only: true,
      });
      expect(JSON.stringify(calls[1].body)).not.toContain(plan.quotes[0].text);
    },
  );
  it("keeps the default single call and denies an injected order", async () => {
    const calls = replies(answer);
    await sendDraft(draft, model, plan, signal);
    expect(calls[0].body).not.toHaveProperty("accept_order_metered");
    expect(calls[0].body.draft).toEqual(draft);
    const injected = { ...draft, order: permit.route };
    await expect(submit(injected, plan, signal)).rejects.toMatchObject({
      status: 409,
    });
    expect(calls).toHaveLength(1);
  });
  it("requires separate approval, a verified route, a key and a valid amount of evidence", () => {
    const calls = replies();
    for (const count of [0, 1, 2, 6, 7]) {
      expect(
        canOrder(draft, {
          ...offer,
          quotes: Array(count).fill(offer.quotes[0]),
        }),
      ).toBe(count >= 2 && count <= 6);
    }
    for (const disable of [
      (h: ModelHub) => {
        h.metered_allowed = false;
      },
      (h: ModelHub) => {
        h.services[0].enabled = false;
      },
      (h: ModelHub) => {
        h.services[0].has_key = false;
      },
      (h: ModelHub) => {
        h.tasks[1].fallback = true;
      },
      (h: ModelHub) => {
        h.services[0].models[0].verified = ["retrieval"];
      },
      (h: ModelHub) => {
        h.services[0].models[0].denied = ["rerank"];
      },
    ]) {
      const hub = structuredClone(rankHub);
      disable(hub);
      expect(() => orderPermit(hub, "rerank", draft, plan)).toThrow();
    }
    expect(calls).toEqual([]);
  });
  it.each<Partial<Draft>>([
    { question: "改了问题？" },
    { attachment: "2".repeat(32) },
    { attachment: undefined },
    { revision: "2".repeat(64) },
    { provider: "local" },
    { pin: { id, version: 1 } },
    { project: { id, version: 1 } },
  ])("cannot carry permission to a different request %#", async (patch) => {
    const calls = replies();
    await expect(
      sendDraft({ ...draft, ...patch }, model, plan, signal, permit),
    ).rejects.toMatchObject({ status: 409 });
    expect(calls).toEqual([]);
  });
  it.each([
    { quotes: plan.quotes.slice(0, 1) },
    {
      quotes: plan.quotes.map((q, i) => ({
        ...q,
        text: plan.quotes[1 - i].text,
      })),
    },
    { quotes: [...plan.quotes, { ref: "E3", text: "额外节选" }] },
    { partial: false },
    { instruction: "其他指令" },
    { destination: { ...model, target: "https://other.example.com/v1" } },
  ])(
    "stops at the local preview if the destination or material is different %#",
    async (patch) => {
      const calls = replies({ ...bound, ...patch }, answer);
      await expect(
        sendDraft(draft, model, plan, signal, permit),
      ).rejects.toMatchObject({ status: 409 });
      expect(calls.map((c) => c.endpoint)).toEqual([
        prefix + root + "/preview",
      ]);
    },
  );
  it("does not send on a stale binding or automatically retry an invalidated route", async () => {
    const calls = replies(
      Response.json(
        { error: { code: "stale_preview", message: "已更新" } },
        { status: 409 },
      ),
    );
    await expect(
      sendDraft(
        draft,
        model,
        { ...plan, binding: "0".repeat(64) },
        signal,
        permit,
      ),
    ).rejects.toMatchObject({ status: 409 });
    expect(calls).toEqual([]);
    await expect(
      sendDraft(draft, model, plan, signal, permit),
    ).rejects.toMatchObject({ status: 409 });
    expect(calls.map((c) => c.endpoint)).toEqual([prefix + root + "/preview"]);
  });
});
