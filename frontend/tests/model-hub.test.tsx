import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiDialog } from "@/components/settings/api-dialog";
import { ConfigureModels } from "@/components/settings/input-model";
import { ModelDirectory } from "@/components/settings/model-catalog";
import { titleFor } from "@/components/settings/model-labels";
import {
  changes,
  directoryDraft,
  editingService,
  newServiceId,
  serviceName,
  forPurpose,
  keepValid,
  localDraft,
  manualModels,
  matches,
  matchesStored,
  purposes,
  readDirectory,
  readHub,
  saveChoices,
  selectable,
  serviceFor,
  statusFor,
  storeService,
  taskFor,
  validCustomUrl,
  verifyChoice,
  type Connection,
  type HubModel,
  type ModelCatalog,
  type ModelHub,
  type Purpose,
  type Remote,
  type ServiceId,
  type Selection,
} from "@/lib/model-hub";

const initial = "1".repeat(32),
  after = "2".repeat(32);
const path = "/api/v1/desk/settings/model-hub";
const legacyIds = ["aihubmix", "ark", "bailian", "custom"] as const;
const names = {
  ark: "火山引擎方舟",
  aihubmix: "AIHubMix",
  bailian: "阿里云百炼",
  custom: "自定义接口",
};
const question = {
  task: "chat",
  service: "aihubmix",
  model: "fiction-01",
} as const;
const pending = {
  task: "voice_input",
  service: "bailian",
  model: "spoken-test",
} as const;
const signal = new AbortController().signal;
const address = (id: ServiceId) => "https://" + id + ".example.com/v1";

function entry(
  id: string,
  tasks: Purpose[],
  verified: Purpose[] = [],
  denied: Purpose[] = [],
): HubModel {
  return { id, tasks, verified, denied, manual: false, extra: [] };
}
function sample(): ModelHub {
  const directory = {
    aihubmix: [
      entry("fiction-01", ["chat", "text"], ["chat"]),
      entry("fiction-02", ["vision"]),
      entry("no-task", []),
    ],
    ark: [entry("fiction-01", ["chat", "text"], ["text"], ["chat"])],
    bailian: [
      entry("spoken-test", ["voice_input", "voice_output"], ["voice_output"]),
    ],
    custom: [entry("private-test", ["rerank"], ["rerank"])],
  };
  return {
    schema_version: "model.hub.v1",
    revision: initial,
    config_revision: initial,
    metered_allowed: true,
    services: legacyIds.map((id) => ({
      id,
      name: names[id],
      has_key: true,
      base_url: address(id),
      enabled: id !== "custom",
      models: directory[id],
    })),
    tasks: purposes.map((task) => ({
      task,
      service: "local",
      model: "local",
      fallback: false,
      local_options: [
        { id: "local", label: "本机 · " + task, selectable: true },
      ],
    })),
  };
}
function update(hub: ModelHub, ...picks: Selection[]) {
  const reply = structuredClone(hub);
  reply.revision = after;
  for (const pick of picks) Object.assign(taskFor(reply, pick.task), pick);
  return reply;
}
function draft(id: ServiceId, api_key = ""): Connection {
  return { base_url: address(id), api_key, enabled: true };
}
function catalog(service: ServiceId = "custom"): ModelCatalog {
  return {
    schema_version: "model.catalog.v1",
    revision: initial,
    service,
    ticket: "c".repeat(64),
    models: [entry("test-name", ["text"])],
  };
}
function gateway(...responses: unknown[]) {
  const calls: {
    url: string;
    method: string;
    body: Record<string, unknown>;
  }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      calls.push({
        url,
        method: init.method!,
        body: JSON.parse(String(init.body ?? "{}")),
      });
      const reply = responses.shift();
      if (!reply) throw new Error("Unexpected request");
      return reply instanceof Response ? reply : Response.json(reply);
    }),
  );
  return calls;
}
beforeEach(() => {
  gateway();
});

