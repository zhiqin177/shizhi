import type { Card, Project } from "./contracts";
import {
  activeProjects,
  highlights,
  type Dashboard,
  type View,
} from "./today";
import { kindNames, labels, originNames } from "./calendar";
import { answerGap, clearFilters, type Filters } from "./library";
import { questionHeading } from "./readable";

export type Match = { title: string; label: string; detail?: string } & (
  { entry: string } | { view: View } | { href: string }
);

export function libraryMatch(c: Card, recent = false, term = ""): Match {
  const source = c.sources[0]?.source;
  const label = [
    recent ? "新收录" : labels[c.category],
    source && originNames[source],
    c.missing && answerGap(c.missing).label,
  ]
    .filter(Boolean)
    .join(" · ");
  const title =
    c.category === "question" ? questionHeading(c.title, term) : c.title;
  return { title, label, entry: c.id, detail: c.excerpt };
}

export function localMatches(
  term: string,
  desk?: Dashboard,
  projects: Project[] = [],
) {
  const rows: Match[] = [];
  const key = term.toLocaleLowerCase().trim();
  for (const project of desk ? activeProjects(desk) : projects) {
    rows.push({
      label: project.name,
      title: project.next_step || "下一步待补充",
      detail: project.stage,
      ...(desk
        ? { view: `project:${project.id}` as const }
        : { href: "/projects/" + project.id }),
    });
  }
  for (const c of desk?.library.data?.items ?? [])
    rows.push(libraryMatch(c, true, key));
  if (desk)
    highlights(desk).forEach((a, i) =>
      rows.push({
        label: a.kind === "lead" ? kindNames.lead : "值得一读",
        title: a.title,
        detail: a.topic,
        view: `article:${i}`,
      }),
    );
  return rows.filter((r) =>
    [r.title, r.label, r.detail].some((v) =>
      v?.toLocaleLowerCase().includes(key),
    ),
  );
}
export function uniqueMatches(local: Match[], cards: Card[], term = "") {
  const seen = new Set(
    local.flatMap((row) => ("entry" in row ? [row.entry] : [])),
  );
  return [
    ...local,
    ...cards
      .filter((c) => !seen.has(c.id))
      .map((c) => libraryMatch(c, false, term)),
  ];
}

export const scopes = {
  all: "全部",
  review: "待核对",
  due: "到期与逾期",
};
export type Scope = keyof typeof scopes;
export function byScope<T extends Project>(items: T[], scope: Scope) {
  if (scope === "review") return items.filter((p) => p.pending > 0);
  if (scope === "due")
    return items.filter((p) => p.bucket === "overdue" || p.bucket === "today");
  return items;
}
export function pageOffset(value: string, size: number, total: number) {
  const n = Number(value);
  if (
    !/^\d+$/.test(value) ||
    !Number.isSafeInteger(n) ||
    n < 1 ||
    n > Math.ceil(total / size)
  )
    return null;
  return (n - 1) * size;
}
export function startingFilters(
  params: Pick<URLSearchParams, "get">,
  project: string,
): Filters {
  const source = params.get("source");
  const category = params.get("category");
  const missing = params.get("missing") === "1";
  return {
    ...clearFilters,
    project_id: project,
    source:
      source && Object.hasOwn(originNames, source)
        ? (source as Filters["source"])
        : "",
    favorite: params.get("favorite") === "1",
    missing,
    category: missing
      ? "question"
      : category && Object.hasOwn(labels, category)
        ? (category as Filters["category"])
        : "",
  };
}

export function filterTokens(filters: Filters, group: Project[]) {
  const tokens: { name: string; remove: Partial<Filters> }[] = [];
  if (filters.q)
    tokens.push({ name: "关键词 · " + filters.q, remove: { q: "" } });
  if (filters.project_id)
    tokens.push({
      name:
        group.find((p) => p.id === filters.project_id)?.name ?? "不可用项目",
      remove: { project_id: "" },
    });
  if (filters.category)
    tokens.push({
      name: labels[filters.category],
      remove: { category: "", missing: false },
    });
  if (filters.source)
    tokens.push({ name: originNames[filters.source], remove: { source: "" } });
  if (filters.tag)
    tokens.push({ name: "标签 · " + filters.tag, remove: { tag: "" } });
  if (filters.favorite)
    tokens.push({ name: "已收藏", remove: { favorite: false } });
  if (filters.includeRecords)
    tokens.push({ name: "含已过滤记录", remove: { includeRecords: false } });
  if (filters.missing)
    tokens.push({ name: "暂无可靠回答", remove: { missing: false } });
  return tokens;
}

// A query is literal text, even if it contains regex punctuation or HTML.
// Match against the original so case folding cannot change the returned offsets.
export function matchText(value: string, term: string, radius?: number) {
  const word = term.trim();
  if (!word) return null;
  const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = new RegExp(escaped, "iu").exec(value);
  if (!match) return null;
  const before = value.slice(0, match.index);
  const after = value.slice(match.index + match[0].length);
  return {
    start:
      radius !== undefined && before.length > radius
        ? "…" + Array.from(before).slice(-radius).join("")
        : before,
    hit: match[0],
    end:
      radius !== undefined && after.length > radius
        ? Array.from(after).slice(0, radius).join("") + "…"
        : after,
  };
}
