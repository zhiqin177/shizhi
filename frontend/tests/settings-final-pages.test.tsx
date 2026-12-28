import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { Settings, route } from "@/components/daily-reading/settings";
import {
  loadAppearance,
  defaults,
} from "@/components/desktop-reader/appearance";
import { WorkspaceContext } from "@/components/use-work";
import { allowed } from "@/lib/gateway";
import {
  historyEnabled,
  setReadingOption,
  useHistoryEnabled,
} from "@/lib/history-visibility";
import { plan } from "./ops-samples";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(location.search),
}));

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
  history.replaceState({}, "", "/");
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

type RequestBody = Record<string, unknown>;
function view(
  page: Parameters<typeof route>[0],
  respond: (path: string, body: RequestBody) => unknown,
  workspace: { demo: boolean; discovery?: boolean } = { demo: true },
) {
  const traffic: { path: string; body: RequestBody }[] = [];
  const requests = vi.fn(async (raw: string, init: RequestInit) => {
    const url = new URL(raw, location.origin);
    const path = init.method + " " + raw.slice("/api/v1/".length);
    const body: RequestBody = init.body ? JSON.parse(String(init.body)) : {};
    traffic.push({ path, body });
    if (!allowed(url.pathname, init.method || "GET", url.searchParams))
      throw Error("not in desk gateway");
    const data = await respond(path, body);
    if (data instanceof Response) return data;
    if (data === undefined)
      return Response.json({ error: { code: "not_found" } }, { status: 404 });
    return Response.json(data);
  });
  vi.stubGlobal("fetch", requests);
  history.replaceState({}, "", route(page));
  const root = render(
    <WorkspaceContext.Provider value={{ ...workspace, deny: vi.fn() }}>
      <Settings />
    </WorkspaceContext.Provider>,
  );
  return { traffic, ...root };
}
const key = "b".repeat(32);
const second = "d".repeat(32);
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));
const settingPath = "desk/reading/space/settings";
const pref = {
  font: "serif",
  font_size: 20,
  line_height: 1.7,
  paper: "ivory",
  custom_color: "#FCF3EB",
  theme: "light",
};
const saved = {
  schema_version: "reading.space.v1",
  version: 5,
  preferences: pref,
  defaults: pref,
  preview: { text: "虚构", background: "#FCF3EB", foreground: "#103322" },
};
const feed = {
  schema_version: "reading.feed.v1",
  today: "2026-12-27",
  snapshot: "sample-1",
  next_cursor: null,
};
const story = {
  key: "entry:" + key,
  title: "虚构报道",
  version: 2,
  id: key,
  section: "news",
  summary: "虚构摘要",
  summary_kind: "excerpt",
  time_info: {
    basis: "original",
    precision: "minute",
    datetime: "2026-12-27T16:58",
    label: "12 月 27 日 16:58",
  },
  day: feed.today,
  day_end: true,
  today_end: true,
  source: "虚构编辑部",
  risk: "",
  missing: "",
  topic: "",
  tags: [],
  favorite: false,
  corrected: false,
};
const detail = {
  ...feed,
  item: story,
  original_title: story.title,
  body: "虚构正文第一行。",
  body_kind: "original",
  url: "",
  previous: null,
  next: null,
  return_key: story.key,
  entry_evidence: null,
};

