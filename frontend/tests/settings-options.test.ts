import { afterEach, describe, expect, it, vi } from "vitest";
import {
  defaults,
  type Appearance,
} from "@/components/desktop-reader/appearance";
import {
  forReader,
  saveTypography,
  updateChanges,
  type Typography,
} from "@/components/desktop-reader/typography";
import { darkPaper, faces, leading, papers, sizes } from "@/lib/print-settings";
import { prefs } from "@/lib/read-preferences";
import {
  outline,
  settingsMatches,
  visiblePanel,
} from "@/lib/settings-navigation";
import { readingAllowed } from "@/lib/reading-routes";
import {
  readCatalog,
  readSummary,
  reviewedChanges,
  saveCatalog,
} from "@/lib/settings-models";
import {
  verifyTopics,
  saveSkill,
  rank,
  setRank,
  subjects,
} from "@/lib/settings-preferences";
import { type Choices } from "@/lib/journal";
import {
  commitSchedule,
  dailyPlan,
  planLabel,
  presets,
  sourceTarget,
} from "@/lib/settings-schedules";
import { discoveryView, source } from "@/lib/operations";
import { updateDiscovery } from "@/lib/settings-discovery";
import { readSpeed, saveSpeed, speeds } from "@/lib/readout-speed";
import { playPcm } from "@/lib/qwen-voice";
import { playLocal, stopReadout } from "@/lib/local-readout";

afterEach(() => {
  stopReadout();
  vi.unstubAllGlobals();
});
const signal = () => new AbortController().signal;
const synthetic = (result: unknown) => {
  const send = vi.fn(() => Promise.resolve(Response.json(result)));
  vi.stubGlobal("fetch", send);
  return send;
};

describe("Settings section selection and access boundaries", () => {
  it("derives the highlight from the section edges, including shorter last sections", () => {
    const rows = outline.map((key, i) => ({ key, top: i * 159 - 248 }));
    expect(visiblePanel(rows, false)).toBe("preferences");
    expect(visiblePanel(rows, true)).toBe("devices");
    expect(visiblePanel([], false)).toBe("sources");
    expect(new Set(outline).size).toBe(7);
  });
  it("routes searches to the separate editors and the seven section keys", () => {
    expect(settingsMatches("ＡＰＩ 密钥")).toEqual(["api"]);
    expect(settingsMatches("模型配置 检索")).toEqual(["model"]);
    expect(settingsMatches("朗读")).toEqual(["models"]);
    expect(settingsMatches("写回")).toEqual(["permissions"]);
    expect(settingsMatches("zzz")).toEqual([]);
    for (const panel of outline) expect(settingsMatches("")).toContain(panel);
  });
  it("only permits exact desktop summary reads and model changes", () => {
    const route = (suffix: string, method: string, q = "") =>
      readingAllowed(
        "settings/models" + suffix,
        method,
        new URLSearchParams(q),
      );
    expect(route("/summary", "GET")).toBe(true);
    expect(route("", "PUT")).toBe(true);
    expect(route("/text", "PUT")).toBe(true);
    for (const [path, method, q] of [
      ["/summary", "PUT"],
      ["/summary", "POST"],
      ["/summary", "GET", "fields=secrets"],
      ["/confirm", "PUT"],
      ["", "PUT", "owner=foreign"],
      ["", "DELETE"],
    ])
      expect(route(path, method, q)).toBe(false);
  });
});

