import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { ArticleReader } from "@/components/desktop-reader/article";
import {
  defaults,
  loadAppearance,
  saveAppearance,
} from "@/components/desktop-reader/appearance";
import { FormatPanel } from "@/components/reading-settings-format";
import { allowed } from "@/lib/gateway";

const path = "/api/v1/desk/reading/space/settings";
const pref = {
  font: "serif",
  font_size: 21,
  line_height: 1.62,
  paper: "ivory",
  custom_color: "#D0DCDE",
  theme: "light",
};
const record = {
  schema_version: "reading.space.v1",
  version: 4,
  preferences: pref,
  defaults: { ...pref, font: "system", font_size: 18, line_height: 1.8 },
  preview: { text: "虚构预览", background: "#D0DCDE", foreground: "#001122" },
};
const body = "虚构正文，不得写到设置中。";
type Data = { preferences: typeof pref; version: number; confirm: boolean };
function replay(read: () => unknown, write?: (data: Data) => unknown) {
  const requests: { method: string; body?: Data }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init.method || "GET";
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    requests.push({ method, body });
    if (url !== path || !allowed(url, method, new URLSearchParams()))
      throw Error("unexpected request");
    const response = await (method === "GET" ? read() : write?.(body));
    if (response instanceof Response) return response;
    return Response.json(response);
  });
  return requests;
}
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));
function open() {
  fireEvent.click(screen.getAllByRole("button", { name: "阅读设置" })[0]);
}
function view(full = true, night = false) {
  const root = render(
    <ArticleReader full={full} night={night}>
      {body}
    </ArticleReader>,
  );
  return { ...root, paper: root.container.querySelector("[data-paper]")! };
}
beforeAll(() => {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
  }
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("正文与阅读排版共用本机服务", () => {
  it("restores an explicit settings-page save after losing browser storage", async () => {
    let data = record;
    const requests = replay(
      () => data,
      ({ preferences }) =>
        (data = { ...data, version: data.version + 1, preferences }),
    );
    const settings = render(<FormatPanel />);
    await screen.findByText("21 px · 暖纸");
    click("A ＋ 放大字号");
    click("深色");
    click("保存排版");
    await screen.findByText(/排版已保存/);
    settings.unmount();
    localStorage.clear();
    const { paper } = view();
    await waitFor(() => expect(paper).toHaveAttribute("data-size", "22"));
    expect(paper).toHaveAttribute("data-paper", "dark");
    expect(paper).toHaveAttribute("data-line", "34");
    expect(requests.map((r) => r.method)).toEqual(["GET", "PUT", "GET"]);
    expect(localStorage.length).toBe(0);
  });

  it("keeps local changes immediate and explicit saves versioned, retaining unsupported fields", async () => {
    const legacy = {
      ...record,
      preferences: {
        ...pref,
        font: "mono",
        paper: "custom",
        line_height: 1.95,
      },
    };
    const requests = replay(
      () => legacy,
      ({ preferences }) => ({ ...legacy, version: 5, preferences }),
    );
    const { paper } = view();
    open();
    await screen.findByText("21 px · 素白");
    click("A ＋ 放大字号");
    expect(paper).toHaveAttribute("data-size", "22");
    expect(loadAppearance().size).toBe(22);
    expect(screen.getByText(/尚未保存到本机服务/)).toBeVisible();
    click("完成");
    expect(requests).toHaveLength(1);
    open();
    click("保存排版");
    await screen.findByText(/排版已保存到本机服务/);
    expect(requests[1]).toEqual({
      method: "PUT",
      body: {
        version: 4,
        confirm: true,
        preferences: {
          ...legacy.preferences,
          font_size: 22,
          line_height: 1.82,
        },
      },
    });
    expect(button("保存排版")).toBeDisabled();
    expect(JSON.stringify(requests)).not.toContain(body);
  });

  it("does not read or write service data in shared previews", async () => {
    const requests = replay(() => record);
    const { paper } = view(false);
    open();
    click("暖纸");
    expect(paper).toHaveAttribute("data-paper", "warm");
    expect(screen.queryByRole("button", { name: "保存排版" })).toBeNull();
    click("完成");
    await act(async () => {});
    expect(requests).toEqual([]);
  });

  it("uses desktop defaults until someone explicitly saves for the first time", async () => {
    const empty = { ...record, version: 1, preferences: record.defaults };
    const requests = replay(
      () => empty,
      ({ preferences }) => ({ ...record, version: 2, preferences }),
    );
    const { paper } = view();
    open();
    await screen.findByText(/还没有保存过排版/);
    expect(paper).toHaveAttribute("data-size", String(defaults.size));
    expect(requests).toHaveLength(1);
    click("暖纸");
    click("保存排版");
    await screen.findByText(/排版已保存到本机服务/);
    expect(requests[1].body).toEqual({
      confirm: true,
      version: 1,
      preferences: {
        ...record.defaults,
        font: "serif",
        font_size: 19,
        line_height: 1.79,
      },
    });
  });

  it("does not replace an explicit browser choice, even if it matches the desktop defaults", async () => {
    saveAppearance(defaults);
    const requests = replay(() => record);
    const { paper } = view();
    open();
    await screen.findByText(/当前使用本地排版/);
    expect(paper).toHaveAttribute("data-size", "19");
    expect(button("保存排版")).toBeDisabled();
    click("采用服务排版");
    expect(loadAppearance()).toMatchObject({ size: 21, paper: "warm" });
    expect(requests).toHaveLength(1);
  });

  it("preserves edits during a slow read, then rechecks a conflict without retrying the PUT", async () => {
    const pending = Promise.withResolvers<typeof record>();
    const updated = {
      ...record,
      version: 5,
      preferences: { ...pref, font: "mono", font_size: 22 },
    };
    let reads = 0;
    const requests = replay(
      () => (reads++ ? updated : pending.promise),
      ({ version, preferences }) =>
        version === 4
          ? Response.json({ error: { code: "stale" } }, { status: 409 })
          : { ...updated, version: 6, preferences },
    );
    const { paper } = view();
    open();
    click("深色");
    expect(button("保存排版")).toBeDisabled();
    pending.resolve(record);
    await screen.findByText("21 px · 深色");
    expect(loadAppearance()).toMatchObject({ size: 21, paper: "dark" });
    click("保存排版");
    await screen.findByText(/版本已变化/);
    expect(paper).toHaveAttribute("data-paper", "dark");
    click("重新核对排版");
    await screen.findByText("22 px · 深色");
    expect(requests.map((r) => r.method)).toEqual(["GET", "PUT", "GET"]);
    click("保存排版");
    await screen.findByText(/排版已保存到本机服务/);
    expect(requests[3].body).toEqual({
      version: 5,
      confirm: true,
      preferences: { ...updated.preferences, paper: "white", theme: "dark" },
    });
  });

  it("does not acknowledge later edits when an earlier save returns", async () => {
    const pending = Promise.withResolvers<void>();
    const requests = replay(
      () => record,
      async ({ version, preferences }) => {
        await pending.promise;
        return { ...record, version: version + 1, preferences };
      },
    );
    view();
    open();
    await screen.findByText("21 px · 暖纸");
    click("黑体");
    click("保存排版");
    expect(button("正在保存…")).toBeDisabled();
    click("深色");
    pending.resolve();
    await screen.findByText(/尚未保存到本机服务/);
    expect(loadAppearance()).toMatchObject({ font: "sans", paper: "dark" });
    expect(requests[1].body?.preferences.theme).toBe("light");
    expect(requests).toHaveLength(2);
    click("保存排版");
    await screen.findByText(/排版已保存到本机服务/);
    expect(requests[2].body).toMatchObject({
      version: 5,
      preferences: { font: "sans", theme: "dark" },
    });
  });

  it.each([
    [401, /无权同步排版/],
    [404, /未提供阅读排版/],
    [503, /未能读取本机服务/],
  ] as const)(
    "keeps the article locally usable after HTTP %s",
    async (status, notice) => {
      const requests = replay(() => Response.json({ error: {} }, { status }));
      const { paper } = view();
      open();
      await screen.findByText(notice);
      click("舒展");
      expect(paper).toHaveAttribute("data-line", "40");
      expect(screen.queryByRole("button", { name: "保存排版" })).toBeNull();
      fireEvent(
        screen.getByRole("dialog"),
        new Event("cancel", { cancelable: true }),
      );
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(requests).toHaveLength(1);
    },
  );

  it("does not truncate unknown fields from a newer preference contract", async () => {
    const requests = replay(() => ({
      ...record,
      preferences: { ...pref, future: "another-value" },
    }));
    view();
    open();
    await screen.findByText(/未能读取本机服务/);
    expect(screen.queryByRole("button", { name: "保存排版" })).toBeNull();
    expect(requests).toHaveLength(1);
  });

  it("keeps temporary night mode separate from a font change and rejects stale acknowledgements", async () => {
    const requests = replay(
      () => record,
      ({ preferences }) => ({ ...record, preferences }),
    );
    view(true, true);
    open();
    await screen.findByText("21 px · 深色");
    click("黑体");
    click("保存排版");
    await screen.findByText(/版本已变化/);
    expect(requests[1].body?.preferences).toEqual({ ...pref, font: "sans" });
    expect(screen.queryByText(/排版已保存到本机服务/)).toBeNull();
  });

  it("reports a failed browser write separately from a successful service save", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw Error("quota");
    });
    replay(
      () => record,
      ({ preferences }) => ({ ...record, version: 5, preferences }),
    );
    view();
    open();
    await screen.findByText("21 px · 暖纸");
    click("黑体");
    expect(screen.getByText(/浏览器未能保存/)).toBeVisible();
    click("保存排版");
    await screen.findByText(/排版已保存到本机服务/);
    expect(screen.getByText(/浏览器未能保存/)).toBeVisible();
    expect(loadAppearance()).toEqual(defaults);
  });

  it("reads a body save back in Settings after clearing storage, including a no-op acknowledgement", async () => {
    let data = record;
    const requests = replay(
      () => data,
      ({ preferences, version }) => {
        if (preferences.font !== data.preferences.font)
          data = { ...data, preferences, version: version + 1 };
        return data;
      },
    );
    const article = view();
    open();
    await screen.findByText("21 px · 暖纸");
    click("黑体");
    click("保存排版");
    await screen.findByText(/排版已保存到本机服务/);
    article.unmount();
    localStorage.clear();
    render(<FormatPanel />);
    await screen.findByText("21 px · 暖纸");
    expect(button("黑体")).toHaveAttribute("aria-pressed", "true");
    click("保存排版");
    await screen.findByText(/排版已保存/);
    expect(requests.map((r) => r.method)).toEqual(["GET", "PUT", "GET", "PUT"]);
    expect(requests[3].body?.version).toBe(5);
    expect(loadAppearance().font).toBe("sans");
  });

  it("retains the browser draft after an uncertain write without a hidden retry", async () => {
    const requests = replay(
      () => record,
      () => Response.json({ error: { code: "offline" } }, { status: 503 }),
    );
    const { paper } = view();
    open();
    await screen.findByText("21 px · 暖纸");
    click("舒展");
    click("保存排版");
    await screen.findByText(/未能确认保存结果/);
    expect(loadAppearance().line).toBe(40);
    expect(paper).toHaveAttribute("data-line", "40");
    click("完成");
    open();
    expect(button("重新核对排版")).toBeEnabled();
    expect(requests.map((r) => r.method)).toEqual(["GET", "PUT"]);
  });
});