describe("最终设置页 · 阅读排版", () => {
  it("previews the unsaved controls on real feed/detail contracts, returns and persists only after confirmation", async () => {
    const { traffic } = view("appearance", (path, body) => {
      if (path === "GET " + settingPath) return saved;
      if (path === "POST desk/reading/feed") return { ...feed, items: [story] };
      if (path === "POST desk/reading/feed/detail") return detail;
      if (path === "PUT " + settingPath)
        return { ...saved, version: 6, preferences: body.preferences };
    });
    expect(await screen.findByText("20 px · 暖纸")).toBeVisible();
    expect(
      within(screen.getByRole("navigation", { name: "设置导航" })).getAllByRole(
        "link",
      ),
    ).toHaveLength(9);
    click("A ＋ 放大字号");
    click("深色");
    click("试读一篇文章");
    const text = await screen.findByText(detail.body);
    expect(text.closest("article")).toHaveAttribute("data-paper", "dark");
    expect(text.closest("article")).toHaveAttribute("data-size", "21");
    expect(screen.getByText(story.source)).toBeVisible();
    expect(screen.getByText(story.time_info.label)).toBeVisible();
    expect(traffic[2].body).toMatchObject({
      key: story.key,
      version: 2,
      snapshot: feed.snapshot,
      anchor: story.key,
    });
    click("返回阅读排版");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("21 px · 深色")).toBeVisible();
    expect(loadAppearance()).toEqual(defaults);
    click("保存排版");
    expect(await screen.findByText(/排版已保存/)).toBeVisible();
    expect(traffic.map((r) => r.path)).toEqual([
      "GET " + settingPath,
      "POST desk/reading/feed",
      "POST desk/reading/feed/detail",
      "PUT " + settingPath,
    ]);
    expect(traffic[3].body).toEqual({
      version: 5,
      confirm: true,
      preferences: {
        ...pref,
        paper: "white",
        font_size: 21,
        line_height: 1.62,
        theme: "dark",
      },
    });
    expect(loadAppearance()).toEqual({
      size: 21,
      line: 34,
      font: "serif",
      paper: "dark",
    });
  });

  it("keeps a missing answer and its origin, never substitutes an excerpt for the missing body", async () => {
    const row = {
      ...story,
      title: "虚构问题",
      missing: "no_answer",
      summary_kind: "missing",
    };
    const { traffic } = view("appearance", (path) => {
      if (path === "GET " + settingPath) return saved;
      if (path === "POST desk/reading/feed") return { ...feed, items: [row] };
      if (path === "POST desk/reading/feed/detail")
        return { ...detail, item: row, body_kind: "missing", body: "" };
    });
    await screen.findByText("阅读排版", { selector: "h1" });
    click("试读一篇文章");
    expect(await screen.findByText("原回答待补充")).toBeVisible();
    expect(screen.getByText("虚构问题")).toBeVisible();
    expect(screen.getByText("虚构编辑部")).toBeVisible();
    expect(screen.queryByText(row.summary)).toBeNull();
    click("返回阅读排版");
    expect(traffic).toHaveLength(3);
  });
  it("uses an honest empty state and does not request an unrelated detail", async () => {
    const { traffic } = view("appearance", (path) =>
      path === "GET " + settingPath ? saved : { ...feed, items: [] },
    );
    await screen.findByText("试读一篇文章");
    click("试读一篇文章");
    expect(await screen.findByText(/当前列表没有可试读/)).toBeVisible();
    click("返回阅读排版");
    expect(traffic).toHaveLength(2);
  });
  it("preserves unedited legacy typography, and rejects stale settings before saving local state", async () => {
    const legacy = {
      ...pref,
      font: "mono",
      paper: "custom",
      line_height: 1.92,
    };
    const { traffic } = view("appearance", (path) =>
      path === "GET " + settingPath ? { ...saved, preferences: legacy } : saved,
    );
    await screen.findByText(/部分选项/);
    click("A ＋ 放大字号");
    click("保存排版");
    expect(await screen.findByRole("alert")).toHaveTextContent("重新载入");
    expect(traffic[1].body.preferences).toMatchObject({
      font: "mono",
      paper: "custom",
      custom_color: pref.custom_color,
      font_size: 21,
    });
    expect(loadAppearance()).toEqual(defaults);
    expect(button("保存排版")).toBeDisabled();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    click("重新载入");
    expect(await screen.findByText("20 px · 素白")).toBeVisible();
    expect(confirm).toHaveBeenCalledOnce();
    expect(button("保存排版")).toBeEnabled();
  });
});