const old = prefs.parse({
  font: "mono",
  font_size: 27,
  line_height: 1.87,
  paper: "custom",
  custom_color: "#EEFFDD",
  theme: "light",
});
const baseline: Typography = {
  schema_version: "reading.space.v1",
  version: 12,
  preferences: old,
  defaults: old,
  preview: { text: "虚构试读", background: "#EEFFDD", foreground: "#191919" },
};
function receipt() {
  const requests: unknown[] = [];
  vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
    const { version, preferences, confirm } = JSON.parse(String(init.body));
    requests.push({ version, confirm, method: init.method });
    return Response.json({ ...baseline, version: version + 1, preferences });
  });
  return requests;
}
describe("Typography settings in the actual desktop reader contract", () => {
  it.each(faces)(
    "round-trips $label at every size, line height and paper",
    async (font) => {
      const requests = receipt();
      for (const size of sizes)
        for (const line of leading)
          for (const paper of papers) {
            const value: Appearance = {
              font: font.key,
              size: size.key,
              line: line.key,
              paper: paper.key,
            };
            const updated = await saveTypography(baseline, value, value);
            expect(forReader(updated.preferences)).toEqual(value);
            expect(updated.preferences.theme).toBe(
              darkPaper(value.paper) ? "dark" : "light",
            );
          }
      expect(requests).toHaveLength(280);
      expect(requests[0]).toEqual({
        version: 12,
        confirm: true,
        method: "PUT",
      });
    },
  );
  it("undoing a change keeps a custom paper and an older size when only the font is edited", async () => {
    receipt();
    const start = forReader(old);
    const small = updateChanges(start, {}, { size: 22 });
    const reverted = updateChanges(start, small, { size: start.size });
    expect(reverted).toEqual({});
    expect(updateChanges(defaults, { size: 20 }, { size: 19 })).toEqual({});
    const chosen = { ...start, font: "kai" } as const;
    const saved = await saveTypography(
      baseline,
      chosen,
      updateChanges(start, reverted, { font: "kai" }),
    );
    expect(saved.preferences).toEqual({ ...old, font: "kai" });
  });
  it("does not accept an incomplete or stale style write", async () => {
    synthetic(baseline);
    await expect(
      saveTypography(baseline, defaults, defaults),
    ).rejects.toMatchObject({ code: "stale" });
  });
});

const example = source.parse({
  id: "a".repeat(32),
  kind: "grok_folder",
  version: 7,
  label: "虚构资料夹",
  location: "示例位置",
  enabled: true,
  automatic: true,
  project_id: null,
  schedule: dailyPlan(["09:00"]),
  last_attempt: null,
  last_success: null,
  recent: null,
});
describe("Source scope and saved schedules", () => {
  it.each(["questions", "news", "projects"] as const)(
    "has eight distinct valid %s schedule choices",
    (kind) => {
      const options = presets(kind);
      expect(new Set(options.map(planLabel)).size).toBe(8);
      for (const schedule of options) {
        expect(
          source.parse({
            ...example,
            schedule,
            automatic: schedule.mode !== "manual",
          }).schedule,
        ).toEqual(schedule);
        if (kind === "projects" && schedule.mode !== "manual")
          expect(schedule).toMatchObject({
            mode: "fixed",
            days: [1, 2, 3, 4, 5, 6, 7],
            times: [expect.any(String)],
          });
      }
    },
  );
  it("cannot start collection for paused, revoked or unmatched sources via a schedule", async () => {
    const send = synthetic({});
    for (const target of [
      { ...example, enabled: false, automatic: false },
      {
        ...example,
        enabled: false,
        automatic: false,
        profile_access: "revoked" as const,
      },
      { ...example, profile_access: "granted" as const },
      { ...example, kind: "reports" as const },
    ]) {
      const row = sourceTarget(target);
      expect(row.blocked).toBeTruthy();
      await expect(
        commitSchedule(row, dailyPlan(["07:00"]), null),
      ).rejects.toMatchObject({ code: "stale" });
    }
    expect(send).not.toHaveBeenCalled();
  });
  it("checks source, access and committed schedule instead of trusting ACK", async () => {
    const target = sourceTarget(example);
    const plan = dailyPlan(["18:00"]);
    for (const changed of [
      { id: "b".repeat(32) },
      { version: 7 },
      { schedule: example.schedule },
      { location: "别的位置" },
      { project_id: "e".repeat(32) },
    ]) {
      synthetic({ ...example, version: 8, schedule: plan, ...changed });
      await expect(commitSchedule(target, plan, null)).rejects.toMatchObject({
        code: "stale",
      });
    }
    synthetic({ ...example, version: 8, schedule: plan });
    expect((await commitSchedule(target, plan, null)).plan).toEqual(plan);
  });
  it("never scans while saving locations or stops on a mismatched selection", async () => {
    const inventory = discoveryView.parse({
      scan_enabled: false,
      scan_locations: ["personal"],
      version: 3,
      scanned_at: 0,
      dismissed: false,
      partial: false,
      apps: [],
    });
    const send = synthetic({
      ...inventory,
      scan_locations: ["system"],
      version: 4,
    });
    for (const action of ["stop", "save", "scan"] as const) {
      await expect(updateDiscovery(inventory, [], action)).rejects.toThrow();
      await expect(
        updateDiscovery(inventory, ["system", "system"], action),
      ).rejects.toThrow();
    }
    await expect(
      updateDiscovery({ ...inventory, scan_enabled: true }, ["system"], "stop"),
    ).rejects.toThrow();
    expect(send).not.toHaveBeenCalled();
    expect(
      (await updateDiscovery(inventory, ["system"], "save")).scan_enabled,
    ).toBe(false);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith(
      expect.stringMatching(/discovery\/locations$/),
      expect.objectContaining({ method: "PUT" }),
    );
  });
});