describe("hub snapshot and eligibility", () => {
  it("reads all seven assignments in one local request, preserving disabled services and existing choices", async () => {
    const hub = sample();
    const row = taskFor(hub, "text");
    row.local_options.push({
      id: "api",
      label: "原配置 · 旧型号",
      selectable: true,
    });
    row.model = "api";
    const calls = gateway(hub);
    const result = await readHub(signal);
    expect(result).toEqual(hub);
    expect(titleFor(result, row)).toBe("原配置 · 旧型号");
    expect(calls).toEqual([{ url: path, method: "GET", body: {} }]);
    expect(forPurpose(result, "rerank")).toEqual([]);
    expect(
      selectable(result, {
        service: "custom",
        task: "rerank",
        model: "private-test",
      }),
    ).toBe(false);
    expect(changes(result, localDraft(result))).toEqual([
      { task: "text", service: "local", model: "local" },
    ]);
  });
  it("keeps same-named services distinct and never infers permission for another purpose", () => {
    const hub = sample();
    expect(
      forPurpose(hub, "chat").map((x) => [x.service, x.model, x.status]),
    ).toEqual([
      ["aihubmix", "fiction-01", "verified"],
      ["ark", "fiction-01", "denied"],
    ]);
    expect(forPurpose(hub, "text").map((x) => x.status)).toEqual([
      "pending",
      "verified",
    ]);
    expect(forPurpose(hub, "voice_input").map((x) => x.status)).toEqual([
      "pending",
    ]);
    expect(forPurpose(hub, "voice_output").map((x) => x.status)).toEqual([
      "verified",
    ]);
    expect(forPurpose(hub, "retrieval")).toEqual([]);
    expect(matches("Fiction.01 方舟", names.ark, "fiction-01")).toBe(true);
    expect(statusFor(entry("unknown", []), "vision")).toBe("unavailable");
    expect(selectable(hub, question)).toBe(true);
    expect(selectable(hub, { ...question, service: "ark" })).toBe(false);
    expect(selectable(hub, { ...question, task: "text" })).toBe(false);
    expect(selectable({ ...hub, metered_allowed: false }, question)).toBe(
      false,
    );
  });
  it("finds a late model by service and version in a full-size directory", async () => {
    const hub = sample();
    serviceFor(hub, "aihubmix").models = Array.from({ length: 4096 }, (_, i) =>
      entry("model-v" + i, ["chat"]),
    );
    gateway(hub);
    const result = await readHub(signal);
    expect(forPurpose(result, "chat")).toHaveLength(4097);
    expect(forPurpose(result, "chat", "ＡＩＨｕｂＭｉｘ model_v4095")).toEqual([
      {
        ...question,
        name: names.aihubmix,
        model: "model-v4095",
        status: "pending",
      },
    ]);
  });
  it("rejects ambiguous, malformed, unapproved, or secret-bearing snapshots", async () => {
    const corrupt = [
      (hub: ModelHub) => (hub.tasks[1] = hub.tasks[0]),
      (hub: ModelHub) => (hub.services[2] = hub.services[0]),
      (hub: ModelHub) => hub.services[0].models.push(hub.services[0].models[0]),
      (hub: ModelHub) => hub.tasks.pop(),
      (hub: ModelHub) => hub.services[0].models[0].denied.push("chat"),
      (hub: ModelHub) => hub.services[0].models[0].verified.push("vision"),
      (hub: ModelHub) =>
        Object.assign(hub.tasks[0], { ...question, service: "ark" }),
      (hub: ModelHub) =>
        Object.assign(hub.services[0], { api_key: "forbidden" }),
      (hub: ModelHub) => (hub.tasks[0].local_options[0].selectable = false),
      (hub: ModelHub) =>
        Object.assign(hub.tasks[0], { ...question, fallback: true }),
    ];
    for (const alter of corrupt) {
      const hub = sample();
      alter(hub);
      gateway(hub);
      await expect(readHub(signal)).rejects.toMatchObject({ code: "stale" });
    }
  });
});