const local = {
  key: "local",
  label: "本机摘录",
  model: "本机摘录",
  reason: "只显示摘录和出处",
  selectable: true,
};
const off = {
  key: "off",
  label: "无模型偏好",
  model: "",
  reason: "保留任务设置",
  selectable: true,
};
const api = {
  key: "api",
  label: "自填兼容接口",
  model: "未启用",
  reason: "接口未启用",
  selectable: false,
};
const text = {
  task: "text",
  title: "文本整理",
  version: 1,
  selected: "off",
  recommended: "local",
  needs_confirmation: false,
  options: [local, api, off],
};
const vision = {
  ...text,
  task: "vision",
  title: "图像阅读",
  options: [local, off],
  needs_confirmation: true,
};
const modelList = {
  schema_version: "model.choices.v1",
  advisory_only: true,
  items: [text, vision],
};
describe("最终设置页 · 模型偏好", () => {
  it("updates a single task, lists disabled reasons, never launches a provider", async () => {
    const { traffic } = view("models", (path) =>
      path === "GET desk/settings/models"
        ? modelList
        : { ...text, version: 2, selected: "local" },
    );
    await screen.findByText("按任务选择");
    expect(screen.getByText("需重新确认")).toBeVisible();
    click("文本整理偏好");
    expect(screen.getByRole("radio", { name: /自填兼容接口/ })).toBeDisabled();
    expect(button("保存偏好")).toBeDisabled();
    fireEvent.click(screen.getByRole("radio", { name: /本机摘录/ }));
    click("保存偏好");
    await screen.findByText(/文本整理偏好已保存/);
    expect(button("文本整理偏好")).toHaveTextContent("本机摘录");
    expect(button("图像阅读偏好")).toHaveTextContent("需重新确认");
    expect(traffic).toEqual([
      { path: "GET desk/settings/models", body: {} },
      {
        path: "PUT desk/settings/models/text",
        body: { choice: "local", version: 1, confirm: true },
      },
    ]);
  });
  it("preserves unsaved choices if discard is rejected and rejects a wrong-task response", async () => {
    const { traffic } = view("models", (path) =>
      path === "GET desk/settings/models" ? modelList : vision,
    );
    await screen.findByText("按任务选择");
    click("文本整理偏好");
    fireEvent.click(screen.getByRole("radio", { name: /本机摘录/ }));
    vi.spyOn(window, "confirm").mockReturnValue(false);
    click("取消");
    expect(screen.getByRole("radio", { name: /本机摘录/ })).toBeChecked();
    click("保存偏好");
    expect(await screen.findByRole("alert")).toHaveTextContent("重新载入");
    expect(button("保存偏好")).toBeDisabled();
    expect(traffic).toHaveLength(2);
  });
});

const policy = {
  scope: "仅虚构项目",
  limits: "不外发。",
  recipient: "本机核对",
};
const skill = {
  ...policy,
  skill: "project-progress",
  title: "虚构进度",
  enabled: true,
  version: 3,
  uses: 2,
  description: "检查进度",
};
const draft = {
  skill: skill.skill,
  name: "虚构节点",
  description: "检查虚构节点",
  question: "何时完成？",
  constraints: "保留依据",
  report_format: "时间、原文",
};
const item = {
  ...draft,
  ...policy,
  id: key,
  version: 7,
  enabled: true,
  skill_enabled: true,
  skill_version: 3,
};
const library = {
  schema_version: "skill.library.v1",
  builtin: [skill],
  total: 0,
  items: [],
  offset: 0,
  assistant_available: false,
};
const catalog = "GET desk/settings/skills?offset=0&limit=12";
const projectList = {
  projects: [
    { ...plan, name: "虚构正常项目" },
    { ...plan, id: second, name: "虚构暂停项目", state: "paused" },
  ],
  today: feed.today,
  horizon_days: 3,
};

