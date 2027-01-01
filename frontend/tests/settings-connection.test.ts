import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  probe,
  readSetup,
  storeApi,
  storeVoice,
  type Setup,
} from "@/lib/settings-connection";
import {
  afterSetup,
  loadBundle,
  saveBundle,
  type Bundle,
} from "@/lib/settings-bundle";
import { type Catalog } from "@/lib/settings-models";
import { revoked } from "@/lib/desk-reads";
import { recentErrors, ReadError } from "@/lib/client";

const now = "a".repeat(32),
  next = "b".repeat(32),
  signal = new AbortController().signal;
const setup: Setup = {
  cfg: {
    base_url: "https://api.example.com/v1",
    model: "test-chat",
    revision: now,
    enabled: true,
    has_key: true,
    metered_allowed: true,
    chatgpt_model: "",
    deepseek_model: "test",
  },
  qwen: {
    schema_version: "voice.qwen.v1",
    revision: now,
    enabled: true,
    has_key: true,
    metered: true,
    model: "qwen-audio-3.1-realtime-plus",
  },
};
const draft = {
  base_url: setup.cfg.base_url,
  model: setup.cfg.model,
  key: "",
  enabled: true,
};
const reply = {
  schema_version: "api.check.v1",
  revision: now,
  kind: "models",
  models: ["a", "b"],
  elapsed_ms: 11,
};
const catalog: Catalog = {
  revision: now,
  advisory_only: true,
  schema_version: "model.choices.v1",
  items: (["text", "vision", "retrieval", "rerank"] as const).map((task) => ({
    task,
    title: task,
    version: 1,
    needs_confirmation: false,
    recommended: "local",
    selected: "off",
    options: (["off", "local", "api"] as const).map((key) => ({
      key,
      label: key,
      selectable: true,
      model: key,
      reason: key,
    })),
  })),
};
const input = {
  schema_version: "voice.input.v1",
  revision: now,
  config_revision: now,
  preferred: "local",
  effective: "local",
  verified: false,
  model: "",
  api_ready: true,
  api_model: "test-chat",
  api_target: setup.cfg.base_url,
  qwen_ready: true,
  metered_allowed: true,
} as const;
const bundle: Bundle = { catalog, input };
function gateway(...responses: unknown[]) {
  const trace: {
    url: string;
    method: string;
    body: Record<string, unknown>;
  }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, opts: RequestInit) => {
      trace.push({
        url,
        method: opts.method!,
        body: JSON.parse(String(opts.body ?? "{}")),
      });
      const data = responses.shift();
      if (!data) throw Error("Unexpected call");
      return data instanceof Response ? data : Response.json(data);
    }),
  );
  return trace;
}
beforeEach(() => {
  vi.stubGlobal("location", { pathname: "/today" });
  vi.stubGlobal("window", new EventTarget());
  gateway();
});

