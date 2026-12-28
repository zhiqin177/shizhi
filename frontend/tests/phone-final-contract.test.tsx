import "@testing-library/jest-dom/vitest";
import { readFileSync, realpathSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { isAbsolute, sep } from "node:path";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { z } from "zod";
import {
  editionSchema,
  matchesEdition,
  type EditionQuery,
} from "@/lib/editions";
import type { DeviceKeys } from "@/phone/device";
import { Phone } from "@/phone/phone";
import { feedSchema, newsSchema, projectsSchema } from "@/phone/projection";
import { pageFor } from "@/phone/route";
import { Reader } from "@/phone/session";
import { live } from "./journal-samples";

// Test-only cross-check. The integration run supplies an explicit, local JSON
// export of _authorized_payload with synthetic rows. No directory search,
// production fallback, pairing, key material or stored phone is involved.
const marker = "shizhi.phone.synthetic.v1";
const capabilities = ["phone.feed.v1", "phone.projects.v1", "phone.news.v1"];
const contract = z.strictObject({
  fixture: z.literal(marker),
  status: z.strictObject({
    paired: z.literal(true),
    capabilities: z.array(z.string()),
  }),
  news: newsSchema,
  feed: feedSchema,
  projects: projectsSchema,
  empty: projectsSchema,
  legacyStatus: z.strictObject({ paired: z.literal(true) }),
  legacyRead: editionSchema,
});

function builtIn() {
  const source = "虚构公开日报";
  const rows = ["引用定位", "原文缺失"].map((title) => ({
    section: "news",
    day: null,
    story: { ...live.news[0], title, source, url: "", stated_time: false },
    time_info: {
      datetime: null,
      basis: "unknown",
      precision: "unknown",
      label: "时间未注明",
    },
  }));
  const feed = {
    schema_version: "phone.feed.v1",
    today: "2026-12-27",
    items: rows,
    next_page: null,
  };
  const projects = {
    schema_version: "phone.projects.v1",
    items: [
      {
        alias: "虚构的检索项目",
        stage: "检查",
        latest: "已核对日期。",
        next: "",
        updated: "",
        due: "2027-01-04",
        history: [],
      },
    ],
  };
  return {
    fixture: marker,
    status: { paired: true, capabilities },
    news: {
      ...feed,
      schema_version: "phone.news.v1",
      items: rows.map((row, i) => ({
        ...row,
        original: {
          state: i ? "missing" : "available",
          source,
          url: "",
          position: i ? null : 1,
          text: i ? "" : "虚构的第一条原文。\n只能引用当前这条资讯。",
        },
      })),
    },
    feed,
    projects,
    empty: { ...projects, items: [] },
    legacyStatus: { paired: true },
    legacyRead: live,
  };
}

function loadSynthetic(path: string) {
  if (!isAbsolute(path))
    throw Error("Synthetic JSON must have an absolute temporary path");
  const file = realpathSync(path);
  const roots = [tmpdir(), "/tmp"].map((dir) => realpathSync(dir) + sep);
  if (!roots.some((root) => file.startsWith(root)) || !statSync(file).isFile())
    throw Error(
      "Synthetic JSON must be a regular file in the temporary directory",
    );
  return JSON.parse(readFileSync(file, "utf8")) as unknown;
}

const path = process.env.SHIZHI_FICTIONAL_PHONE_CONTRACT;
const input: unknown = path === undefined ? builtIn() : loadSynthetic(path);
const data = contract.parse(input);
function openByTitle(index: number) {
  const item = data.news.items[index];
  const visible = data.news.items.filter(
    (row) =>
      row.story.state === "available" && row.time_info.basis !== "confirmed",
  );
  // API order includes private approvals. Navigation in the public view
  // must preserve the order and multiplicity of just the daily headlines.
  expect(
    Array.from(
      document.querySelectorAll(".stream-title"),
      (el) => el.textContent,
    ),
  ).toEqual(visible.map((row) => row.story.title));
  expect(visible).toContain(item);
  fireEvent.click(
    screen.getByRole("button", { name: (title) => title === item.story.title }),
  );
}
type Mode = "news" | "feed" | "legacy";
let active: Reader | undefined;
async function open(mode: Mode = "news") {
  const device = { id: "synthetic-only" } as DeviceKeys;
  const blocked = async () => {
    throw Error("Unexpected operation");
  };
  // Only the transport boundary is substituted. The same Reader and Phone
  // consume the exact decoded objects that the production validators accept.
  const api = {
    exchange: blocked,
    status: blocked,
    logout: blocked,
    negotiate: vi.fn(async () => {
      if (mode === "legacy") return data.legacyStatus;
      if (mode === "feed")
        return {
          ...data.status,
          capabilities: data.status.capabilities.filter(
            (name) => name !== "phone.news.v1",
          ),
        };
      return data.status;
    }),
    read: vi.fn(
      async (_device: DeviceKeys, _signal: AbortSignal, q: EditionQuery) => {
        if (!matchesEdition(data.legacyRead, q))
          throw Error("Legacy read did not match the live query");
        return data.legacyRead;
      },
    ),
    news: vi.fn(async () => data.news),
    feed: vi.fn(async () => data.feed),
    projects: vi.fn(async () => data.projects),
  };
  const reader = new Reader(pageFor("#feed"), api, async () => device, true);
  active = reader;
  await reader.start(null);
  render(<Phone reader={reader} />);
  return { reader, api };
}

beforeEach(() => {
  history.replaceState(null, "", "#feed");
  vi.stubGlobal(
    "fetch",
    vi.fn(() => {
      throw Error("Unexpected network access");
    }),
  );
  vi.stubGlobal("scrollTo", vi.fn());
});
afterEach(() => {
  cleanup();
  active?.suspend();
  active = undefined;
  expect(fetch).not.toHaveBeenCalled();
});

describe(
  path === undefined
    ? "built-in synthetic phone contract"
    : "exported synthetic phone contract",
  () => {
    it.each(["available", "missing"] as const)(
      "renders granted news with original state %s",
      async (state) => {
        expect([...data.status.capabilities].sort()).toEqual(
          [...capabilities].sort(),
        );
        const { reader, api } = await open();
        expect(api.negotiate).toHaveBeenCalledOnce();
        expect(api.news).toHaveBeenCalledOnce();
        expect(api.feed).not.toHaveBeenCalled();
        expect(api.read).not.toHaveBeenCalled();
        expect(reader.snapshot().feed?.[0]).toBe(data.news);
        const index = data.news.items.findIndex(
          (item) => item.original?.state === state,
        );
        expect(index).toBeGreaterThanOrEqual(0);
        const original = data.news.items[index].original!;
        openByTitle(index);
        const full = screen.queryByRole("region", { name: "资讯原文" });
        if (state === "available") {
          expect(full?.textContent).toBe(original.text);
          expect(
            screen.getByRole("region", { name: "原文与出处" }),
          ).toHaveTextContent(original.source);
        } else {
          expect(full).toBeNull();
          expect(screen.getByText("原文未提供")).toBeVisible();
          expect(original.text).toBe("");
          expect(original.position).toBeNull();
        }
      },
    );

    if (path !== undefined) {
      it("keeps the confirmed research summary separately available, never in daily navigation", async () => {
        const { api } = await open();
        const approvals = data.news.items.filter(
          (r) => r.time_info.basis === "confirmed",
        );
        expect(approvals).toHaveLength(1);
        const summary = approvals[0].story.excerpt;
        expect(summary.length).toBeGreaterThan(0);
        expect(document.body).not.toHaveTextContent(summary);
        fireEvent.click(screen.getByRole("button", { name: "已核准摘要 · 1" }));
        expect(document.querySelectorAll(".stream-title")).toHaveLength(1);
        expect(document.body).toHaveTextContent(summary);
        expect(document.body).not.toHaveTextContent("末段校对标记");
        fireEvent.click(screen.getByRole("button", { name: "返回每日资讯" }));
        expect(document.body).not.toHaveTextContent(summary);
        expect(document.body).toHaveTextContent("末段校对标记");
        expect(api.news).toHaveBeenCalledOnce();
      });
      it("renders the exported authorized long copy verbatim without making it part of the old feed", async () => {
        const index = data.news.items.findIndex(
          (item) =>
            item.original?.state === "available" &&
            (item.original?.text.length ?? 0) > 360,
        );
        expect(index).toBeGreaterThanOrEqual(0);
        const article = data.news.items[index];
        const full = article.original!.text;
        expect(full.split("\n")).toHaveLength(21);
        expect(full.endsWith("末段校对标记：以下一版的正式目录为准。")).toBe(
          true,
        );
        expect(article.story.excerpt.length).toBe(360);
        expect(JSON.stringify(data.feed)).not.toContain("末段校对标记");
        expect(JSON.stringify(data.legacyRead)).not.toContain("末段校对标记");
        const { reader } = await open();
        openByTitle(index);
        expect(
          screen.getByRole("region", { name: "资讯原文" }).textContent,
        ).toBe(full);
        await act(async () => {
          reader.suspend();
        });
        expect(document.body.textContent).not.toContain("末段校对标记");
      });
    }

    it("shows just the granted due date, then removes the project after withdrawal", async () => {
      const { reader, api } = await open();
      expect(data.projects.items).toHaveLength(1);
      expect(data.empty.items).toHaveLength(0);
      const project = data.projects.items[0];
      expect(project.due).toBe("2027-01-04");
      expect(project.next).toBe("");
      await act(async () => {
        await reader.navigate(pageFor("#projects"));
      });
      expect(reader.snapshot().feed).toBeUndefined();
      expect(
        screen.getByRole("article", { name: project.alias }),
      ).toBeVisible();
      expect(screen.queryByText("下一步")).toBeNull();
      expect(
        document.querySelector('.pp-plan time[datetime="2027-01-04"]'),
      ).toBeVisible();
      api.projects.mockResolvedValueOnce(data.empty);
      await act(async () => {
        await reader.refresh();
      });
      expect(api.projects).toHaveBeenCalledTimes(2);
      expect(reader.snapshot().projects).toBe(data.empty);
      expect(screen.queryByRole("article")).toBeNull();
      expect(screen.getByText("暂无可查看的项目进度")).toBeVisible();
      expect(document.body).not.toHaveTextContent(project.alias);
    });

    it("uses the actual old feed without extending its fields when news is absent", async () => {
      const { reader, api } = await open("feed");
      expect(api.feed).toHaveBeenCalledOnce();
      expect(api.news).not.toHaveBeenCalled();
      expect(api.read).not.toHaveBeenCalled();
      expect(reader.snapshot().feed?.[0]).toBe(data.feed);
      expect(reader.snapshot().supportsNews).toBe(false);
      expect(document.querySelectorAll(".stream-title")).toHaveLength(
        data.feed.items.length,
      );
    });

    it("accepts the old paired status and reads the actual legacy projection without probing other operations", async () => {
      const { reader, api } = await open("legacy");
      expect(api.read).toHaveBeenCalledOnce();
      expect(api.feed).not.toHaveBeenCalled();
      expect(api.news).not.toHaveBeenCalled();
      expect(api.projects).not.toHaveBeenCalled();
      expect(reader.snapshot().legacyFallback).toBe(true);
      expect(reader.snapshot().data).toBe(data.legacyRead);
      expect(screen.getByText(/仍可浏览原有简报/)).toBeVisible();
    });
  },
);