describe("最终设置页 · Skill 库", () => {
  it("reviews an editable local template before saving an inactive skill and makes no dispatch", async () => {
    let created = false;
    const { traffic } = view("skills", (path) => {
      if (path === catalog)
        return created
          ? { ...library, total: 1, items: [{ ...item, enabled: false }] }
          : library;
      if (path === "POST desk/settings/skills/assist")
        return {
          source: "template",
          draft,
          notice: "本地",
          saved: false,
          sent: false,
        };
      if (path === "POST desk/settings/skills") {
        created = true;
        return { ...item, enabled: false };
      }
    });
    await screen.findByText("虚构进度");
    click("查看虚构进度");
    expect(screen.getByText(skill.limits)).toBeVisible();
    click(/添加 Skill/);
    click(/辅助编写/);
    const brief = screen.getByLabelText("想让拾知做什么？");
    fireEvent.change(brief, { target: { value: "https://example.test/" } });
    expect(button("生成本机草稿")).toBeDisabled();
    fireEvent.change(brief, { target: { value: draft.description } });
    click("生成本机草稿");
    const name = await screen.findByLabelText("名称");
    expect(name).toHaveValue(draft.name);
    fireEvent.change(name, { target: { value: skill.title } });
    expect(button("检查内容")).toBeDisabled();
    fireEvent.change(name, { target: { value: draft.name } });
    click("检查内容");
    click("继续修改");
    expect(screen.getByLabelText("任务问题")).toHaveValue(draft.question);
    click("检查内容");
    expect(traffic).toHaveLength(2);
    click("保存到 Skill 库");
    await screen.findByText(/已保存，默认关闭/);
    expect(button("预览内容")).toBeDisabled();
    expect(traffic).toEqual([
      { path: catalog, body: {} },
      {
        path: "POST desk/settings/skills/assist",
        body: {
          skill: skill.skill,
          mode: "template",
          brief: draft.description,
          confirm: true,
        },
      },
      { path: "POST desk/settings/skills", body: { ...draft, confirm: true } },
      { path: catalog, body: {} },
    ]);
  });
  it("never requests a template for a paused category and permits manual drafting", async () => {
    const { traffic } = view("skills", () => ({
      ...library,
      builtin: [{ ...skill, enabled: false }],
    }));
    await screen.findByText(skill.title);
    click(/添加 Skill/);
    click(/辅助编写/);
    fireEvent.change(screen.getByLabelText("想让拾知做什么？"), {
      target: { value: "虚构摘要" },
    });
    expect(button("生成本机草稿")).toBeDisabled();
    click("换成手写");
    expect(screen.getByLabelText("说明")).toHaveValue("虚构摘要");
    expect(traffic).toEqual([{ path: catalog, body: {} }]);
  });
  it("requires an explicit active project and its matching revision, clears the old preview on change", async () => {
    const preview = "POST desk/settings/skills/" + key + "/preview";
    const { traffic } = view("skills", (path) => {
      if (path === catalog) return { ...library, total: 1, items: [item] };
      if (path === "GET desk/projects") return projectList;
      if (path === preview)
        return {
          ...policy,
          id: key,
          version: item.version,
          instruction: "虚构指令",
          sent: false,
        };
    });
    await screen.findByText(item.name);
    click("编辑");
    expect(screen.getByRole("combobox")).toBeDisabled();
    click("取消");
    click("预览内容");
    const picker = await screen.findByRole("combobox", {
      name: "指定在研项目",
    });
    expect(screen.queryByText("虚构暂停项目")).toBeNull();
    expect(button("预览指令")).toBeDisabled();
    fireEvent.change(picker, { target: { value: plan.id } });
    click("预览指令");
    expect(await screen.findByText("虚构指令")).toBeVisible();
    fireEvent.change(picker, { target: { value: "" } });
    expect(screen.queryByText("虚构指令")).toBeNull();
    expect(traffic).toEqual([
      { path: catalog, body: {} },
      { path: "GET desk/projects", body: {} },
      {
        path: preview,
        body: {
          confirm: true,
          version: item.version,
          project_id: plan.id,
          project_version: plan.version,
        },
      },
    ]);
  });
});