describe("scoped API and speech settings", () => {
  it("binds the two settings panels to one revision", async () => {
    gateway(setup.cfg, setup.qwen);
    expect(await readSetup(signal)).toEqual(setup);
    gateway(setup.cfg, { ...setup.qwen, revision: next });
    await expect(readSetup(signal)).rejects.toMatchObject({ status: 409 });
  });
  it("never reuses the current key after a path change", async () => {
    const calls = gateway();
    const changed = { ...draft, base_url: draft.base_url + "/other" };
    await expect(
      probe(setup, { kind: "models", draft: changed }, signal),
    ).rejects.toMatchObject({ code: "key_required" });
    await expect(storeApi(setup.cfg, changed, false)).rejects.toMatchObject({
      code: "key_required",
    });
    expect(calls).toHaveLength(0);
  });
  it("does not send a generation or a secret to list saved models", async () => {
    const calls = gateway(reply);
    expect(await probe(setup, { kind: "models", draft }, signal)).toEqual(
      reply,
    );
    expect(calls).toHaveLength(1);
    expect(calls[0]).toMatchObject({
      method: "POST",
      url: "/api/v1/desk/settings/api/check",
      body: {
        kind: "models",
        confirm: true,
        accept_metered: false,
        setup: { revision: now },
      },
    });
    expect(calls[0].body.setup).not.toHaveProperty("api_key");
  });
  it.each([
    { ...reply, revision: next },
    { ...reply, models: ["x", "x"] },
    { ...reply, models: [] },
    { ...reply, models: ["not a model"] },
    { ...reply, kind: "text" },
    { ...reply, key: "not returned" },
  ])("rejects malformed or stale replies %#", async (value) => {
    gateway(value);
    await expect(
      probe(setup, { kind: "models", draft }, signal),
    ).rejects.toMatchObject({ code: "stale" });
  });
  it("does not treat a provider or billing rejection as loss of desktop credentials", async () => {
    const calls = gateway(
      Response.json(
        { error: { code: "probe_auth", message: "fictional-secret" } },
        { status: 422 },
      ),
    );
    await expect(
      probe(
        setup,
        { kind: "text", draft: { ...draft, key: "fictional-secret" } },
        signal,
      ),
    ).rejects.toMatchObject({ code: "probe_auth", status: 422 });
    expect(JSON.stringify(recentErrors())).not.toContain("fictional-secret");
    expect(revoked(new ReadError("probe_confirmation", 403))).toBe(false);
    expect(revoked(new ReadError("permission_denied", 403))).toBe(true);
    await expect(
      probe(
        { ...setup, cfg: { ...setup.cfg, metered_allowed: false } },
        { kind: "qwen", draft },
        signal,
      ),
    ).rejects.toMatchObject({ code: "probe_confirmation" });
    expect(calls).toHaveLength(1);
  });
  it("separates the two POST bodies and never returns credentials", async () => {
    const calls = gateway(
      { ...reply, kind: "qwen", models: [] },
      { ...reply, kind: "text", models: [] },
    );
    await probe(
      setup,
      { kind: "qwen", draft: { ...draft, key: "mock-voice" } },
      signal,
    );
    await probe(
      setup,
      { kind: "text", draft: { ...draft, key: "mock-text" } },
      signal,
    );
    expect(calls[0].body.setup).toEqual({
      revision: now,
      key: "mock-voice",
      enabled: true,
      confirm: true,
    });
    expect(calls[1].body.setup).toMatchObject({
      api_key: "mock-text",
      model: draft.model,
    });
    expect(calls[0].body.request_id).not.toEqual(calls[1].body.request_id);
  });
  it("distinguishes disabled and removed accounts, with no test requests", async () => {
    const calls = gateway(
      { ...setup.cfg, revision: next, enabled: false },
      { ...setup.qwen, revision: next, enabled: false, has_key: false },
    );
    await storeApi(setup.cfg, { ...draft, enabled: false }, false);
    await storeVoice(
      setup.qwen,
      { enabled: false, key: "discarded" },
      true,
      signal,
    );
    expect(calls.map((c) => c.method)).toEqual(["PUT", "PUT"]);
    expect(calls[1].body).toEqual({
      revision: now,
      confirm: true,
      key: "",
      enabled: false,
      clear: true,
    });
    gateway({ ...setup.cfg, revision: next });
    await expect(storeApi(setup.cfg, draft, true)).rejects.toMatchObject({
      code: "stale",
    });
  });
  it("refuses to rebase task changes after another tab has saved", async () => {
    const data = {
      catalog: { ...catalog, revision: next },
      input: { ...input, config_revision: next },
    };
    expect(afterSetup(bundle, data, next)).toBe(data);
    expect(() =>
      afterSetup(
        bundle,
        { ...data, input: { ...data.input, revision: next } },
        next,
      ),
    ).toThrow();
    expect(() =>
      afterSetup(
        bundle,
        {
          ...data,
          catalog: {
            ...data.catalog,
            items: catalog.items.map((r) => ({ ...r, version: 2 })),
          },
        },
        next,
      ),
    ).toThrow();
    gateway(catalog, data.input);
    await expect(loadBundle(signal)).rejects.toMatchObject({ status: 409 });
  });
  it("uses one transactional write and a validated readback for a combined change", async () => {
    const saved = {
      ...input,
      revision: next,
      preferred: "qwen",
      effective: "qwen",
      verified: true,
      model: setup.qwen.model,
    };
    const changed = {
      ...catalog,
      items: catalog.items.map((r) =>
        r.task === "text" ? { ...r, selected: "api", version: 2 } : r,
      ),
    };
    const calls = gateway(saved, changed);
    await saveBundle(
      bundle,
      { text: "api" },
      { engine: "qwen", model: "unused" },
      signal,
    );
    expect(calls.map((c) => c.method)).toEqual(["PUT", "GET"]);
    expect(calls[0].body).toMatchObject({
      preferred: "qwen",
      accept_metered: true,
      choices: {
        confirm: true,
        revision: now,
        items: [{ task: "text", version: 1, choice: "api" }],
      },
    });
    gateway(saved, catalog);
    await expect(
      saveBundle(
        bundle,
        { text: "api" },
        { engine: "qwen", model: "" },
        signal,
      ),
    ).rejects.toMatchObject({ status: 409 });
  });
});
