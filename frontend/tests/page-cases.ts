import { readFileSync } from "node:fs";
import { join } from "node:path";

const root = process.env.SHIZHI_CASE_DIR;
export const hasCases = Boolean(root);

export function readCase(name: string): Record<string, unknown> {
  if (!root) throw new Error("Run scripts/check_page_contracts.py");
  return JSON.parse(readFileSync(join(root, name + ".json"), "utf-8"));
}
