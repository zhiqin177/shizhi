// @vitest-environment node
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MainNav, More } from "@/components/daily-reading/navigation";
import { describe, expect, it } from "vitest";
import {
  labels,
  desktopDestination,
  cleanLaunch,
  workQuery,
  libraryManagement,
  libraryReading,
  libraryReturn,
  names,
  readerHref,
  route,
} from "@/lib/reading-navigation";
import { startingFilters } from "@/lib/interaction";

describe("desktop reader and full-record management", () => {
  it("directs each ordinary section to the reader, with a distinct management endpoint", () => {
    expect(names).toEqual(Object.keys(labels));
    expect(names.map(readerHref)).toEqual([
      "/today",
      "/today?view=library",
      "/today?view=projects",
      "/today?view=notes",
      "/today?view=saved",
      "/today?view=history",
    ]);
    expect(libraryReading).toBe("/today?view=library");
    expect(libraryManagement).toBe("/library?manage=1");
    expect(route("skills")).toBe("/today?view=settings&panel=skills");
  });

  it("preserves scoped catalogue filters without copying them to the reader URL", () => {
    const id = "c".repeat(32);
    const source = new URLSearchParams("source=reports&favorite=1&missing=1");
    expect(startingFilters(source, id)).toMatchObject({
      project_id: id,
      source: "reports",
      favorite: true,
      missing: true,
      category: "question",
    });
    expect(libraryReading).not.toContain(id);
  });

  const item = "a".repeat(32);
  const path = "/library/" + item;
  it("returns to the matching filtered catalogue rather than losing the query", () => {
    expect(libraryReturn(path, { id: item })).toMatchObject({
      restore: true,
      href: "/library?manage=1",
    });
  });
  it("keeps the source popup and news report history when they match", () => {
    expect(libraryReturn(path, { entry: item, pane: 0 })).toMatchObject({
      restore: true,
      href: "/today?view=inbox",
    });
    expect(libraryReturn(path, { report: item })).toMatchObject({
      restore: true,
      href: "/news",
    });
  });
  it.each([
    undefined,
    { keyword: "private" },
    { entry: item },
    { entry: "other", pane: 1 },
    { id: "other" },
    { report: "other" },
  ])("never follows a stale or unrelated history entry (%#)", (origin) => {
    expect(libraryReturn(path, origin)).toEqual({
      restore: false,
      href: "/today?view=library",
      label: "知识库",
    });
  });
});

describe("shared navigation destinations", () => {
  it("links back to the reader from management, keeping management explicit in tools", () => {
    const links = renderToStaticMarkup(
      createElement(MainNav, { current: "library", tools: () => {} }),
    );
    expect(links).toContain('href="/today?view=library"');
    expect(links).toContain('aria-current="page"');
    expect(links).not.toContain('href="/library"');
    expect(links).not.toContain("我的工作台");
    const tools = renderToStaticMarkup(createElement(More));
    expect(tools).not.toContain('href="/library"');
    expect(tools).toContain('href="/library?manage=1"');
    expect(tools).toContain('href="/today?view=inbox"');
    expect(tools).not.toContain("desk=1");
    for (const panel of ["sources", "preferences", "devices", "models"]) {
      expect(tools).toContain("/today?view=settings&amp;panel=" + panel);
    }
    expect(tools).toContain("知识库管理");
    expect(tools).not.toContain('href="/briefs"');
    expect(
      renderToStaticMarkup(createElement(More, { inDesk: true })),
    ).not.toContain("desk=1");
  });
});

describe("desktop bookmarks and operation links", () => {
  it.each([
    ["library", "library"],
    ["projects", "projects"],
    ["bookmarks", "saved"],
  ] as const)(
    "%s defaults to reading and requires an explicit management intent",
    (key, view) => {
      expect(desktopDestination(key, new URLSearchParams())).toEqual({
        kind: "reader",
        view,
      });
      expect(
        desktopDestination(
          key,
          new URLSearchParams("desk=1&return=https://invalid.example"),
        ),
      ).toEqual({ kind: "reader", view });
      expect(
        desktopDestination(key, new URLSearchParams("manage=1")).kind,
      ).toBe("management");
    },
  );
  it.each(["preferences", "devices", "models", "sources"] as const)(
    "reuses the settings section for %s",
    (panel) => {
      expect(desktopDestination(panel, new URLSearchParams())).toEqual({
        kind: "settings",
        panel,
      });
    },
  );
  it.each([
    ["devices", "manage=1"],
    ["models", "tab=materials"],
    ["models", "tab=accounts"],
    ["models", "tab=history"],
  ] as const)(
    "retains the restricted %s tool in settings for %s",
    (panel, q) => {
      expect(desktopDestination(panel, new URLSearchParams(q))).toEqual({
        kind: "advanced",
        panel,
      });
    },
  );
  it.each([
    ["library", "source=reports"],
    ["library", "category=competitor"],
    ["library", "project=" + "a".repeat(32)],
    ["library", "missing=1"],
    ["library", "favorite=1"],
    ["projects", "scope=review"],
    ["projects", "state=candidate"],
    ["bookmarks", "tab=library"],
  ] as const)("retains %s filters %s", (page, q) => {
    expect(desktopDestination(page, new URLSearchParams(q)).kind).toBe(
      "management",
    );
  });
  it.each([
    ["library", "import"],
    ["projects", "new"],
    ["sources", "source"],
  ] as const)(
    "removing the one-use %s action does not replace the active form",
    (page, action) => {
      const url = new URL(
        "http://localhost/" +
          page +
          "?action=" +
          action +
          (action === "source" ? "&project=" + "c".repeat(32) : ""),
      );
      const before = workQuery(url.search);
      const kind = desktopDestination(page, url.searchParams).kind;
      const cleaned = cleanLaunch(url, action);
      expect(cleaned).not.toContain("action=");
      expect(cleaned).not.toContain("project=");
      expect(workQuery(url.search)).toEqual(before);
      expect(desktopDestination(page, url.searchParams).kind).toBe(kind);
    },
  );
});
