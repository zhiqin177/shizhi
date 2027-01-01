// @vitest-environment node
// Static markup and transport only. No browser, API, camera or real user data.
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { InputMenu } from "@/components/companion-rail/input-menu";
import { allowed, gateway } from "@/lib/gateway";
import { bodyLimit, deadline } from "@/lib/management";
import { purposes } from "@/lib/model-hub";
import {
  confirmPublic,
  previewPublic,
  visionTarget,
} from "@/lib/reading-vision";

const root = "/api/v1/desk/reading/pins/vision/";
const signal = new AbortController().signal;
const png =
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYGAAAAAEAAH2FzhVAAAAAElFTkSuQmCC";
const original =
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAAC3RFWHRuYW1lAHVudXNlZMZiiCUAAAAMSURBVHicY2BgYAAAAAQAAfYXOFUAAAAASUVORK5CYII=";
const sha256 =
  "c47dd9465c00e9a0c8b85e9ea58d3034a0d23b9cf926113602f3460752a4eb96";
const file = () =>
  new File([Buffer.from(original, "base64")], "untouched-local-name.png", {
    type: "image/png",
  });
const selected = {
  service: `s_${"f".repeat(32)}` as const,
  model: "synthetic-vision",
  config_revision: "a".repeat(32),
};
const binding = {
  ...selected,
  revision: "b".repeat(32),
  base_url: "https://public-vision.example.com/v1",
  width: 1,
  height: 1,
  sha256,
};
const target = {
  ...selected,
  name: "虚构读图服务",
  base_url: binding.base_url,
};
const offer = {
  ...binding,
  schema_version: "reading.vision.preview.v1",
  metered: true,
  ticket: "c".repeat(64),
} as const;
const response = {
  ...binding,
  schema_version: "reading.vision.v1",
  text: "一艘虚构的船。",
};
const body = { ...selected, content: png, mime: "image/png" };
const fetcher = vi.fn();
function reply(value: unknown) {
  fetcher.mockResolvedValueOnce(Response.json(value));
}
beforeEach(() => {
  fetcher.mockReset();
  vi.stubGlobal("fetch", fetcher);
  vi.stubGlobal("location", { pathname: "/today" });
  vi.stubGlobal("createImageBitmap", async () => ({
    width: 1,
    height: 1,
    close: vi.fn(),
  }));
  vi.stubGlobal("document", {
    createElement: () => ({
      getContext: () => ({ fillRect: vi.fn(), drawImage: vi.fn() }),
      toDataURL: () => "data:image/png;base64," + original,
    }),
  });
});

