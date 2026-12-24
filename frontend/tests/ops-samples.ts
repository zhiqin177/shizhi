import type { ProjectDetail, Settings, Task } from "@/lib/operations";
import { noon, project } from "./samples";

export const plan: ProjectDetail = {
  ...project,
  version: 4,
  linked: 1,
  created_at: noon,
  provenance: { due: [{ kind: "manual", observed_at: noon, label: "本人确认", source_id: null }] },
  changes: [
    {
      id: "a".repeat(32),
      project_id: project.id,
      state: "pending",
      version: 2,
      effective_at: noon,
      fields: { due: "2026-12-27" },
      evidence: [
        { label: "建议", observed_at: noon, source_id: "b".repeat(32), kind: "progress_file" },
      ],
    },
  ],
  events: [],
};
export const cfg: Settings = {
  revision: "v7",
  model: "model-sample",
  base_url: "https://sample.example.com/v1",
  has_key: true,
  enabled: true,
  metered_allowed: false,
  chatgpt_model: "subscription",
  deepseek_model: "metered",
};
export function previewTask(): Task {
  return {
    id: "d".repeat(32),
    provider: "chatgpt",
    model: "subscription",
    state: "waiting",
    purpose: "summary",
    target: "ChatGPT · Codex",
    can_confirm: true,
    revision: "current",
    created_at: Date.now(),
    label: "脱敏项目摘要",
    categories: ["project"],
    skipped: ["P3 暂缓"],
    materials: [{ ref: "P1", category: "project", text: "项目 P1 正在核实。" }],
    local: [{ text: "项目 P1 正在核实。", refs: ["P1"] }],
    summary: null,
    error: null,
    usage: {
      attempted: false,
      structure: "unchecked",
      input_tokens: null,
      output_tokens: null,
      retries: 0,
      warnings: 0,
      request_id: null,
      elapsed_ms: 0,
      first_ms: null,
    },
  };
}
