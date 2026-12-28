import "@testing-library/jest-dom/vitest";
import { readFileSync } from "node:fs";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import Projects from "@/app/projects/page";
import Details from "@/app/projects/[id]/page";
import { allowed } from "@/lib/gateway";
import { projectAllowed } from "@/lib/project-routes";
import {
  decideProject,
  getTimeline,
  portfolio,
  timeline,
  type Timeline,
} from "@/lib/project-reading";
import { plan } from "./ops-samples";
import { noon } from "./samples";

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
beforeEach(() => {
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(() => {
  cleanup();
  history.replaceState({}, "", "/");
});

const root = "/api/v1/desk/reading/projects";
const prefix = root + "/" + plan.id;
const route = "POST " + prefix;
const before = timeline.parse({
  schema_version: "reading.timeline.v1",
  project: {
    ...plan,
    following: true,
    recorded_status: null,
    intro: "复核录音的文字标记。",
    intro_version: 2,
  },
  changes: [
    {
      ...plan.changes[0],
      fields: { stage: "试读", next_step: "复盘", due: "2026-12-27" },
    },
  ],
  events: [],
  scope_versions: { progress: "a".repeat(64), due: "b".repeat(64) },
  next_before: null,
});
const card = before.project;
const mixed = before.changes[0];
const afterProgress: Timeline = {
  ...before,
  project: {
    ...card,
    version: card.version + 1,
    stage: "试读",
    next_step: "复盘",
  },
  changes: [{ ...mixed, fields: { due: mixed.fields.due } }],
  scope_versions: { progress: "c".repeat(64), due: "d".repeat(64) },
};
const list = {
  schema_version: "reading.projects.v1",
  today: "2026-12-23",
  projects: [card],
};
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));
const modal = () => within(screen.getByRole("dialog"));
const conflict = () =>
  Response.json(
    { error: { code: "stale_version", message: "不应回显" } },
    { status: 409 },
  );
function serve(routes: Record<string, unknown>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit) => {
    const method = init.method ?? "GET";
    const key = method + " " + path;
    calls.push({ key, body: init.body ? JSON.parse(String(init.body)) : null });
    const url = new URL(path, location.origin);
    if (!allowed(url.pathname, method, url.searchParams))
      throw new Error("Blocked by desktop gateway");
    if (
      method !== "GET" &&
      new Headers(init.headers).get("x-shizhi-action") !== "1"
    )
      throw new Error("Missing action header");
    if (key === "GET /api/v1/workspace")
      return Response.json({ demonstration: false });
    if (!Object.hasOwn(routes, key)) throw new Error("Unexpected request");
    const value = routes[key];
    return value instanceof Response ? value : Response.json(value);
  });
  return calls;
}

async function show(id = card.id) {
  render(await Details({ params: Promise.resolve({ id }) }));
  await screen.findByText("项目时间线");
}