describe("directory and service management", () => {
  it("sends the configured address and saves only the receipt", async () => {
    const hub = sample(),
      receipt = catalog("ark");
    const reply = update(hub);
    Object.assign(serviceFor(reply, "ark"), { models: receipt.models });
    const calls = gateway(receipt, reply);
    const fields = draft("ark");
    const listing = await readDirectory(hub, "ark", fields);
    expect(serviceFor(hub, "ark").models[0].id).toBe("fiction-01");
    expect(
      await storeService(hub, { id: "ark", draft: fields, listing }),
    ).toEqual(reply);
    const required = {
      service: "ark",
      revision: initial,
      name: names.ark,
      base_url: address("ark"),
      api_key: "",
      confirm: true,
    };
    expect(calls).toEqual([
      { url: path + "/catalog", method: "POST", body: required },
      {
        url: path + "/service",
        method: "PUT",
        body: {
          ...required,
          enabled: true,
          clear: false,
          ticket: receipt.ticket,
        },
      },
    ]);
  });
  it("rejects unsafe addresses and never forwards the previous key to a changed host or path", async () => {
    const hub = sample(),
      fields = draft("custom"),
      svc = serviceFor(hub, "custom");
    const calls = gateway();
    expect(
      matchesStored(svc, {
        ...fields,
        base_url: fields.base_url + "/chat/completions/",
      }),
    ).toBe(true);
    for (const addr of [
      "http://server.example",
      "https://a.internal",
      "https://127.0.0.1",
      "https://a.example/?token=1",
      "https://a.example/../v1",
      "https://name@a.example",
      "https://-bad.example",
      "https://host.local",
      "https://a.example:0",
    ]) {
      expect(validCustomUrl(addr)).toBe(false);
      await expect(
        readDirectory(hub, "custom", { ...fields, base_url: addr }),
      ).rejects.toMatchObject({ code: "invalid_endpoint" });
    }
    await expect(
      readDirectory(hub, "custom", {
        ...fields,
        base_url: fields.base_url + "/other",
      }),
    ).rejects.toMatchObject({ code: "key_required" });
    await expect(readDirectory(hub, "ark", fields)).rejects.toMatchObject({
      code: "key_required",
    });
    await expect(
      readDirectory(hub, "custom", draft("custom", "bad value")),
    ).rejects.toMatchObject({ code: "invalid_input" });
    await expect(
      storeService(hub, { id: "custom", draft: draft("custom", "fictional") }),
    ).rejects.toMatchObject({ code: "model_not_ready" });
    expect(calls).toEqual([]);
  });
  it("rejects a wrong service, stale ticket, bad capability or credential echo", async () => {
    const hub = sample(),
      fields = draft("custom", "fictional");
    const receipt = catalog();
    for (const invalid of [
      catalog("ark"),
      { ...receipt, revision: after },
      { ...receipt, models: [] },
      { ...receipt, ticket: "invalid" },
      { ...receipt, models: [entry("fictional", ["chat"])] },
      { ...receipt, models: [{ ...entry("id", ["vision"]), manual: true }] },
    ]) {
      gateway(invalid);
      await expect(readDirectory(hub, "custom", fields)).rejects.toMatchObject({
        code: "stale",
      });
    }
    const calls = gateway();
    for (const listing of [catalog("ark"), { ...receipt, revision: after }]) {
      await expect(
        storeService(hub, { id: "custom", draft: fields, listing }),
      ).rejects.toMatchObject({ code: "stale" });
    }
    expect(calls).toEqual([]);
  });
  it.each(legacyIds)(
    "allows manual %s candidates without conferring permissions",
    async (id) => {
      const hub = sample(),
        reply = update(hub);
      const manual = [
        { id: "new-entry", task: "chat" as const },
        { id: "new-entry", task: "text" as const },
      ];
      Object.assign(serviceFor(reply, id), {
        enabled: true,
        models: [{ ...entry("new-entry", ["chat", "text"]), manual: true }],
      });
      const calls = gateway(reply);
      const saved = await storeService(hub, {
        id,
        draft: draft(id, "fictional"),
        manual,
      });
      expect(calls).toHaveLength(1);
      expect(calls[0].body.manual).toEqual(manual);
      expect(manualModels(serviceFor(saved, id))).toEqual(manual);
      expect(
        selectable(saved, { service: id, task: "chat", model: "new-entry" }),
      ).toBe(false);
    },
  );
  it("requires verification even for an extra purpose on an existing catalog entry", async () => {
    const hub = sample(),
      listing = catalog();
    const pair = { id: "test-name", task: "chat" as const };
    const preview = [...directoryDraft(listing.models, [pair], []).values()];
    expect(preview[0]).toMatchObject({
      tasks: ["text", "chat"],
      extra: ["chat"],
      verified: [],
      manual: false,
    });
    const reply = update(hub);
    Object.assign(serviceFor(reply, "custom"), {
      models: preview,
      enabled: true,
    });
    const calls = gateway(reply);
    const saved = await storeService(hub, {
      id: "custom",
      draft: draft("custom"),
      listing,
      manual: [pair],
    });
    expect(calls[0].body.manual).toEqual([pair]);
    expect(manualModels(serviceFor(saved, "custom"))).toEqual([pair]);
    expect(
      selectable(saved, { service: "custom", task: "chat", model: pair.id }),
    ).toBe(false);
    expect(
      directoryDraft(preview, [], preview).get("test-name")?.tasks,
    ).toEqual(["text"]);
    await expect(
      storeService(hub, {
        id: "custom",
        draft: draft("custom"),
        manual: [pair, pair],
      }),
    ).rejects.toMatchObject({ code: "invalid_input" });
    expect(calls).toHaveLength(1);
  });
});

