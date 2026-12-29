import { ReadError } from "./client";
import { type Card, type Project, library, read } from "./operations";

export type Filters = {
  q: string;
  source: Card["sources"][number]["source"] | "";
  project_id: string;
  category: Card["category"] | "";
  tag: string;
  favorite: boolean;
  missing: boolean;
  includeRecords?: boolean;
};
export const clearFilters: Filters = {
  q: "",
  source: "",
  project_id: "",
  category: "",
  tag: "",
  favorite: false,
  missing: false,
};
export const pageSize = 12;
export function answerGap(reason: string) {
  return reason === "ambiguous"
    ? { label: "回答待核", note: "同轮回答不一致，暂不能作为结论。" }
    : { label: "仅问题", note: "未收录可靠的对应回答，不能据此得出结论。" };
}
export function query(filters: Filters, offset = 0, limit = pageSize) {
  const search = new URLSearchParams();
  // The archive remains the original API. Only add the narrower view for
  // ordinary reading. Never forward client state as arbitrary query fields.
  const { includeRecords, ...fields } = filters;
  for (const [key, value] of Object.entries(fields)) if (value) search.set(key, String(value));
  if (!includeRecords) search.set("readable_only", "true");
  search.set("limit", String(limit));
  search.set("offset", String(offset));
  return "library?" + search;
}
export async function getPage(path: string, offset: number, s: AbortSignal) {
  const page = await read(path, library, s);
  if (page.offset !== offset) throw new ReadError("stale");
  return page;
}
export function namesFor(c: Card, projects: Project[]) {
  return projects.filter((p) => c.project_ids.includes(p.id)).map((p) => p.name);
}
export const accepted = ".pdf,.docx,.md,.markdown,.txt,.html,.htm,.csv";
export function fileProblem(file: Pick<File, "name" | "size">) {
  const name = file.name.normalize("NFC");
  if (!file.size) return "文件为空，请更换一份有文字的报告。";
  if (file.size > 5 * 1024 * 1024) return "单份报告不能超过 5 MiB，请先拆分或压缩。";
  if (
    [...name].length > 160 ||
    new TextEncoder().encode(name).length > 240 ||
    name.trim() !== name ||
    /^[.~$]/.test(name) ||
    /[\\/:*?"<>|%\p{Cc}\u202a-\u202e\u2066-\u2069]/u.test(name) ||
    name.includes("..") ||
    /\.(exe|sh|app|js|command|dmg|bat|scpt|env|key|pem)\./i.test(name)
  )
    return "请使用简短、没有路径或特殊符号的文件名。";
  if (!accepted.split(",").some((ext) => name.toLowerCase().endsWith(ext)))
    return "请选择 PDF、DOCX、Markdown、TXT、HTML 或 CSV。";
  return "";
}
export function asBase64(file: File, onBytes?: (count: number) => void) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onprogress = (e) => onBytes?.(e.loaded);
    reader.onload = () => {
      const value = typeof reader.result === "string" ? reader.result.split(",")[1] : "";
      if (!value) reject(new ReadError("empty", 422));
      else resolve(value);
    };
    reader.onabort = reader.onerror = () => reject(new ReadError("unreadable", 422));
    reader.readAsDataURL(file);
  });
}
export function parseTags(raw: string) {
  return [
    ...new Set(
      raw
        .split(/[,，]/)
        .map((t) => t.trim())
        .filter(Boolean),
    ),
  ];
}