describe("production project routes", () => {
  it("permits only the four exact desk operations without query parameters", () => {
    const methods: [string, string][] = [
      ["GET", "reading/projects"],
      ["PUT", "reading/projects/" + card.id + "/intro"],
      ["POST", "reading/projects/" + card.id + "/timeline"],
      ["POST", "reading/projects/" + card.id + "/decision"],
    ];
    for (const [verb, path] of methods) {
      for (const method of ["GET", "POST", "PATCH", "PUT", "DELETE", "HEAD"]) {
        expect(projectAllowed(path, method, new URLSearchParams())).toBe(
          method === verb,
        );
        expect(
          allowed("/api/v1/desk/" + path, method, new URLSearchParams()),
        ).toBe(method === verb);
      }
      expect(allowed("/api/v1/" + path, verb, new URLSearchParams())).toBe(
        false,
      );
      expect(
        allowed("/api/v1/desk/" + path, verb, new URLSearchParams("limit=1")),
      ).toBe(false);
      expect(
        allowed("/api/v1/desk/" + path + "/", verb, new URLSearchParams()),
      ).toBe(false);
    }
    for (const id of [
      "",
      "A".repeat(32),
      "1".repeat(31),
      "1".repeat(33),
      "../projects",
      "a%2fb",
    ]) {
      expect(
        projectAllowed(
          "reading/projects/" + id + "/timeline",
          "POST",
          new URLSearchParams(),
        ),
      ).toBe(false);
    }
  });

  it("shows the project date, owner status, description, schedule and candidates", async () => {
    const candidate = {
      ...card,
      id: "5".repeat(32),
      name: "访谈准备",
      state: "candidate",
      following: false,
      bucket: null,
      pending: 0,
    };
    const calls = serve({
      ["GET " + root]: { ...list, projects: [card, candidate] },
    });
    render(<Projects />);
    const row = (await screen.findByText(card.name)).closest("a")!;
    expect(row).toHaveAttribute("href", "/projects/" + card.id);
    expect(row).toHaveTextContent("2026 年 12 月 23 日");
    expect(row).toHaveTextContent("待本人确认");
    expect(row).toHaveTextContent(card.intro);
    expect(row).toHaveTextContent(card.next_step);
    expect(row).toHaveTextContent(card.stage);
    expect(screen.queryByText("访谈准备")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /候选/ }));
    expect(screen.getByText("访谈准备")).toBeVisible();
    expect(calls.map((c) => c.key)).toEqual([
      "GET /api/v1/workspace",
      "GET " + root,
    ]);
  });

  it("offers project creation from an empty portfolio without automatic follow", async () => {
    const calls = serve({ ["GET " + root]: { ...list, projects: [] } });
    render(<Projects />);
    fireEvent.click(await screen.findByText("创建第一个项目"));
    expect(modal().getByRole("checkbox")).not.toBeChecked();
    click("取消");
    expect(calls).toHaveLength(2);
  });

  it.each([
    ["legacy response", plan],
    [
      "missing scope",
      {
        ...before,
        scope_versions: { progress: before.scope_versions.progress },
      },
    ],
    ["wrong version", { ...before, schema_version: "reading.timeline.v0" }],
    [
      "another project",
      { ...before, project: { ...card, id: "9".repeat(32) }, changes: [] },
    ],
    [
      "different change owner",
      { ...before, changes: [{ ...mixed, project_id: "2".repeat(32) }] },
    ],
    [
      "missing confirmation state",
      { ...before, project: { ...card, recorded_status: undefined } },
    ],
    [
      "missing endpoint",
      Response.json({ error: { code: "not_found" } }, { status: 404 }),
    ],
  ] as const)(
    "fails closed on %s, without a legacy read or write",
    async (_, response) => {
      const calls = serve({ [route + "/timeline"]: response });
      render(await Details({ params: Promise.resolve({ id: card.id }) }));
      expect(await screen.findByRole("alert")).toBeVisible();
      expect(screen.queryByText("采纳进度")).toBeNull();
      expect(calls.map((c) => c.key)).toEqual([
        "GET /api/v1/workspace",
        route + "/timeline",
      ]);
    },
  );

  it("validates ids and rejects a cross-scope request before sending", async () => {
    const calls = serve({});
    await expect(getTimeline("../projects")).rejects.toMatchObject({
      status: 404,
    });
    await expect(
      decideProject(before, {
        action: "record",
        scope: "progress",
        progress: { due: null },
      }),
    ).rejects.toMatchObject({ status: 422 });
    await expect(
      decideProject(afterProgress, {
        action: "accept",
        scope: "progress",
        change_id: mixed.id,
      }),
    ).rejects.toMatchObject({ code: "stale" });
    expect(calls).toHaveLength(0);
  });

  it("keeps date pending when taking progress, requires explicit confirmation and blocks double clicks", async () => {
    const calls = serve({
      [route + "/timeline"]: before,
      [route + "/decision"]: afterProgress,
    });
    await show();
    expect(screen.getByText("为此项目选择进度文件")).toHaveAttribute(
      "href",
      "/sources?action=source&project=" + card.id,
    );
    expect(screen.getByText("查看 1 条关联资料")).toHaveAttribute(
      "href",
      "/library?project=" + card.id,
    );
    click("采纳进度");
    expect(modal().queryByText("建议的截止日")).toBeNull();
    click("保留原值");
    expect(calls).toHaveLength(2);
    click("采纳进度");
    const ok = button("确认采纳进度");
    fireEvent.click(ok);
    fireEvent.click(ok);
    expect(await screen.findByText("已采纳进度，截止日不变。")).toBeVisible();
    expect(calls.slice(2)).toEqual([
      {
        key: route + "/decision",
        body: {
          action: "accept",
          confirm: true,
          version: card.version,
          scope: "progress",
          scope_version: before.scope_versions.progress,
          change_id: mixed.id,
        },
      },
    ]);
    expect(screen.getByLabelText("项目安排")).toHaveTextContent(
      "2026 年 12 月 25 日",
    );
    expect(screen.getByLabelText("核对期限")).toHaveTextContent(
      "2026 年 12 月 27 日",
    );
    expect(screen.queryByLabelText("核对进度")).toBeNull();
  });

  it("edits only selected progress fields and preserves unselected suggestions", async () => {
    const changed = {
      ...afterProgress,
      project: {
        ...afterProgress.project,
        stage: "校稿",
        next_step: card.next_step,
      },
      changes: [
        { ...mixed, fields: { next_step: "复盘", due: mixed.fields.due } },
      ],
    };
    const calls = serve({
      [route + "/timeline"]: before,
      [route + "/decision"]: changed,
    });
    await show();
    click("编辑进度建议");
    expect(button("确认修改并采纳")).toBeDisabled();
    fireEvent.click(modal().getByRole("checkbox", { name: "采纳阶段" }));
    fireEvent.change(modal().getByDisplayValue("试读"), {
      target: { value: "校稿" },
    });
    click("确认修改并采纳");
    await screen.findByText("已采纳进度，截止日不变。");
    expect(calls.at(-1)?.body).toEqual({
      action: "edit",
      confirm: true,
      version: card.version,
      scope: "progress",
      change_id: mixed.id,
      scope_version: before.scope_versions.progress,
      progress: { stage: "校稿" },
    });
    expect(screen.getByLabelText("核对进度")).toHaveTextContent("复盘");
    expect(screen.getByLabelText("核对期限")).toBeVisible();
  });

  it("does not replay a 409 or silently replace the scope version", async () => {
    const routes = {
      [route + "/timeline"]: before,
      [route + "/decision"]: conflict(),
    };
    const calls = serve(routes);
    await show();
    click("采纳期限");
    click("确认采纳期限");
    expect(await modal().findByRole("alert")).toHaveTextContent(
      /不会自动重复提交/,
    );
    expect(modal().getByRole("alert")).not.toHaveTextContent("不应回显");
    expect(button("确认采纳期限")).toBeDisabled();
    expect(button("重新读取")).toHaveFocus();
    routes[route + "/timeline"] = {
      ...before,
      scope_versions: afterProgress.scope_versions,
    };
    click("重新读取");
    await screen.findByText("项目时间线");
    expect(calls.map((c) => c.key).slice(1)).toEqual([
      route + "/timeline",
      route + "/decision",
      route + "/timeline",
    ]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByLabelText("核对期限")).toBeVisible();
  });

  it("only describes a pending removal for an explicit null deadline", async () => {
    const calls = serve({
      [route + "/timeline"]: {
        ...before,
        changes: [{ ...mixed, fields: { due: null } }],
      },
    });
    await show();
    expect(screen.getByLabelText("核对期限")).toHaveTextContent("改为待定");
    click("采纳期限");
    expect(modal().getByText(/清除原截止日/)).toBeVisible();
    click("保留原值");
    expect(calls).toHaveLength(2);
    expect(screen.getByLabelText("项目安排")).toHaveTextContent(
      "2026 年 12 月 25 日",
    );
  });

  it("a missing deadline in an update never offers to clear the current one", async () => {
    const calls = serve({
      [route + "/timeline"]: {
        ...before,
        changes: [{ ...mixed, fields: { stage: "复核" } }],
      },
    });
    await show();
    expect(screen.queryByLabelText("核对期限")).toBeNull();
    expect(screen.queryByText(/改为待定|清除原截止日/)).toBeNull();
    click("采纳进度");
    expect(modal().queryByText(/清除原截止日/)).toBeNull();
    click("保留原值");
    expect(calls).toHaveLength(2);
  });

  it("ignores a date separately, then clears the confirmed date with an explicit null", async () => {
    const ignored = {
      ...afterProgress,
      project: { ...card, version: 5 },
      changes: [{ ...mixed, fields: { stage: "试读", next_step: "复盘" } }],
    };
    const routes: Record<string, unknown> = {
      [route + "/timeline"]: before,
      [route + "/decision"]: ignored,
    };
    const calls = serve(routes);
    await show();
    click("忽略期限建议");
    click("确认忽略");
    await screen.findByText("已忽略这条期限建议，项目进度不变。");
    expect(calls.at(-1)?.body).toEqual({
      action: "ignore",
      scope: "due",
      confirm: true,
      version: card.version,
      scope_version: before.scope_versions.due,
      change_id: mixed.id,
    });
    expect(screen.getByLabelText("核对进度")).toBeVisible();
    routes[route + "/decision"] = {
      ...ignored,
      project: { ...ignored.project, version: 6, due: null, bucket: "undated" },
    };
    click("修改期限");
    expect(button("确认保存期限")).toBeDisabled();
    click("改为待定");
    click("确认保存期限");
    await screen.findByText("已保存期限，项目进度不变。");
    expect(calls.at(-1)?.body).toEqual({
      action: "record",
      scope: "due",
      confirm: true,
      version: 5,
      scope_version: ignored.scope_versions.due,
      progress: { due: null },
    });
    expect(screen.getByLabelText("项目安排")).toHaveTextContent("期限待定");
  });

  it("saves only the changed manual progress fields", async () => {
    const calls = serve({
      [route + "/timeline"]: before,
      [route + "/decision"]: {
        ...before,
        project: { ...card, risk: "待复审", version: 5 },
      },
    });
    await show();
    click("记录进度");
    expect(modal().queryByLabelText(/截止日/)).toBeNull();
    fireEvent.change(modal().getByLabelText(/风险/), {
      target: { value: "待复审" },
    });
    click("确认保存进度");
    await screen.findByText("已保存进度，截止日不变。");
    expect(calls.at(-1)?.body).toEqual({
      action: "record",
      scope: "progress",
      confirm: true,
      version: card.version,
      scope_version: before.scope_versions.progress,
      progress: { risk: "待复审" },
    });
  });

  it("keeps status, completion, stop, and resume separate", async () => {
    const completed = {
      ...before,
      project: {
        ...card,
        state: "completed",
        recorded_status: "finished",
        version: 5,
        bucket: null,
      },
    };
    const paused = {
      ...completed,
      project: {
        ...completed.project,
        state: "paused",
        following: false,
        version: 6,
      },
    };
    const routes: Record<string, unknown> = {
      [route + "/timeline"]: before,
      [route + "/decision"]: completed,
    };
    const calls = serve(routes);
    await show();
    click("完成");
    click("确认记录");
    await screen.findByText("本人状态已记录为「完成」。");
    expect(button("完成")).toBeDisabled();
    expect(screen.getByLabelText("核对进度")).toBeVisible();
    routes[route + "/decision"] = paused;
    click("停止跟进");
    click("确认停止跟进");
    await screen.findByText("已停止跟进，关联进度来源已停用。");
    expect(screen.queryByText("记录进度")).toBeNull();
    expect(screen.queryByLabelText("核对进度")).toBeNull();
    routes[route + "/decision"] = {
      ...completed,
      project: { ...completed.project, version: 7 },
    };
    click("恢复跟进");
    click("确认跟进");
    await screen.findByText("已恢复跟进，完成状态保留，不再提醒。");
    expect(button("完成")).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText("为此项目选择进度文件")).toBeNull();
    expect(calls.slice(2).map((c) => c.body)).toEqual([
      { action: "status", version: 4, status: "finished", confirm: true },
      { action: "follow", version: 5, following: false, confirm: true },
      { action: "follow", version: 6, following: true, confirm: true },
    ]);
  });

  it("uses a separate intro revision, re-reads, and renames without the schedule", async () => {
    const intro = { ...card, intro: "检查音频标记。", intro_version: 3 };
    const renamed = { ...intro, name: "录音核对", version: 5 };
    const patch = "PATCH /api/v1/desk/projects/" + card.id;
    const routes: Record<string, unknown> = {
      [route + "/timeline"]: before,
      ["PUT " + prefix + "/intro"]: intro,
      [patch]: { ...plan, ...renamed },
    };
    const calls = serve(routes);
    await show();
    click("编辑简介");
    expect(button("保存简介")).toBeDisabled();
    fireEvent.change(modal().getByLabelText(/项目简介/), {
      target: { value: intro.intro },
    });
    routes[route + "/timeline"] = { ...before, project: intro };
    click("保存简介");
    expect(await screen.findByText(intro.intro)).toBeVisible();
    click("修改项目名称");
    fireEvent.change(modal().getByRole("textbox", { name: /项目名称/ }), {
      target: { value: renamed.name },
    });
    routes[route + "/timeline"] = { ...before, project: renamed };
    click("保存名称");
    expect(await screen.findByText(renamed.name)).toBeVisible();
    expect(screen.getByLabelText("项目安排")).toHaveTextContent(card.stage);
    expect(calls.slice(2)).toEqual([
      {
        key: "PUT " + prefix + "/intro",
        body: {
          confirm: true,
          project_version: 4,
          intro_version: 2,
          intro: intro.intro,
        },
      },
      { key: route + "/timeline", body: { limit: 20 } },
      { key: patch, body: { confirm: true, version: 4, name: renamed.name } },
      { key: route + "/timeline", body: { limit: 20 } },
    ]);
  });

  it("uses the event cursor and rejects changed scopes before appending older rows", async () => {
    const event = {
      id: "6".repeat(32),
      created_at: noon,
      action: "status_settled",
      previous: card,
      current: card,
      evidence: [],
    };
    const previous = {
      ...event,
      id: "7".repeat(32),
      action: "progress_recorded",
    };
    const older = { ...event, id: "8".repeat(32), action: "due_ignored" };
    const routes: Record<string, unknown> = {
      [route + "/timeline"]: {
        ...before,
        events: [event],
        next_before: event.id,
      },
    };
    const calls = serve(routes);
    await show();
    routes[route + "/timeline"] = {
      ...before,
      events: [previous],
      next_before: previous.id,
    };
    click("查看更早记录");
    expect(await screen.findByText("本人更新进度")).toBeVisible();
    expect(screen.getByText("本人记录为暂时完成")).toBeVisible();
    expect(calls.at(-1)?.body).toEqual({ before: event.id, limit: 20 });
    routes[route + "/timeline"] = {
      ...before,
      events: [older],
      scope_versions: afterProgress.scope_versions,
    };
    click("查看更早记录");
    expect(await screen.findByRole("alert")).toHaveTextContent(/数据已变化/);
    expect(
      screen.queryByText("忽略期限建议", { selector: "summary span" }),
    ).toBeNull();
    expect(button("查看更早记录")).toBeDisabled();
  });
});

