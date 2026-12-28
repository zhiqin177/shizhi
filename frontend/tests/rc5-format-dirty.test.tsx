import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FormatPanel } from "@/components/reading-settings-format";
import {
  defaults,
  loadAppearance,
  saveAppearance,
} from "@/components/desktop-reader/appearance";
import type { Typography } from "@/components/desktop-reader/typography";

const preferences: Typography["preferences"] = {
  font: "serif",
  font_size: 19,
  line_height: 1.79,
  paper: "white",
  theme: "light",
  custom_color: "#F9ECD2",
};
const record: Typography = {
  schema_version: "reading.space.v1",
  version: 4,
  preferences,
  defaults: { ...preferences, font: "system", font_size: 18, line_height: 1.8 },
  preview: {
    text: "虚构排版样例",
    background: "#FFFFFF",
    foreground: "#112233",
  },
};
type Put = Pick<Typography, "preferences" | "version"> & { confirm: boolean };
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));
const plus = "A ＋ 放大字号";
const minus = "A − 缩小字号";

async function open(
  initial = record,
  reply?: (body: Put) => Response | Promise<Response>,
) {
  const writes: Put[] = [];
  const requests = vi.fn(async (url: string, init: RequestInit) => {
    if (url !== "/api/v1/desk/reading/space/settings")
      throw Error("unexpected path");
    if (init.method === "GET") return Response.json(initial);
    if (init.method !== "PUT") throw Error("unexpected method");
    const body: Put = JSON.parse(String(init.body));
    writes.push(body);
    return reply
      ? reply(body)
      : Response.json({
          ...initial,
          version: body.version + 1,
          preferences: body.preferences,
        });
  });
  vi.stubGlobal("fetch", requests);
  render(<FormatPanel />);
  await screen.findByRole("group", { name: "阅读排版选项" });
  return { writes, requests };
}