describe("consent, verification and applying choices", () => {
  it("never starts verification for an unapproved call, unsupported purpose or disabled service", async () => {
    const hub = sample(),
      calls = gateway();
    await expect(
      verifyChoice({ ...hub, metered_allowed: false }, pending),
    ).rejects.toMatchObject({ code: "probe_confirmation" });
    const invalid: Remote[] = [
      { ...pending, task: "vision" },
      question,
      { service: "custom", model: "private-test", task: "rerank" },
    ];
    for (const item of invalid)
      await expect(verifyChoice(hub, item)).rejects.toMatchObject({
        code: "model_not_ready",
      });
    expect(calls).toEqual([]);
  });
  it.each(["verified", "denied"] as const)(
    "records %s for just the requested purpose and never selects it automatically",
    async (state) => {
      const hub = sample(),
        reply = update(hub);
      serviceFor(reply, "bailian").models[0][state].push("voice_input");
      const calls = gateway(reply);
      const result = await verifyChoice(hub, pending);
      expect(calls).toEqual([
        {
          url: path + "/verify",
          method: "POST",
          body: {
            ...pending,
            revision: initial,
            request_id: expect.stringMatching(/^[0-9a-f]{32}$/),
            confirm: true,
            accept_metered: true,
          },
        },
      ]);
      expect(result.tasks).toEqual(hub.tasks);
      expect(
        statusFor(serviceFor(result, "bailian").models[0], "voice_input"),
      ).toBe(state);
      expect(selectable(result, pending)).toBe(state === "verified");
      expect(selectable(result, { ...pending, task: "voice_output" })).toBe(
        true,
      );
    },
  );
  it("rejects unrelated success and permission changes, and never retries a failed trial", async () => {
    const hub = sample(),
      reply = update(hub);
    const unauthorized = Response.json(
      { error: { code: "login_required", message: "unauthorized" } },
      { status: 401 },
    );
    const altered = update(hub, question);
    serviceFor(altered, "bailian").models[0].verified.push("voice_input");
    for (const result of [reply, altered, unauthorized]) {
      const calls = gateway(result);
      await expect(verifyChoice(hub, pending)).rejects.toMatchObject({
        code: result === unauthorized ? "login_required" : "stale",
      });
      expect(calls).toHaveLength(1);
    }
  });
  it("saves changed tasks only, keeps reading separate from input, and validates the reply", async () => {
    const hub = sample(),
      readout = { ...pending, task: "voice_output" as const };
    const picks = {
      chat: question,
      voice_output: readout,
      vision: taskFor(hub, "vision"),
    };
    const reply = update(hub, question, readout);
    const calls = gateway(reply);
    expect(await saveChoices(hub, picks)).toEqual(reply);
    expect(calls).toEqual([
      {
        url: path + "/choices",
        method: "PUT",
        body: {
          revision: initial,
          confirm: true,
          items: [question, readout],
        },
      },
    ]);
    expect(taskFor(reply, "voice_input").service).toBe("local");
    const bad = update(hub, question);
    gateway(bad);
    await expect(saveChoices(hub, picks)).rejects.toMatchObject({
      code: "stale",
    });
    const noCalls = gateway();
    for (const draft of [{}, { chat: pending }, { voice_input: pending }])
      await expect(saveChoices(hub, draft)).rejects.toMatchObject({
        code: "stale",
      });
    expect(noCalls).toEqual([]);
  });
  it.each([true, false])(
    "disables or clears a service without changing any other draft or enabling a new provider, clear=%s",
    async (clear) => {
      const hub = sample();
      Object.assign(taskFor(hub, "chat"), question);
      const reply = update(hub);
      const affected = serviceFor(reply, "aihubmix");
      if (clear)
        reply.services = reply.services.filter((s) => s.id !== affected.id);
      else Object.assign(affected, { enabled: false, models: [] });
      Object.assign(taskFor(reply, "chat"), {
        service: "local",
        model: "local",
        fallback: true,
      });
      const calls = gateway(reply);
      const next = await storeService(hub, {
        id: "aihubmix",
        draft: { ...draft("aihubmix"), enabled: false },
        clear,
      });
      expect(calls[0].body).toEqual({
        service: "aihubmix",
        name: clear ? "" : names.aihubmix,
        base_url: address("aihubmix"),
        api_key: "",
        revision: initial,
        enabled: false,
        confirm: true,
        clear,
      });
      const text = {
        ...question,
        service: "ark" as const,
        task: "text" as const,
      };
      expect(keepValid(next, { chat: question, text })).toEqual({ text });
      expect(changes(next, localDraft(next))).toEqual([
        { task: "chat", service: "local", model: "local" },
      ]);
    },
  );
});