describe("Topics, reminders and built-in skills", () => {
  const current: Choices = {
    prefer: ["用户自定", "AI 动态"],
    reduce: ["语音交互"],
    days: 5,
    state: "active",
    version: 4,
    confirmed_at: 12,
    basis: "示例",
    default_days: 7,
  };
  it("lets a custom topic return to default and be moved again before saving", () => {
    const next = setRank(current, "用户自定", "默认");
    expect(rank(next, "用户自定")).toBe("默认");
    const again = setRank(next, "用户自定", "减少", current);
    expect(rank(again, "用户自定")).toBe("减少");
    expect(again.days).toBe(5);
    expect(verifyTopics(current, again)).toBeNull();
    expect(subjects(current)).toHaveLength(6);
    expect(rank(current, "用户自定")).toBe("优先");
  });
  it("rejects changing reminder days, duplicate topics, separators and overflow", () => {
    for (const patch of [
      { days: 0 },
      { reduce: ["ai 动态"] },
      { prefer: ["放映，画面"] },
      { prefer: ["甲", "乙", "丙", "丁", "戊", "己", "庚"] },
    ])
      expect(verifyTopics(current, { ...current, ...patch })).toBeTruthy();
    expect(
      verifyTopics(current, { days: 5, prefer: [], reduce: [] }),
    ).toBeNull();
  });
  it("rejects a receipt for another skill, a no-op or an old revision", async () => {
    const skill = {
      skill: "project-progress",
      title: "项目进度",
      version: 2,
      enabled: false,
      uses: 0,
      scope: "项目",
      limits: "示例",
      description: "示例",
      recipient: "本机",
    };
    const changed = { ...skill, enabled: true, version: 3 };
    for (const patch of [
      { skill: "other" },
      { enabled: false },
      { version: 1 },
    ]) {
      synthetic({ ...changed, ...patch });
      await expect(saveSkill(skill)).rejects.toMatchObject({ code: "stale" });
    }
    synthetic(changed);
    expect(await saveSkill(skill)).toMatchObject({ enabled: true, version: 3 });
  });
});

