import { describe, expect, it, vi } from "vitest";
import { task, settings, canSend, projectDetail, byId, type Task } from "@/lib/operations";
import { clearFilters, query, parseTags, fileProblem, asBase64, getPage } from "@/lib/library";
import { preview, readableError, sameSet, serviceState } from "@/lib/model";
import { confirmTask } from "@/components/job";
import { reviewChange } from "@/components/project-form";
import { recentErrors } from "@/lib/client";
import { cfg, plan, previewTask } from "./ops-samples";

describe("project decision payloads", () => {
  it.each(["accept", "edit", "ignore"] as const)(
    "sends both versions and only the reviewed fields for %s",
    async (choice) => {
      const fetcher = vi
        .fn<(url: string, opts: RequestInit) => Promise<Response>>()
        .mockResolvedValue(Response.json(plan));
      vi.stubGlobal("fetch", fetcher);
      const edit = { due: "2026-12-28" };
      await reviewChange(plan, plan.changes[0], choice, edit);
      const [url, opts] = fetcher.mock.calls[0];
      expect(url).toBe("/api/v1/desk/changes/" + plan.changes[0].id + "/review");
      expect(opts.method).toBe("POST");
      const payload = JSON.parse(String(opts.body));
      expect(payload).toEqual({
        confirm: true,
        action: choice,
        version: 2,
        project_version: 4,
        ...(choice === "edit" && { progress: edit }),
      });
    },
  );
  it("rejects a proposal for a different project", () => {
    expect(
      projectDetail.safeParse({
        ...plan,
        changes: [{ ...plan.changes[0], project_id: "8".repeat(32) }],
      }).success,
    ).toBe(false);
  });
  it("rejects fields outside progress and an invalid deadline", () => {
    for (const fields of [{ state: "active" }, { due: "2026-02-29" }, {}]) {
      expect(
        projectDetail.safeParse({ ...plan, changes: [{ ...plan.changes[0], fields }] }).success,
      ).toBe(false);
    }
  });
  it("blocks a malformed URL key before fetching", async () => {
    const fn = vi.fn();
    vi.stubGlobal("fetch", fn);
    await expect(byId("projects", "../sources", projectDetail)).rejects.toMatchObject({ status: 404 });
    expect(fn).not.toHaveBeenCalled();
  });
});

describe("library input boundaries", () => {
  it.each([
    "file.pdf",
    "调研.DOCX",
    "a.htm",
    "a.HTML",
    "report.markdown",
    "q.md",
    "two.csv",
    "笔记.txt",
  ])("allows %s at exactly 5 MiB", (name) => {
    expect(fileProblem({ name, size: 5 * 1024 * 1024 })).toBe("");
  });
  it.each([
    ".a.md",
    "a.sh.txt",
    "abc..txt",
    "x%.pdf",
    "folder/name.md",
    "a\\file.md",
    "b.exe",
    "a.svg",
    "t.jpg",
    "$a.md",
    "x\n.txt",
    "界".repeat(82) + ".txt",
  ])("refuses %s", (name) => {
    expect(fileProblem({ name, size: 9 })).toBeTruthy();
  });
  it("distinguishes empty and oversized files", () => {
    expect(fileProblem({ name: "a.md", size: 0 })).toContain("为空");
    expect(fileProblem({ name: "a.md", size: 5 * 1024 * 1024 + 1 })).toContain("5 MiB");
  });
  it("encodes the selected bytes without a URL prefix", async () => {
    const file = new File(["测试原文"], "小样.txt");
    expect(await asBase64(file)).toBe(Buffer.from("测试原文").toString("base64"));
  });
  it("deduplicates tags split with either Chinese or ASCII punctuation", () => {
    expect(parseTags(" 项目, , 项目， 延迟 ，抽样 ")).toEqual(["项目", "延迟", "抽样"]);
  });
  it("escapes keywords without manufacturing new filters", () => {
    const path = query({ ...clearFilters, q: "a&source=manual # +%", tag: "标签", missing: true }, 24);
    const params = new URLSearchParams(path.split("?")[1]);
    expect(Object.fromEntries(params)).toEqual({
      q: "a&source=manual # +%",
      tag: "标签",
      missing: "true",
      readable_only: "true",
      offset: "24",
      limit: "12",
    });
  });
  it("rejects an unexpected page without storing search content or the server text", async () => {
    vi.stubGlobal("fetch", async () =>
      Response.json({ items: [], total: 0, offset: 0, available_tags: [] }),
    );
    await expect(
      getPage("library?q=private-query", 12, new AbortController().signal),
    ).rejects.toMatchObject({ code: "stale" });
    vi.stubGlobal("fetch", async () =>
      Response.json({ error: { code: "unrecognized", message: "private-body" } }, { status: 400 }),
    );
    await expect(
      getPage("library?q=private-query", 0, new AbortController().signal),
    ).rejects.toMatchObject({ code: "unexpected" });
    expect(JSON.stringify(recentErrors())).not.toMatch(/private-query|private-body/);
  });
});