describe("static configuration markup with mocked data only", () => {
  function view(mode: "api" | "model" | "qwen", hub = sample()) {
    return renderToStaticMarkup(
      <ConfigureModels
        hub={hub}
        mode={mode}
        navigate={vi.fn()}
        install={vi.fn()}
        reload={vi.fn()}
        close={vi.fn()}
      />,
    );
  }
  it("opens a brand-independent new endpoint with no implicit connection, probe or saved key", () => {
    const hub = { ...sample(), services: [] };
    const calls = gateway();
    const id = newServiceId();
    expect(id).toMatch(/^s_[a-f0-9]{32}$/);
    expect(editingService(hub, id)).toEqual({
      id,
      base_url: "",
      name: "",
      has_key: false,
      enabled: false,
      models: [],
    });
    expect(() => editingService(hub, "custom")).toThrow();
    const settings = view("api", hub);
    expect(settings).toContain("添加接口");
    const form = renderToStaticMarkup(
      <ApiDialog
        hub={hub}
        initial={id}
        close={vi.fn()}
        models={vi.fn()}
        install={vi.fn()}
        reload={vi.fn()}
      />,
    );
    const labels = [
      "API 地址",
      "API Key",
      "接口名称",
      "选填",
      "读取模型",
      "手动补录",
      "启用此接口",
      "保存接口",
    ];
    for (const name of labels) expect(form).toContain(name);
    expect(form.indexOf("connection-secret")).toBeGreaterThan(
      form.indexOf("API 地址"),
    );
    expect(form.indexOf("接口名称")).toBeGreaterThan(
      form.indexOf("connection-secret"),
    );
    expect(form).toContain('type="password"');
    expect(form).toContain('aria-checked="false"');
    for (const brand of Object.values(names))
      expect(settings + form).not.toContain(brand);
    expect(settings).not.toContain("管理原千问语音");
    expect(calls).toEqual([]);
  });
  it("disambiguates identically named accounts including a shared five-character suffix", () => {
    const hub = sample();
    const a = "s_000000000000000000000000001abcde" as const;
    const b = "s_000000000000000000000000002abcde" as const;
    hub.services = [a, b].map((id) => ({
      ...editingService(hub, id),
      name: "同名账号",
      base_url: "https://example.org/custom/v1",
    }));
    expect(serviceName(hub, a)).toBe("同名账号 · 1abcde");
    expect(serviceName(hub, b)).toBe("同名账号 · 2abcde");
  });
  it("shows only connected legacy rows and all seven purposes without triggering probes", () => {
    const calls = gateway();
    const api = view("api");
    for (const name of Object.values(names)) expect(api).toContain(name);
    expect(api).toContain("已启用 3 项");
    const models = view("model");
    for (const task of purposes)
      expect(models).toContain('data-task="' + task + '"');
    expect(models).toContain("全部使用本机");
    expect(models).toContain("管理 API");
    expect(api).toContain("管理原千问语音");
    const old = renderToStaticMarkup(
      <ApiDialog
        hub={sample()}
        initial="ark"
        close={vi.fn()}
        models={vi.fn()}
        install={vi.fn()}
        reload={vi.fn()}
      />,
    );
    expect(old).toContain('type="password"');
    expect(old).toContain("手动添加");
    expect(old).toContain("添加另一个接口");
    expect(old).toContain("完成");
    expect(calls).toEqual([]);
  });
  it("distinguishes unknown catalog entries, pending, denied, and verified per-task status", () => {
    const hub = sample();
    const markup = renderToStaticMarkup(
      <ModelDirectory
        name="虚构服务"
        back={vi.fn()}
        models={[
          ...serviceFor(hub, "aihubmix").models,
          ...serviceFor(hub, "bailian").models,
          entry("denied-only", ["vision"], [], ["vision"]),
        ]}
      />,
    );
    for (const label of [
      "只看语音",
      "暂无适用任务",
      "待验证",
      "未开通",
      "可用",
      "语音朗读",
      "语音输入",
    ])
      expect(markup).toContain(label);
  });
  it("does not insert an example directory when the device has none", () => {
    const hub = sample();
    hub.services = [];
    const api = view("api", hub);
    expect(api).toContain("添加 OpenAI 兼容接口");
    expect(api).toContain("还没有添加接口");
    for (const name of Object.values(names)) expect(api).not.toContain(name);
    expect(api).not.toContain("已收录");
    expect(api).not.toContain("fiction-01");
    expect(view("model", hub)).toContain("本机 · voice_input");
  });
});
