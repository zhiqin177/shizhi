export const labels = {
  today: "今日阅读",
  library: "知识库",
  projects: "在研项目",
  notes: "我的摘记",
  saved: "收藏",
  history: "阅读历史",
};
export type View = keyof typeof labels;
export const names: readonly View[] = [
  "today",
  "library",
  "projects",
  "notes",
  "saved",
  "history",
];

export const panels = {
  skills: "Skill 库",
  permissions: "权限管理",
  sources: "资料来源",
  models: "模型与服务",
  preferences: "个人偏好",
  appearance: "阅读排版",
  devices: "手机与设备",
};
export type Panel = keyof typeof panels;
export const route = (panel: Panel) => "/today?view=settings&panel=" + panel;

// Reading and source management intentionally use different endpoints.
// Never forward a query, text, or an external return target into the reader.
export function readerHref(view: View) {
  return view === "today" ? "/today" : "/today?view=" + view;
}
export const libraryReading = readerHref("library");
export const libraryManagement = "/library?manage=1";
export const projectManagement = "/projects?manage=1";
export const bookmarkManagement = "/bookmarks?manage=1";
export const intake = "/today?view=inbox";

export const landing = {
  library: "library",
  projects: "projects",
  bookmarks: "saved",
  sources: "sources",
  preferences: "preferences",
  devices: "devices",
  models: "models",
} as const;
export type Destination = keyof typeof landing;

// Old bookmarks and links without an explicit operation open the reading
// section. Only the existing, scoped tools consume filters or launch intents.
export function desktopDestination(
  page: Destination,
  query: Pick<URLSearchParams, "get" | "has">,
) {
  const manage = query.get("manage") === "1";
  switch (page) {
    case "sources":
    case "preferences":
      return { kind: "settings", panel: page } as const;
    case "devices":
      return { kind: manage ? "advanced" : "settings", panel: page } as const;
    case "models":
      return {
        kind: ["materials", "accounts", "history"].includes(
          query.get("tab") ?? "",
        )
          ? "advanced"
          : "settings",
        panel: page,
      } as const;
    case "library":
      if (
        manage ||
        query.get("action") === "import" ||
        ["source", "project", "category", "missing", "favorite"].some((k) =>
          query.has(k),
        )
      )
        return { kind: "management" } as const;
      break;
    case "projects":
      if (
        manage ||
        query.get("action") === "new" ||
        query.has("state") ||
        query.has("scope")
      )
        return { kind: "management" } as const;
      break;
    case "bookmarks":
      if (manage || query.get("tab") === "library")
        return { kind: "management" } as const;
  }
  return { kind: "reader", view: landing[page] } as const;
}

// Clearing a one-shot launch flag must not discard the form that just opened.
export function cleanLaunch(url: URL, action: "new" | "import" | "source") {
  url.searchParams.delete("action");
  if (action === "source") url.searchParams.delete("project");
  if (action === "new" || action === "import")
    url.searchParams.set("manage", "1");
  return url.pathname + url.search + url.hash;
}
export function workQuery(input: string) {
  const q = new URLSearchParams(input);
  const action = q.get("action");
  if (action === "new" || action === "import" || action === "source") {
    q.delete("action");
    if (action === "source") q.delete("project");
    else q.set("manage", "1");
  }
  return q.toString();
}

type Origin =
  | { keyword: string }
  | { id: string }
  | { report: string }
  | { entry: string; pane?: number };

// A direct link (or a previous record's stale context) must not pop an
// unrelated history entry. The journey owns exactly one detail navigation.
export function libraryReturn(path: string, pending?: Origin) {
  if (pending && !("keyword" in pending)) {
    if ("entry" in pending) {
      if (pending.pane !== undefined && path === "/library/" + pending.entry)
        return { href: intake, label: "收录与同步", restore: true };
    } else if ("report" in pending) {
      if (path === "/library/" + pending.report)
        return { href: "/news", label: "返回 AI 观察", restore: true };
    } else if (path === "/library/" + pending.id) {
      return { href: libraryManagement, label: "知识库管理", restore: true };
    }
  }
  return { href: libraryReading, label: labels.library, restore: false };
}