const phonesPath = "GET journal/phones";
const scopePath = phonesPath + "/" + key + "/scope";
const phone = {
  id: key,
  label: "虚构设备",
  state: "active",
  created_at: 1798400000000,
  expires_at: 1930400000000,
  revoked_at: null,
};
const phones = { mode: "disabled", url: null, grant: null, devices: [phone] };
const scope = {
  schema_version: "phone.scope.v1",
  version: 2,
  legacy: false,
  public_news: false,
  research: false,
  projects: true,
  summaries: [],
};
const card = {
  alias: "虚构观察",
  stage: "试用",
  latest: "已完成虚构测试",
  next: "",
  due: "2027-01-01",
  updated: "2026-12-31T23:59",
  history: [["2026-12-31", "虚构核对完成"]],
};
const progress = {
  schema_version: "phone.progress.v1",
  version: 2,
  items: [
    {
      id: second,
      source_id: plan.id,
      source_version: 2,
      intro_version: 0,
      progress: card,
    },
  ],
};

describe("最终设置页 · 设备范围只读", () => {
  it("distinguishes paired devices with a closed entrance from legacy access; never fetches project cards for legacy scopes", async () => {
    const { traffic } = view("devices", (path) =>
      path === phonesPath ? phones : { ...scope, legacy: true },
    );
    expect(
      await screen.findByText(/旧版设备仅保留原简报阅读范围/),
    ).toBeVisible();
    expect(screen.getByText(/原简报可能含资讯摘录和项目行动项/)).toBeVisible();
    expect(screen.getByText("已配对 · 入口未开启")).toBeVisible();
    expect(traffic.map((r) => r.path)).toEqual([phonesPath, scopePath]);
  });
  it("describes public access as authorized excerpts, never automatic full text", async () => {
    const { traffic } = view("devices", (path) =>
      path === phonesPath
        ? phones
        : { ...scope, public_news: true, projects: false },
    );
    expect(
      await screen.findByText(/授权后显示标题、摘录和可用出处/),
    ).toBeVisible();
    click("核对手机可见内容");
    expect(
      await screen.findByText(/仅显示已授权的公开资讯标题、摘录和可用出处/),
    ).toHaveTextContent("不会自动获取全文");
    expect(traffic.map((r) => r.path)).toEqual([
      phonesPath,
      scopePath,
      scopePath,
    ]);
  });
  it.each(["2027-01-01", ""])(
    "presents approved deadline %s independently, never invents a next step, then hides a revoked device",
    async (due) => {
      let revoked = false;
      const { traffic } = view("devices", (path) => {
        if (path === phonesPath)
          return revoked
            ? {
                ...phones,
                devices: [
                  { ...phone, state: "revoked", revoked_at: 1800000000000 },
                ],
              }
            : phones;
        if (path === scopePath) return scope;
        if (path === scopePath + "/progress")
          return {
            ...progress,
            items: [{ ...progress.items[0], progress: { ...card, due } }],
          };
      });
      await screen.findByText("核对手机可见内容");
      click("核对手机可见内容");
      expect(
        await screen.findByText("截止日 · " + (due || "未提供")),
      ).toBeVisible();
      expect(screen.getByText("更新时间 · 2026-12-31 23:59")).toBeVisible();
      expect(screen.queryByText(/下一步/)).toBeNull();
      fireEvent.click(screen.getByText("项目历程 · 1"));
      expect(screen.getByText(/虚构核对完成/)).toBeVisible();
      revoked = true;
      act(() => {
        window.dispatchEvent(new Event("offline"));
      });
      expect(screen.queryByText(card.alias)).toBeNull();
      expect(screen.queryByText("核对手机可见内容")).toBeNull();
      act(() => {
        window.dispatchEvent(new Event("online"));
      });
      expect(await screen.findByText("已撤销")).toBeVisible();
      expect(screen.queryByText("核对手机可见内容")).toBeNull();
      expect(
        traffic.every((q) => q.path.startsWith("GET journal/phones")),
      ).toBe(true);
      expect(traffic.at(-1)?.path).toBe(phonesPath);
    },
  );
  it("does not show progress from conflicting scope and card versions", async () => {
    view("devices", (path) =>
      path === phonesPath
        ? phones
        : path === scopePath
          ? scope
          : { ...progress, version: 4 },
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("旧内容已隐藏");
    expect(screen.queryByText("核对手机可见内容")).toBeNull();
  });
  it("ignores late scope replies after selecting a different revoked device", async () => {
    const gate = Promise.withResolvers<unknown>();
    const { traffic } = view("devices", (path) =>
      path === phonesPath
        ? {
            ...phones,
            devices: [
              phone,
              {
                ...phone,
                id: second,
                state: "revoked",
                revoked_at: 1800000000000,
                label: "虚构旧设备",
              },
            ],
          }
        : gate.promise,
    );
    await waitFor(() => expect(traffic).toHaveLength(2));
    click(/虚构旧设备/);
    await act(async () => {
      gate.resolve(scope);
      await gate.promise;
    });
    expect(screen.queryByText("核对手机可见内容")).toBeNull();
    expect(traffic.map((r) => r.path)).toEqual([phonesPath, scopePath]);
  });
});
const preferences = {
  prefer: ["本机检索"],
  reduce: [],
  days: 3,
  version: 5,
  state: "active",
  confirmed_at: 1798400000000,
  basis: "本人确认",
  default_days: 1,
};
const prefPath = "GET journal/preferences";
const toggle = (name: string) => screen.getByRole("switch", { name });

function HistoryConsumer() {
  return <span>{useHistoryEnabled() ? "记录足迹" : "停止记录"}</span>;
}

describe("最终设置页 · 个人偏好", () => {
  it("keeps current and future consumers in sync with an opt-out, including other tabs, without leaking content", async () => {
    const { traffic } = view("preferences", () => preferences);
    await screen.findByRole("heading", { name: "个人偏好" });
    render(<HistoryConsumer />);
    expect(historyEnabled()).toBe(true);
    fireEvent.click(toggle("显示阅读历史"));
    expect(screen.getByText("停止记录")).toBeVisible();
    expect(historyEnabled()).toBe(false);
    expect(toggle("显示阅读历史")).not.toBeChecked();
    expect(toggle("资料缺失提醒")).toBeChecked();
    const key = localStorage.key(0)!;
    expect(localStorage.length).toBe(1);
    expect(localStorage.getItem(key)).toBe("0");
    act(() => {
      localStorage.setItem(key, "1");
      window.dispatchEvent(new StorageEvent("storage", { key }));
    });
    expect(screen.getByText("记录足迹")).toBeVisible();
    expect(historyEnabled()).toBe(true);
    act(() => {
      localStorage.setItem(key, "damaged");
      window.dispatchEvent(new StorageEvent("storage", { key }));
    });
    expect(screen.getByText("停止记录")).toBeVisible();
    expect(historyEnabled()).toBe(false);
    expect(screen.getByRole("alert")).toHaveTextContent("已暂停此项");
    fireEvent.click(toggle("显示阅读历史"));
    expect(historyEnabled()).toBe(true);
    expect(traffic).toEqual([{ path: prefPath, body: {} }]);
  });
  it("stops history writes in this page when quota prevents persisting an opt-out", async () => {
    setReadingOption("history", true);
    const { traffic } = view("preferences", () => preferences);
    await screen.findByRole("heading", { name: "个人偏好" });
    render(<HistoryConsumer />);
    const blocked = vi
      .spyOn(Storage.prototype, "setItem")
      .mockImplementation(() => {
        throw new DOMException("full", "QuotaExceededError");
      });
    try {
      fireEvent.click(toggle("显示阅读历史"));
      expect(historyEnabled()).toBe(false);
      expect(screen.getByText("停止记录")).toBeVisible();
      expect(toggle("显示阅读历史")).not.toBeChecked();
      expect(screen.getByRole("alert")).toHaveTextContent("刷新后请重新核对");
      expect(traffic).toEqual([{ path: prefPath, body: {} }]);
    } finally {
      blocked.mockRestore();
      act(() => {
        setReadingOption("history", true);
      });
    }
  });
  it("checks duplicates and reviews the full set before enabling a new topic", async () => {
    const next = { ...preferences, version: 6, reduce: ["虚构访谈"] };
    const { traffic } = view("preferences", (path) =>
      path === prefPath ? preferences : next,
    );
    await screen.findByRole("heading", { name: "个人偏好" });
    click(/添加偏好/);
    fireEvent.change(screen.getByRole("combobox"), {
      target: { value: "reduce" },
    });
    const input = screen.getByLabelText("添加一个主题");
    fireEvent.change(input, { target: { value: "本机检索" } });
    expect(button("核对偏好")).toBeDisabled();
    fireEvent.change(input, { target: { value: "虚构访谈" } });
    click("核对偏好");
    const confirm = within(screen.getByRole("dialog"));
    expect(confirm.getByText("本机检索")).toBeVisible();
    expect(confirm.getByText("虚构访谈")).toBeVisible();
    expect(confirm.getByText("提前 3 天")).toBeVisible();
    expect(traffic).toHaveLength(1);
    click("确认保存");
    expect(await screen.findByText(/已保存并启用阅读偏好/)).toBeVisible();
    expect(traffic).toEqual([
      { path: prefPath, body: {} },
      {
        path: "PUT journal/preferences",
        body: {
          prefer: next.prefer,
          reduce: next.reduce,
          days: next.days,
          version: 5,
          confirm: true,
        },
      },
    ]);
  });
});

const sourceRow = (id: string, kind: string, missing: number) => ({
  id,
  kind,
  label: kind === "orca" ? "虚构问答" : "虚构日报",
  location: "",
  project_id: null,
  enabled: true,
  automatic: false,
  version: 4,
  last_attempt: 1798400000000,
  last_success: null,
  recent: {
    id: "a".repeat(32),
    source_id: id,
    state: "partial",
    created_at: 1798400000000,
    started_at: 1798400000000,
    finished_at: 1798400000000,
    stats: {
      checked: 10,
      added: 4,
      updated: 2,
      duplicates: 1,
      filtered: 0,
      missing,
      removed: 0,
      ignored: 0,
      failed: 0,
      issues: [kind === "orca" ? "unknown_pair" : "incomplete"],
    },
    reason: "",
    message: "",
  },
});
const sourcesPath = "GET desk/sources";
const origins = [sourceRow(key, "orca", 1), sourceRow(second, "grok_file", 3)];

describe("最终设置页 · 资料来源和权限核对", () => {
  it("counts each source once, keeps daily gaps separate and hides optional notices without muting statistics", async () => {
    const { traffic } = view("sources", (path) =>
      path === sourcesPath ? origins : projectList,
    );
    const summary = await screen.findByRole("region", {
      name: "各来源最近一次收件合计",
    });
    expect(summary).toHaveTextContent("8已入库");
    expect(summary).toHaveTextContent("2重复已跳过");
    expect(summary).toHaveTextContent("1待补回答");
    expect(summary).toHaveTextContent("日报另缺 3 个分段");
    expect(summary).toHaveTextContent("缺少回答时保留原问题和出处");
    act(() => {
      setReadingOption("reminders", false);
    });
    expect(summary).not.toHaveTextContent("缺少回答时保留原问题和出处");
    expect(summary).not.toHaveTextContent("请展开日报来源");
    expect(summary).toHaveTextContent("1待补回答");
    expect(summary).toHaveTextContent("日报另缺 3 个分段");
    expect(historyEnabled()).toBe(true);
    expect(traffic.map((t) => t.path)).toEqual([
      sourcesPath,
      "GET desk/projects",
    ]);
  });

  it("reads saved locations and individual grants, without starting a scan or permission change", async () => {
    const permissionPath = "GET desk/reading/space/permissions";
    const profilesPath = "GET desk/discovery/profiles";
    const { traffic } = view(
      "permissions",
      (path) => {
        if (path === permissionPath)
          return {
            schema_version: "reading.space.v1",
            allowed: [
              { key: "source." + key, label: "虚构问答", scope: "仅虚构会话" },
              { key: "discovery", label: "应用发现", scope: "仅读名称" },
            ],
            blocked: [{ key: "recording", label: "麦克风", scope: "未开启" }],
          };
        if (path === profilesPath) return [];
        if (path === sourcesPath) return [origins[0]];
        if (path === "GET desk/discovery")
          return {
            version: 2,
            scanned_at: 1798400000000,
            scan_enabled: true,
            scan_locations: ["personal"],
            partial: false,
            dismissed: false,
            apps: [],
          };
      },
      { demo: false, discovery: true },
    );
    await screen.findByText("本机访问");
    click("查看读取对话记录范围");
    expect(screen.getByText("仅虚构会话")).toBeVisible();
    click("知道了");
    click("查看位置");
    expect(await screen.findByText("我的应用程序")).toBeVisible();
    expect(screen.getAllByText("已选择")).toHaveLength(1);
    expect(screen.getAllByText("未选择")).toHaveLength(2);
    expect(screen.queryAllByRole("switch")).toHaveLength(0);
    expect(traffic.map((t) => t.path)).toEqual([
      permissionPath,
      profilesPath,
      sourcesPath,
      "GET desk/discovery",
    ]);
  });
});

describe("日报试读与时间来源", () => {
  const paragraphs = Array.from(
    { length: 6 },
    (_, i) => "虚构长文第" + (i + 1) + "段。",
  );
  const sample = (state: "available" | "missing" | "ambiguous") => {
    const item = {
      ...story,
      key: "article:" + key,
      summary: "条目短摘录",
      time_info: { ...story.time_info, label: "原文 · 12 月 27 日 16:58" },
      daily_original: {
        state,
        url: "",
        text: state === "available" ? paragraphs.join("\n") : "",
        report: { id: second, version: 1, title: "虚构简讯", position: 3 },
      },
    };
    return view("appearance", (path) => {
      if (path === "GET " + settingPath) return saved;
      if (path === "POST desk/reading/feed") return { ...feed, items: [item] };
      if (path === "POST desk/reading/feed/detail")
        return {
          ...detail,
          item,
          return_key: item.key,
          body_kind: "excerpt",
          body: "条目短摘录",
          article_evidence: {
            id: key,
            version: 2,
            saved_version: 0,
            project_id: null,
            archived: false,
            origin_ids: [second],
            source: "虚构",
            kind: "lead",
          },
        };
    });
  };
  it("shows every verified paragraph without the clipped item excerpt", async () => {
    const { traffic } = sample("available");
    await screen.findByText("试读一篇文章");
    click("试读一篇文章");
    const last = await screen.findByText(/虚构长文第6段/);
    expect(last.textContent).toBe(paragraphs.join("\n"));
    expect(screen.queryByText(/仅有摘录|条目短摘录/)).toBeNull();
    expect(screen.getByText(/虚构简讯 · 第 3 条/)).toBeVisible();
    expect(traffic).toHaveLength(3);
  });
  it.each(["missing", "ambiguous"] as const)(
    "distinguishes %s text from a known publication time",
    async (state) => {
      sample(state);
      await screen.findByText("试读一篇文章");
      click("试读一篇文章");
      await screen.findByText(
        state === "missing" ? /未提供该条原文/ : /无法唯一对应原文/,
      );
      expect(screen.getByText(/发布时间 · 12 月 27 日 16:58/)).toBeVisible();
      expect(screen.queryByText(/^原文 ·/)).toBeNull();
      expect(screen.getByText(/条目短摘录/)).toBeVisible();
      expect(screen.getByText(/已有摘录/)).toBeVisible();
    },
  );
});