describe("Public picture task", () => {
  it("keeps the existing add commands and a separate per-image entry", () => {
    const noop = vi.fn();
    const html = renderToStaticMarkup(
      <InputMenu
        active="add"
        id="menu"
        provider="local"
        status=""
        close={noop}
        open={noop}
        upload={noop}
        choose={noop}
        selectSkill={noop}
        selectModel={noop}
        refresh={noop}
      />,
    );
    for (const label of ["添加文件", "引用原文", "调用 Skill", "读公开图片"])
      expect(html).toContain(label);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each(["preview", "confirm"])(
    "allows only desktop POST for %s",
    async (key) => {
      const path = root + key;
      const none = new URLSearchParams();
      expect(allowed(path, "POST", none)).toBe(true);
      expect(allowed(path, "GET", none)).toBe(false);
      expect(
        allowed(path, "POST", new URLSearchParams({ query: "extra" })),
      ).toBe(false);
      expect(allowed(path.replace("/desk/", "/phone/"), "POST", none)).toBe(
        false,
      );
      expect(bodyLimit("reading/pins/vision/" + key, "POST")).toBe(
        3 * 1024 * 1024,
      );
      if (key === "confirm")
        expect(deadline("reading/pins/vision/" + key, "POST")).toBe(90_000);
      const host = "127.0.0.1:49819",
        origin = "http://" + host;
      for (const mode of [{ demo: true }, { demo: false, development: true }]) {
        const request = new Request(origin + path, {
          method: "POST",
          headers: {
            host,
            origin,
            "content-type": "application/json",
            "x-shizhi-action": "1",
            "sec-fetch-site": "same-origin",
          },
          body: "{}",
        });
        expect((await gateway(request, mode)).status).toBe(403);
      }
      expect(fetcher).not.toHaveBeenCalled();
    },
  );

  it("uses only the newly chosen PNG pixels and sends exactly the confirmed scope", async () => {
    reply(offer);
    const draft = await previewPublic(target, file(), signal);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0][0]).toBe(root + "preview");
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual(body);
    expect(draft.content).toBe(png);
    reply(response);
    expect(await confirmPublic(target, draft, signal)).toBe(response.text);
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(fetcher.mock.calls[1][0]).toBe(root + "confirm");
    expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({
      ...body,
      revision: binding.revision,
      ticket: offer.ticket,
      sha256,
      public_only: true,
      confirm: true,
      accept_metered: true,
    });
  });
  it.each([
    { service: "custom" },
    { service: "s_" + "F".repeat(32) },
    { model: "other-model" },
    { width: 2 },
    { sha256: "f".repeat(64) },
    { config_revision: "e".repeat(32) },
    { base_url: "https://mismatch.example.com/v1" },
    { pin_id: "f".repeat(32) },
  ])("rejects mismatched preview or response %o", async (change) => {
    reply({ ...offer, ...change });
    await expect(previewPublic(target, file(), signal)).rejects.toThrow();
    reply({ ...response, ...change });
    await expect(
      confirmPublic(target, { ...offer, content: png }, signal),
    ).rejects.toThrow();
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
  it("does not send a changed target or a cancelled request", async () => {
    const draft = { ...offer, content: png };
    await expect(
      confirmPublic({ ...target, model: "changed" }, draft, signal),
    ).rejects.toThrow();
    await expect(
      confirmPublic(target, draft, AbortSignal.abort()),
    ).rejects.toThrow();
    await expect(
      previewPublic(
        target,
        new File(["https://external.invalid/a"], "x.png", {
          type: "image/png",
        }),
        signal,
      ),
    ).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
  });
  it("uses the selected account even when names and models coincide", async () => {
    const other = "s_" + "b".repeat(32);
    reply({
      schema_version: "model.hub.v1",
      revision: "1".repeat(32),
      config_revision: selected.config_revision,
      metered_allowed: true,
      services: [other, selected.service].map((id) => ({
        id,
        name: target.name,
        enabled: true,
        has_key: true,
        base_url:
          id === other ? "https://other.example.com/v1" : binding.base_url,
        models: [
          {
            id: selected.model,
            tasks: ["vision"],
            verified: ["vision"],
            denied: [],
            manual: true,
          },
        ],
      })),
      tasks: purposes.map((task) => ({
        task,
        service: task === "vision" ? selected.service : "local",
        model: task === "vision" ? selected.model : "local",
        fallback: false,
        local_options: [{ id: "local", label: "本机", selectable: true }],
      })),
    });
    const active = await visionTarget(signal);
    expect(active?.name).toContain(target.name);
    expect(active?.name).not.toBe(target.name);
    expect(active?.service).toBe(selected.service);
    expect(active?.base_url).toBe(binding.base_url);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
  it("honors local fallback without uploading a picture", async () => {
    reply({
      schema_version: "model.hub.v1",
      revision: "1".repeat(32),
      config_revision: "2".repeat(32),
      metered_allowed: false,
      services: ["aihubmix", "bailian", "ark", "custom"].map((id) => ({
        id,
        name: "测试",
        enabled: false,
        has_key: false,
        base_url: "",
        models: [],
      })),
      tasks: purposes.map((task) => ({
        task,
        service: "local",
        model: "local",
        fallback: task === "vision",
        local_options: [{ id: "local", label: "本机", selectable: true }],
      })),
    });
    expect(await visionTarget(signal)).toBeNull();
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0][0]).toBe("/api/v1/desk/settings/model-hub");
  });
});
