import "@testing-library/jest-dom/vitest";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createInterface } from "node:readline";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { SourcesPage } from "@/components/sources";
import { allowed } from "@/lib/gateway";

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
afterEach(cleanup);

const click = async (name: string | RegExp) => {
  const button = await screen.findByRole("button", { name }, { timeout: 6000 });
  expect(button).toBeEnabled();
  fireEvent.click(button);
};
const select = (name: string, value: string) =>
  fireEvent.change(screen.getByRole("combobox", { name }), {
    target: { value },
  });

// Run with scripts/check_profile_integration.py. No listening socket, account,
// native file picker or real scanner is used. The UI supplies all request bodies.
const base = process.env.SHIZHI_PROFILE_FIXTURE;
it.runIf(base)(
  "uses separate versioned requests and preserves history after reclassification",
  async () => {
    const bridge = spawn(
      "../backend/.venv/bin/python",
      ["-IB", "../scripts/check_profile_integration.py", "--pipe"],
      {
        env: {
          NODE_ENV: "test",
          SHIZHI_PROFILE_FIXTURE: base,
          SHIZHI_INSTANCE_DIR: base + "/instance",
          HOME: base,
          TMPDIR: base,
          LANG: "en_US.UTF-8",
          PATH: "/usr/bin:/bin",
        },
        stdio: ["pipe", "pipe", "inherit"],
      },
    );
    const done = once(bridge, "exit");
    const replies = createInterface({ input: bridge.stdout })[
      Symbol.asyncIterator
    ]();
    const history: {
      path: string;
      method: string;
      body: Record<string, unknown>;
    }[] = [];
    const writes = () => history.filter((req) => req.method !== "GET");
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      const method = init.method ?? "GET";
      if (!allowed(url, method, new URLSearchParams()))
        throw new Error("Rejected by desktop gateway");
      const path = url.replace(/^\/api\/v1\/(?:desk\/)?/, "");
      const body = init.body ? JSON.parse(String(init.body)) : null;
      if (
        method !== "GET" &&
        new Headers(init.headers).get("X-Shizhi-Action") !== "1"
      )
        throw new Error("Missing action marker");
      const req = { method, path, body };
      history.push(req);
      bridge.stdin.write(JSON.stringify(req) + "\n");
      const line = await replies.next();
      if (line.done) throw new Error("Backend stopped");
      return Response.json(JSON.parse(line.value));
    });
    try {
      render(<SourcesPage />);
      await click("所有用户的应用程序");
      await click("常用命令行工具");
      expect(writes()).toHaveLength(0);
      await click("保存位置");
      expect(await screen.findByText("位置已保存，未开启扫描。")).toBeVisible();
      expect(writes()).toEqual([
        {
          path: "discovery/locations",
          method: "PUT",
          body: { version: 1, confirm: true, locations: ["personal"] },
        },
      ]);
      const toggle = screen.getByRole("switch", { name: "扫描本机 AI 应用" });
      expect(toggle).toHaveAttribute("aria-checked", "false");
      fireEvent.click(toggle);
      await click(/云杉笔记/);
      await click("核对范围");
      select("应用用途", "research");
      await click("预览影响");
      await screen.findByRole("dialog", { name: "核对归类影响" });
      expect(screen.getByText(/只保存归类/)).toBeVisible();
      expect(writes()[1].body).toEqual({
        version: 2,
        confirm: true,
        enabled: true,
        locations: ["personal"],
      });
      expect(writes()[2].body).toEqual({
        name: "云杉笔记",
        purpose: "research",
        app: "spruce",
        discovery_version: 3,
      });
      await click("确认归类");
      expect(await screen.findByText("未允许读取")).toBeVisible();
      expect(writes()[3].body).toEqual({
        ...writes()[2].body,
        confirm: true,
        preview_id: expect.stringMatching(/^[a-f0-9]{64}$/),
      });
      expect(screen.queryByRole("button", { name: "开启收件" })).toBeNull();
      await click("允许读取");
      fireEvent.change(screen.getByLabelText("文件位置"), {
        target: { value: "/sample/问答.json" },
      });
      expect(writes()).toHaveLength(4);
      await click("确认允许读取");
      expect(await screen.findByText("已允许读取 · 收件已关闭")).toBeVisible();
      expect(writes()[4].body).toEqual({
        version: 1,
        confirm: true,
        enabled: true,
        location: "/sample/问答.json",
      });
      expect(screen.queryByText("恢复读取")).toBeNull();
      await click("收件计划");
      select("收件频率", "fixed");
      await click("周日");
      await click("预览计划");
      const schedule = { mode: "fixed", days: [7], times: ["09:00"] };
      await screen.findByRole("dialog", { name: "核对收件计划" });
      expect(screen.getByText(/下三次收件/)).toBeVisible();
      expect(writes()[5].body).toEqual({ schedule });
      await click("确认保存计划");
      expect(await screen.findByText(/计划 · 周日 09:00/)).toBeVisible();
      expect(writes()[6].body).toEqual({ version: 2, confirm: true, schedule });
      expect(screen.getByText("已允许读取 · 收件已关闭")).toBeVisible();
      await click("收件计划");
      expect(screen.getByRole("button", { name: "周日" })).toHaveAttribute(
        "aria-pressed",
        "true",
      );
      await click("取消");
      await click("开启收件");
      await click("确认开启收件");
      expect(await screen.findByText("已允许读取 · 收件已开启")).toBeVisible();
      expect(writes()[7].body).toEqual({
        version: 3,
        enabled: true,
        confirm: true,
      });
      await click("手动收件");
      await click("确认手动收件");
      expect(await screen.findByText("同步完成")).toBeVisible();
      expect(writes()[8].body).toEqual({ version: 2, confirm: true });
      await click("调整归类");
      select("应用用途", "reports");
      await click("预览影响");
      await screen.findByRole("dialog", { name: "核对归类影响" });
      expect(screen.getByText(/撤销旧范围的读取授权/)).toBeVisible();
      const id = writes()[4].path.split("/")[2];
      expect(writes()[9].body).toEqual({
        name: "云杉笔记",
        purpose: "reports",
        profile_id: id,
        version: 4,
      });
      await click("确认归类");
      await screen.findByText("未允许读取");
      const card = within(
        await screen.findByRole("article", { name: "云杉笔记" }),
      );
      expect(card.getByText("未允许读取")).toBeVisible();
      expect(card.getByText("资讯报告")).toBeVisible();
      expect(card.getByText(/计划 · 周日/)).toBeVisible();
      expect(screen.queryByText("恢复读取")).toBeNull();
      expect(screen.queryByText("开启收件")).toBeNull();
      expect(writes().map((req) => req.method + " " + req.path)).toEqual([
        "PUT discovery/locations",
        "PUT discovery/scan",
        "POST discovery/profiles/preview",
        "POST discovery/profiles/confirm",
        "PUT discovery/profiles/" + id + "/permission",
        "POST collection/preview",
        "PUT discovery/profiles/" + id + "/schedule",
        "PUT discovery/profiles/" + id + "/collection",
        expect.stringMatching(/^POST sources\/[a-f0-9]{32}\/sync$/),
        "POST discovery/profiles/preview",
        "POST discovery/profiles/confirm",
      ]);
      expect(writes()[8].path.split("/")[1]).not.toBe(id);

      await click("允许读取");
      fireEvent.change(screen.getByLabelText("专用收件箱"), {
        target: { value: "/sample/收件箱" },
      });
      await click("确认允许读取");
      await screen.findByText("已允许读取 · 收件已关闭");
      expect(writes()[11].body).toEqual({
        confirm: true,
        version: 5,
        enabled: true,
        location: "/sample/收件箱",
      });
      await click("收件计划");
      select("收件频率", "interval");
      fireEvent.change(screen.getByRole("spinbutton"), {
        target: { value: "2" },
      });
      await click("预览计划");
      await click("确认保存计划");
      await screen.findByText("计划 · 每 2 小时");
      await click("开启收件");
      await click("确认开启收件");
      await screen.findByText("已允许读取 · 收件已开启");
      await click("暂停收件");
      await click("确认暂停收件");
      await screen.findByText("已允许读取 · 收件已关闭");
      await click("撤回读取许可");
      await click("确认撤回读取许可");
      await screen.findByText("未允许读取");
      const interval = { mode: "interval", hours: 2 };
      expect(
        writes()
          .slice(12)
          .map((req) => req.body),
      ).toEqual([
        { schedule: interval },
        { schedule: interval, version: 6, confirm: true },
        { enabled: true, version: 7, confirm: true },
        { enabled: false, version: 8, confirm: true },
        { enabled: false, version: 9, confirm: true },
      ]);
      expect(screen.queryByText("恢复读取")).toBeNull();
      await click("手动添加应用");
      fireEvent.change(screen.getByRole("textbox", { name: /应用名称/ }), {
        target: { value: "云杉进度" },
      });
      select("应用用途", "progress");
      await click("预览影响");
      await click("确认归类");
      const progress = within(
        await screen.findByRole("article", { name: "云杉进度" }),
      );
      fireEvent.click(progress.getByRole("button", { name: "允许读取" }));
      const option = screen.getByRole("option", {
        name: "云杉试验",
      }) as HTMLOptionElement;
      select("跟进中的项目", option.value);
      fireEvent.change(screen.getByLabelText("文件位置"), {
        target: { value: "/sample/进度.md" },
      });
      await click("确认允许读取");
      await screen.findByText("已允许读取 · 收件已关闭");
      expect(writes()[17].body).toEqual({
        name: "云杉进度",
        purpose: "progress",
      });
      expect(writes()[19].body).toEqual({
        confirm: true,
        enabled: true,
        version: 1,
        location: "/sample/进度.md",
        project_id: option.value,
        project_version: 1,
      });
      expect(
        writes()
          .slice(11)
          .map((req) => req.path.split("/").at(-1)),
      ).toEqual([
        "permission",
        "preview",
        "schedule",
        "collection",
        "collection",
        "permission",
        "preview",
        "confirm",
        "permission",
      ]);
      expect(writes()).toHaveLength(20);
      expect(screen.queryByText("恢复读取")).toBeNull();
    } finally {
      bridge.stdin.end();
      await done;
    }
    expect((await done)[0]).toBe(0);
  },
  25000,
);
