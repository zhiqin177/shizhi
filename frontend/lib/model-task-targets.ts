import type { z } from "zod";
import type { choice } from "./read-preferences";

export type ModelPreference = z.infer<typeof choice>;
type Option = ModelPreference["options"][number];

export const modelUsage: Record<ModelPreference["task"], string> = {
  text: "Skill 助写只使用你确认的类别和公开需求。「选择材料」仅用预置虚构样例检查摘要和发送范围。",
  vision:
    "在伴读中查看关联原图。选择原图回查时不识字，选择本机文字识别后可按需识字，图片不会外发。",
  retrieval:
    "在伴读或个人研究中查本机资料。结果不全时，只在本人资料范围内补查。可用时可选择本机语义补查，按中文句意比对候选原句。",
  rerank:
    "本机查证命中多条原句时，可按问题相关度排序。选择本机逐问补查不会把问题发给模型。本机语义重排只调整顺序，所有原句都会保留。",
};

export const manageModels = "/models?tab=accounts";
export const authorSkill =
  "/today?view=settings&panel=skills&action=skill-assist";

export function isSkillLaunch(query: Pick<URLSearchParams, "get" | "getAll">) {
  return (
    query.get("view") === "settings" &&
    query.get("panel") === "skills" &&
    query.get("action") === "skill-assist" &&
    ["view", "panel", "action"].every((key) => query.getAll(key).length === 1)
  );
}

// Consume only our temporary action. Leave filters, return path and hash intact.
export function afterSkillLaunch(url: URL) {
  if (url.pathname !== "/today" || !isSkillLaunch(url.searchParams))
    return null;
  const query = url.search
    .slice(1)
    .split("&")
    .filter((part) => !new URLSearchParams("&" + part).has("action"))
    .join("&");
  return url.pathname + "?" + query + url.hash;
}

// Selection and authorization stay server-owned. A missing API configuration
// is actionable here. Do not hide it with uninstalled model capabilities.
export function modelGroups(model: ModelPreference) {
  const visible: Option[] = [];
  const unavailable: Option[] = [];
  for (const item of model.options) {
    const visibleHere =
      item.selectable ||
      item.key === model.selected ||
      model.task === "text" ||
      item.key === "ocr";
    (visibleHere ? visible : unavailable).push(item);
  }
  return { visible, unavailable };
}