const catalog = {
  schema_version: "model.choices.v1",
  revision: "example-v1",
  advisory_only: true,
  items: ["text", "vision", "retrieval", "rerank"].map((task) => ({
    task,
    title: "示例",
    version: 2,
    selected: "off",
    recommended: "local",
    needs_confirmation: false,
    options: ["off", "local", "api"].map((key) => ({
      key,
      label: "选择",
      model: "示例",
      selectable: key !== "api",
      reason: "本机",
    })),
  })),
};
describe("Model preference receipts", () => {
  it("rejects a missing task or duplicated service key before enabling save", async () => {
    for (const items of [
      catalog.items.slice(1),
      [...catalog.items.slice(1), catalog.items[2]],
      catalog.items.map((m) => ({
        ...m,
        options: [m.options[0], m.options[0]],
      })),
    ]) {
      synthetic({ ...catalog, items });
      await expect(readCatalog(signal())).rejects.toMatchObject({
        code: "stale",
      });
    }
  });
  it("requires explicit selections with the full config revision and updated per-task versions", async () => {
    synthetic(catalog);
    const choices = await readCatalog(signal());
    expect(() => reviewedChanges(choices, { text: "api" })).toThrow();
    expect(() => reviewedChanges(choices, { vision: "off" })).toThrow();
    const patch = { text: "local", retrieval: "local" } as const;
    const body = reviewedChanges(choices, patch);
    expect(body).toEqual({
      items: [
        { task: "text", version: 2, choice: "local" },
        { task: "retrieval", version: 2, choice: "local" },
      ],
      revision: "example-v1",
      confirm: true,
    });
    const updated = catalog.items.map((row) =>
      row.task in patch ? { ...row, version: 3, selected: "local" } : row,
    );
    for (const result of [
      { revision: "other" },
      { items: updated.map((r, i) => (i === 2 ? { ...r, version: 2 } : r)) },
      {
        items: updated.map((r, i) =>
          i === 2 ? { ...r, needs_confirmation: true } : r,
        ),
      },
    ]) {
      synthetic({ ...catalog, items: updated, ...result });
      await expect(saveCatalog(choices, patch)).rejects.toMatchObject({
        code: "stale",
      });
    }
    const send = synthetic({ ...catalog, items: updated });
    expect((await saveCatalog(choices, patch)).items).toEqual(updated);
    expect(send).toHaveBeenCalledWith(
      expect.stringMatching(/settings\/models$/),
      expect.objectContaining({ body: JSON.stringify(body), method: "PUT" }),
    );
  });
  it("retains the not-yet-probed signal in the lightweight settings summary", async () => {
    const items = catalog.items.map((m) => ({
      task: m.task,
      label: "示例",
      selected: m.task === "vision" ? "ocr" : "local",
      deferred: m.task === "vision",
      review: false,
    }));
    synthetic({ schema_version: "model.summary.v1", items });
    expect((await readSummary(signal())).items).toEqual(items);
  });
});

describe("Local speech playback speed does not authorize any network traffic", () => {
  it.each(speeds)(
    "applies %sx to Web Speech and to returned PCM",
    async (speed) => {
      const network = synthetic({});
      const disk = new Map<string, string>();
      vi.stubGlobal("localStorage", {
        getItem: (k: string) => disk.get(k) ?? null,
        setItem: (k: string, v: string) => disk.set(k, v),
      });
      expect(saveSpeed(speed)).toBe(true);
      expect(readSpeed()).toBe(speed);

      let local = 0;
      vi.stubGlobal("SpeechSynthesisUtterance", class {});
      const synth = {
        getVoices: () => [
          { voiceURI: "example", lang: "zh-CN", localService: true },
        ],
        speak: (utterance: SpeechSynthesisUtterance) => {
          local = utterance.rate;
        },
        cancel: vi.fn(),
      };
      const top = Object.assign(new EventTarget(), { speechSynthesis: synth });
      vi.stubGlobal("window", Object.assign(top, { top }));
      vi.stubGlobal(
        "document",
        Object.assign(new EventTarget(), { hidden: false }),
      );
      playLocal("虚构样本", signal(), () => {});
      stopReadout();
      expect(local).toBe(speed);

      const node = {
        playbackRate: { value: 0 },
        connect: vi.fn(),
        disconnect: vi.fn(),
        onended: () => {},
        start: () => node.onended(),
      };
      vi.stubGlobal(
        "AudioContext",
        class {
          createBufferSource() {
            return node;
          }
          createBuffer() {
            return { getChannelData: () => new Float32Array(1) };
          }
          async resume() {}
          async close() {}
        },
      );
      await playPcm(new Uint8Array([0, 0]), 24000, signal());
      expect(node.playbackRate.value).toBe(speed);
      expect(node.disconnect).toHaveBeenCalled();
      expect(network).not.toHaveBeenCalled();
    },
  );
  it("never trusts a damaged or unavailable browser preference", () => {
    vi.stubGlobal("localStorage", {
      getItem: () => "9e9",
      setItem: () => {
        throw new Error("disabled");
      },
    });
    expect(readSpeed()).toBe(1);
    expect(saveSpeed(2)).toBe(false);
  });
});