describe("阅读器返回与撤销排版", () => {
  const stored = {
    ...record,
    preferences: { ...pref, font_size: 19, line_height: 1.79, paper: "white" },
  };
  it("clears undo and identical selections, keeping independent changes across a return", async () => {
    const requests = replay(
      () => stored,
      ({ preferences }) => ({
        ...stored,
        version: 5,
        preferences,
      }),
    );
    const first = view();
    open();
    await screen.findByText(/当前排版与本机服务一致/);
    click("A ＋ 放大字号");
    click("A − 缩小字号");
    click("宋体");
    expect(screen.queryByText(/尚未保存到本机服务/)).toBeNull();
    expect(button("保存排版")).toBeDisabled();
    click("暖纸");
    click("A ＋ 放大字号");
    click("A − 缩小字号");
    click("完成");
    first.unmount();
    const second = view();
    open();
    await screen.findByText(/尚未保存到本机服务/);
    expect(screen.getByText("19 px · 暖纸")).toBeVisible();
    expect(screen.getByText(/排版草稿已保留在浏览器/)).toBeVisible();
    expect(requests.map((r) => r.method)).toEqual(["GET", "GET"]);
    expect(JSON.stringify(localStorage)).not.toContain(body);
    click("保存排版");
    await screen.findByText(/排版已保存到本机服务/);
    expect(requests[2].body?.preferences).toEqual({
      ...stored.preferences,
      paper: "ivory",
    });
    click("素白");
    click("暖纸");
    expect(button("保存排版")).toBeDisabled();
    second.unmount();
  });
  it("keeps a later undo pending if the in-flight save actually changed the baseline", async () => {
    const pending = Promise.withResolvers<void>();
    replay(
      () => stored,
      async ({ preferences }) => {
        await pending.promise;
        return { ...stored, version: 5, preferences };
      },
    );
    view();
    open();
    await screen.findByText(/当前排版与本机服务一致/);
    click("A ＋ 放大字号");
    click("保存排版");
    click("A − 缩小字号");
    pending.resolve();
    await screen.findByText(/尚未保存到本机服务/);
    expect(button("保存排版")).toBeEnabled();
  });
});