describe("preview and consent", () => {
  it("retains only public fields in a settings response", () => {
    expect(settings.parse({ ...cfg, api_key: "irrelevant-field" })).toEqual(cfg);
    expect(settings.safeParse({ ...cfg, has_key: false }).success).toBe(false);
  });
  it("breaks a confirmation if a material belongs to another category", () => {
    const job = previewTask();
    expect(task.safeParse({ ...job, categories: ["public"] }).success).toBe(false);
    expect(task.safeParse({ ...job, categories: [], purpose: "connection" }).success).toBe(false);
    expect(task.safeParse({ ...job, materials: [...job.materials, ...job.materials] }).success).toBe(
      false,
    );
    expect(sameSet(["project", "public"], ["public", "project"])).toBe(true);
    expect(sameSet(["research"], ["project"])).toBe(false);
  });
  it.each([
    { state: "running" },
    { provider: "local" },
    { materials: [] },
    { model: "" },
    { error: { code: "limit" } },
    { state: "done", can_confirm: false, usage: { structure: "invalid" } },
    { local: [{ refs: ["P2"], text: "wrong" }] },
    { categories: ["invalid"] },
    { revision: "" },
  ])("rejects a malformed task %j", (changes) => {
    expect(task.safeParse({ ...previewTask(), ...changes }).success).toBe(false);
  });
  it("only permits the current, explicitly open, nonempty version", () => {
    const job = previewTask(),
      now = job.created_at;
    expect(canSend(job, cfg, now, false)).toBe(true);
    expect(canSend(job, cfg, now + 1800000, false)).toBe(false);
    expect(canSend({ ...job, can_confirm: false }, cfg, now, false)).toBe(false);
    expect(canSend({ ...job, materials: [] }, cfg, now, false)).toBe(false);
    expect(canSend({ ...job, provider: "local" }, cfg, now, false)).toBe(false);
  });
  it.each(["api", "deepseek"] as const)(
    "needs both budget approval and one-off acceptance for %s",
    (provider) => {
      const job = { ...previewTask(), provider, target: cfg.base_url, model: cfg.model };
      expect(canSend(job, cfg, job.created_at, true)).toBe(false);
      expect(canSend(job, { ...cfg, metered_allowed: true }, job.created_at, false)).toBe(false);
      expect(canSend(job, { ...cfg, metered_allowed: true }, job.created_at, true)).toBe(true);
      if (provider === "api")
        expect(
          canSend(
            job,
            { ...cfg, metered_allowed: true, base_url: "https://elsewhere.example" },
            job.created_at,
            true,
          ),
        ).toBe(false);
    },
  );
  it("keeps an unrecognized provider error out of the UI", () => {
    expect(readableError("untrusted")).not.toContain("untrusted");
    expect(serviceState({ ...previewTask(), error: { code: "stale_preview" } })).toBe("预览已失效");
  });
  it("does not accept a preview against another requested target", async () => {
    const fn = vi.fn(async () => Response.json(previewTask()));
    vi.stubGlobal("fetch", fn);
    await expect(preview("api", ["project"], "summary")).rejects.toMatchObject({ code: "stale" });
    expect(fn).toHaveBeenCalledTimes(1);
  });
  it.each(["target", "revision", "model", "materials", "settings", "expiry"] as const)(
    "rechecks %s before dispatch",
    async (field) => {
      const job = previewTask();
      const later = {
        ...job,
        ...(field === "materials"
          ? { materials: [{ ...job.materials[0], text: "变更" }] }
          : field === "expiry"
            ? { created_at: Date.now() - 1800001 }
            : { [field]: "changed" }),
      };
      const fetcher = vi.fn(async (path: string, opts: RequestInit) => {
        expect(opts.method).toBe("GET");
        return Response.json(
          path.endsWith("settings")
            ? { ...cfg, revision: field === "settings" ? "changed" : cfg.revision }
            : later,
        );
      });
      vi.stubGlobal("fetch", fetcher);
      await expect(confirmTask(job, cfg, false)).rejects.toMatchObject({ code: "stale_preview" });
      expect(fetcher).toHaveBeenCalledTimes(2);
    },
  );
  it("recovers the original job after a dropped receipt and never retries the POST", async () => {
    const job = previewTask();
    const running: Task = { ...job, state: "running", can_confirm: false };
    let sent = false;
    const fetcher = vi.fn(async (path: string, opts: RequestInit) => {
      if (opts.method === "POST") {
        sent = true;
        expect(JSON.parse(String(opts.body))).toEqual({
          revision: job.revision,
          confirm: true,
          accept_metered: false,
        });
        throw new Error("network");
      }
      return Response.json(path.endsWith("settings") ? cfg : sent ? running : job);
    });
    vi.stubGlobal("fetch", fetcher);
    expect(await confirmTask(job, cfg, false)).toEqual(running);
    expect(fetcher.mock.calls.map((c) => c[1].method)).toEqual(["GET", "GET", "POST", "GET"]);
  });
});