// The isolated checker supplies real in-process ASGI responses and generated
// identifiers. No stored user data or credentials are needed for this walk-through.
const captured = process.env.SHIZHI_PROJECT_CASE;
if (captured) {
  it("replays a real mixed suggestion through the actual desktop routes and refreshed revisions", async () => {
    const c = JSON.parse(readFileSync(captured, "utf8"));
    const projects = portfolio.parse(c.list);
    const start = timeline.parse(c.start);
    const accepted = timeline.parse(c.accepted);
    const finished = timeline.parse(c.finished);
    const dated = timeline.parse(c.dated);
    const id = start.project.id;
    const path = "POST " + root + "/" + id;
    const routes: Record<string, unknown> = {
      ["GET " + root]: projects,
      [path + "/timeline"]: start,
      [path + "/decision"]: accepted,
    };
    const calls = serve(routes);
    const listPage = render(<Projects />);
    const link = (await screen.findByText(start.project.name)).closest("a")!;
    expect(link).toHaveAttribute("href", "/projects/" + id);
    expect(link).toHaveTextContent(start.project.intro);
    listPage.unmount();
    await show(id);
    click("采纳进度");
    click("确认采纳进度");
    await screen.findByText("已采纳进度，截止日不变。");
    expect(screen.getByLabelText("项目安排")).toHaveTextContent(
      "2026 年 8 月 20 日",
    );
    expect(screen.getByLabelText("核对期限")).toHaveTextContent(
      "2026 年 8 月 29 日",
    );
    routes[path + "/decision"] = finished;
    click("完成");
    click("确认记录");
    await screen.findByText("本人状态已记录为「完成」。");
    routes[path + "/decision"] = dated;
    routes["GET " + root] = c.after;
    click("采纳期限");
    click("确认采纳期限");
    await screen.findByText("已采纳期限，项目仍为完成。");
    await screen.findByText("已跟进项目的建议已全部核对。");
    expect(screen.getByLabelText("项目安排")).toHaveTextContent(
      "2026 年 8 月 29 日",
    );
    expect(button("完成")).toBeDisabled();
    expect(
      calls.filter((c) => c.key === path + "/decision").map((c) => c.body),
    ).toEqual([
      {
        action: "accept",
        scope: "progress",
        version: start.project.version,
        confirm: true,
        scope_version: start.scope_versions.progress,
        change_id: start.changes[0].id,
      },
      {
        action: "status",
        version: accepted.project.version,
        confirm: true,
        status: "finished",
      },
      {
        action: "accept",
        scope: "due",
        version: finished.project.version,
        confirm: true,
        scope_version: finished.scope_versions.due,
        change_id: finished.changes[0].id,
      },
    ]);
    expect(dated).toEqual(timeline.parse(c.reopened));
  });
}

it("restores the related-materials link after the project timeline is loaded again", async () => {
  const fragment = "#reading-projects/" + card.id;
  history.replaceState(
    { szFromPortfolio: true, other: 123 },
    "",
    "/today" + fragment,
  );
  serve({ [route + "/timeline"]: before });
  const { ReadingDetails } = await import("@/components/project-reading");
  const detail = () =>
    render(<ReadingDetails id={card.id} returnToList={vi.fn()} />);
  const first = detail();
  const link = await screen.findByText("查看 1 条关联资料");
  const stop = (e: MouseEvent) => e.preventDefault();
  document.addEventListener("click", stop, { once: true });
  vi.spyOn(window, "scrollY", "get").mockReturnValue(1048);
  fireEvent.click(link);
  expect(history.state).toMatchObject({ szFromPortfolio: true, other: 123 });
  expect(JSON.stringify(history.state)).not.toContain(card.name);
  first.unmount();
  vi.mocked(window.scrollTo).mockClear();
  detail();
  expect(await screen.findByText("查看 1 条关联资料")).toHaveFocus();
  expect(window.scrollTo).toHaveBeenCalledWith({
    top: 1048,
    behavior: "instant",
  });
});