it("treats a draft matching a newer service read as clean without writing again", async () => {
  let data = record;
  const requests = replay(() => data);
  const first = view();
  open();
  await screen.findByText("21 px · 暖纸");
  click("A ＋ 放大字号");
  first.unmount();
  data = {
    ...record,
    version: 5,
    preferences: { ...pref, font_size: 22, line_height: 1.55 },
  };
  view();
  open();
  await screen.findByText(/当前排版与本机服务一致/);
  expect(button("保存排版")).toBeDisabled();
  expect(requests.map((r) => r.method)).toEqual(["GET", "GET"]);
});

it("does not include an undone legacy field in the browser draft or a later explicit save", async () => {
  const legacy = {
    ...record,
    preferences: { ...pref, font_size: 14, line_height: 2.2, paper: "custom" },
  };
  const requests = replay(
    () => legacy,
    ({ preferences }) => ({ ...legacy, version: 5, preferences }),
  );
  const first = view();
  open();
  await screen.findByText("16 px · 素白");
  click("A ＋ 放大字号");
  click("A − 缩小字号");
  click("暖纸");
  click("素白");
  click("黑体");
  first.unmount();
  view();
  open();
  await screen.findByText(/尚未保存到本机服务/);
  click("保存排版");
  await screen.findByText(/排版已保存到本机服务/);
  expect(requests[2].body?.preferences).toEqual({
    ...legacy.preferences,
    font: "sans",
  });
});

it("recognizes matching the service after starting from an explicit local style", async () => {
  saveAppearance({ ...defaults, size: 20, paper: "warm" });
  replay(() => record);
  view();
  open();
  await screen.findByText(/当前使用本地排版/);
  click("A ＋ 放大字号");
  expect(screen.getByText(/当前排版与本机服务一致/)).toBeVisible();
  expect(button("保存排版")).toBeDisabled();
});

it("does not turn undo during a slow service read into a persistent change", async () => {
  const pending = Promise.withResolvers<typeof record>();
  replay(() => pending.promise);
  view();
  open();
  click("A ＋ 放大字号");
  click("A − 缩小字号");
  pending.resolve(record);
  await screen.findByText("21 px · 暖纸");
  expect(screen.getByText(/当前排版与本机服务一致/)).toBeVisible();
  expect(loadAppearance().size).toBe(21);
});