function expectDirty(dirty: boolean) {
  const blocked = (kind: string) =>
    !window.dispatchEvent(new Event(kind, { cancelable: true }));
  expect({
    notice: !!screen.queryByText("修改尚未保存"),
    navigate: blocked("shizhi-leave"),
    reload: blocked("beforeunload"),
  }).toEqual({ notice: dirty, navigate: dirty, reload: dirty });
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("设置页阅读排版的未保存提示和离开保护", () => {
  it("19 → 20 → 19 clears both guards without saving", async () => {
    const { requests } = await open();
    expect(screen.getByText("19 px · 素白")).toBeVisible();
    expectDirty(false);
    click(plus);
    expect(screen.getByText("20 px · 素白")).toBeVisible();
    expectDirty(true);
    click(minus);
    expect(screen.getByText("19 px · 素白")).toBeVisible();
    expectDirty(false);
    expect(requests).toHaveBeenCalledOnce();
    expect(localStorage.length).toBe(0);
  });

  it("treats identical choices as clean and keeps a second field dirty until both are undone", async () => {
    const { requests } = await open();
    click("素白");
    click("宋体");
    for (const name of ["字号", "行距"]) {
      fireEvent.click(
        within(screen.getByRole("group", { name })).getByText("标准"),
      );
    }
    click("恢复默认");
    expectDirty(false);
    click("黑体");
    click("暖纸");
    click("宋体");
    expectDirty(true);
    click("素白");
    expectDirty(false);
    expect(requests).toHaveBeenCalledOnce();
  });

  it("keeps a first-use browser choice until confirmed, then compares against the successful save", async () => {
    const local = { ...defaults, size: 21, line: 40, paper: "warm" } as const;
    saveAppearance(local);
    const { writes } = await open({
      ...record,
      version: 1,
      preferences: record.defaults,
    });
    expect(screen.getByText("21 px · 暖纸")).toBeVisible();
    click(plus);
    click(minus);
    expectDirty(false);
    click("恢复默认");
    expectDirty(true);
    expect(loadAppearance()).toEqual(local);
    expect(writes).toEqual([]);
    click("保存排版");
    await screen.findByText(/排版已保存/);
    expect(writes).toEqual([{ version: 1, confirm: true, preferences }]);
    expect(loadAppearance()).toEqual(defaults);
    expectDirty(false);
    click(plus);
    expectDirty(true);
    click(minus);
    expectDirty(false);
    click("黑体");
    click("保存排版");
    await screen.findByText(/排版已保存/);
    expect(writes[1]).toEqual({
      version: 2,
      confirm: true,
      preferences: { ...preferences, font: "sans" },
    });
  });

  it("preserves clamped size, imprecise spacing and legacy paper after undoing them and saving just a font change", async () => {
    const legacy = {
      ...preferences,
      font_size: 14,
      line_height: 2.2,
      paper: "custom",
    } as const;
    const { writes } = await open({ ...record, preferences: legacy });
    expect(screen.getByText("16 px · 素白")).toBeVisible();
    click(plus);
    click(minus);
    click("深色");
    click("素白");
    click("紧凑");
    fireEvent.click(
      within(screen.getByRole("group", { name: "行距" })).getByText("标准"),
    );
    expectDirty(false);
    click("黑体");
    expectDirty(true);
    click("保存排版");
    await screen.findByText(/排版已保存/);
    expect(writes[0]).toEqual({
      version: 4,
      confirm: true,
      preferences: { ...legacy, font: "sans" },
    });
    expectDirty(false);
  });

  it("removes both leave guards as soon as the saved status is in the document", async () => {
    await open();
    click(plus);
    expectDirty(true);
    const observed: boolean[][] = [];
    const observer = new MutationObserver(() => {
      if (!screen.queryByText(/排版已保存/)) return;
      observed.push(
        ["shizhi-leave", "beforeunload"].map((kind) =>
          window.dispatchEvent(new Event(kind, { cancelable: true })),
        ),
      );
    });
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
    });
    try {
      click("保存排版");
      await screen.findByText(/排版已保存/);
      expect(observed.length).toBeGreaterThan(0);
      for (const allowed of observed) expect(allowed).toEqual([true, true]);
      expectDirty(false);
    } finally {
      observer.disconnect();
    }
  });

  it("only an explicit reset normalizes legacy values that already look like the defaults", async () => {
    const legacy = {
      ...preferences,
      line_height: 1.8,
      paper: "custom",
    } as const;
    const { writes } = await open({ ...record, preferences: legacy });
    expect(screen.getByText("19 px · 素白")).toBeVisible();
    click("素白");
    expectDirty(false);
    click("恢复默认");
    expectDirty(true);
    click("素白");
    expectDirty(true);
    expect(writes).toHaveLength(0);
    expect(localStorage.length).toBe(0);
    click("保存排版");
    await screen.findByText(/排版已保存/);
    expect(writes[0].preferences).toEqual(preferences);
    click("恢复默认");
    expectDirty(false);
  });

  it("undoes a reset without retaining a synthetic line-height change", async () => {
    const { writes } = await open({
      ...record,
      preferences: { ...preferences, font_size: 20, line_height: 1.7 },
    });
    click("恢复默认");
    expectDirty(true);
    click(plus);
    expectDirty(false);
    expect(writes).toHaveLength(0);
  });

  it("retains an original mono font when reverting that part of an explicit reset", async () => {
    const { writes } = await open({
      ...record,
      preferences: { ...preferences, font: "mono", paper: "custom" },
    });
    click("恢复默认");
    click("黑体");
    expectDirty(true);
    click("保存排版");
    await screen.findByText(/排版已保存/);
    expect(writes[0].preferences).toEqual({ ...preferences, font: "mono" });
  });

  it("allows a deliberate no-op save after undo and reloads a conflict without a discard prompt", async () => {
    const { writes, requests } = await open(record, () =>
      Response.json({ error: { code: "stale" } }, { status: 409 }),
    );
    click(plus);
    click(minus);
    expectDirty(false);
    click("保存排版");
    await screen.findByRole("alert");
    expect(writes).toEqual([{ version: 4, confirm: true, preferences }]);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    click("重新载入");
    await screen.findByText("19 px · 素白");
    expect(confirm).not.toHaveBeenCalled();
    expect(requests).toHaveBeenCalledTimes(3);
    expectDirty(false);
    expect(localStorage.length).toBe(0);
  });

  it("uses the accepted service value as the new baseline when the browser cannot persist it", async () => {
    const { writes } = await open();
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw Error("quota");
    });
    click(plus);
    click("保存排版");
    await screen.findByText(/浏览器未能保存/);
    expectDirty(false);
    click(minus);
    expectDirty(true);
    click(plus);
    expectDirty(false);
    expect(writes).toHaveLength(1);
    expect(loadAppearance()).toEqual(defaults);
  });

  it.each([409, 503])(
    "keeps the draft and guards after a failed %s save without repeating the write",
    async (status) => {
      const pending = Promise.withResolvers<Response>();
      const { writes, requests } = await open(record, () => pending.promise);
      click(plus);
      click("保存排版");
      expect(button("正在保存…")).toBeDisabled();
      expect(button("恢复默认")).toBeDisabled();
      expect(button(minus)).toBeDisabled();
      expectDirty(true);
      pending.resolve(
        Response.json(
          { error: { code: status === 409 ? "stale" : "offline" } },
          { status },
        ),
      );
      await screen.findByRole("alert");
      expect(button("保存排版")).toBeDisabled();
      const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
      click("重新载入");
      expect(confirm).toHaveBeenCalledOnce();
      expect(screen.getByText("20 px · 素白")).toBeVisible();
      expectDirty(true);
      expect(requests).toHaveBeenCalledTimes(2);
      expect(writes).toHaveLength(1);
      expect(localStorage.length).toBe(0);
    },
  );
});
