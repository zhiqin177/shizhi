import { describe, expect, it } from "vitest";
import { cardSchema, jobSchema, projectSchema, readingSchema } from "@/lib/contracts";
import {
  activeProjects,
  dateLabel,
  dueText,
  highlights,
  hm,
  intro,
  iso,
  issueTitle,
  jobState,
  parseView,
  stamp,
} from "@/lib/today";
import { card, desk, issue, job, last, live, noon, project } from "./samples";

describe("runtime contracts", () => {
  it("drops unrelated fields at the response boundary", () => {
    expect(cardSchema.parse({ ...card, extra: "discard" })).toEqual(card);
  });
  it("rejects unknown record categories and invalid dates", () => {
    expect(cardSchema.safeParse({ ...card, category: "new" }).success).toBe(false);
    expect(projectSchema.safeParse({ ...project, due: "2026-02-29" }).success).toBe(false);
    expect(readingSchema.safeParse({ ...issue, next_at: Infinity }).success).toBe(false);
  });
  it.each([
    { state: "unexpected" },
    { summary: null },
    { usage: { structure: "unchecked" } },
    { usage: { structure: "invalid" } },
    { materials: [] },
    { summary: { items: [{ text: "no ref", refs: [] }] } },
  ])("rejects inconsistent jobs %j", (patch) => {
    expect(jobSchema.safeParse({ ...job, ...patch }).success).toBe(false);
  });
  it("distinguishes incomplete coverage, local text and a real summary", () => {
    expect(jobState(jobSchema.parse(job))).toBe("模型摘要");
    expect(jobState({ ...job, usage: { structure: "omissions" } })).toBe("部分完成");
    expect(jobState({ ...job, state: "local" })).toBe("本机摘录");
    expect(jobState({ ...job, state: "waiting" })).toBe("未发送");
    expect(jobState({ ...job, state: "waiting", error: { code: "stale_preview" } })).toBe("预览已失效");
    expect(jobState({ ...job, state: "fallback", error: { code: "interrupted" } })).toContain("中断");
    expect(jobState({ ...job, state: "queued" })).toBe("已排队");
    expect(jobState({ ...job, state: "running" })).toBe("正在整理");
  });
});
describe("Shanghai reading conventions", () => {
  it("uses Shanghai, including the first second after midnight", () => {
    const start = Date.parse("2026-12-31T16:00:00Z");
    expect(iso(start)).toBe("2027-01-01");
    expect(hm(start)).toBe("00:00");
    expect(stamp(start, "2026-12-31")).toContain("2027 年");
    expect(stamp(start - 1, "2026-12-31")).toBe("23:59");
    expect(dateLabel("2026-12-23")).toBe("12 月 23 日，星期三");
    expect(issueTitle(last)).toBe("拾知午报");
    expect(issueTitle({ ...last, kind: "evening" })).toBe("拾知晚报");
  });
  it("keeps confirmed dates and excludes unrelated projects", () => {
    const result = activeProjects({
      ...desk,
      projects: {
        data: {
          today: "2026-12-23",
          projects: [
            project,
            { ...project, state: "paused" },
            { ...project, state: "candidate" },
            { ...project, state: "completed" },
          ],
        },
      },
    });
    expect(result).toEqual([project]);
    expect(dueText(project, "2026-12-23")).toBe("12 月 25 日");
    expect(dueText({ ...project, due: null, bucket: "undated" }, "2026-12-23")).toBe("待补充");
    expect(dueText({ ...project, bucket: "overdue" }, "2027-01-01")).toContain("已逾期 · 2026 年");
    expect(intro([project], noon).hint).toContain("等你核对");
  });
  it("counts due dates without implying unscheduled work is due", () => {
    expect(intro([], noon).title).toContain("欢迎回到拾知");
    expect(intro([project], noon).title).not.toContain("到期");
    expect(intro([{ ...project, bucket: "overdue" }], noon).title).toContain("已逾期");
    expect(intro([{ ...project, bucket: "today" }], noon).title).toContain("今天有 1 项到期");
  });
  it("ignores withdrawn and corrected items and prioritises independent evidence", () => {
    const base = issue.news[0];
    const practice = { ...base, kind: "practice" as const, title: "方法" };
    const picked = highlights({
      ...desk,
      live: {
        data: {
          ...live,
          news: [
            { ...base, state: "withdrawn" },
            { ...base, state: "corrected" },
            practice,
            { ...base, kind: "feedback" },
          ],
        },
      },
    });
    expect(picked).toEqual([base, practice]);
  });
  it.each([
    "?view=find",
    "?view=menu",
    "?view=article:2",
    "?view=entry:private",
    "?view=project:../../",
    "?text=RAG",
    "?view=job%0A",
  ])("ignores sensitive or invalid views %s", (suffix) => {
    expect(parseView(suffix)).toBeNull();
  });
  it("restores safe detail locations", () => {
    expect(parseView("?view=entry%3A" + card.id)).toBe("entry:" + card.id);
    expect(parseView("?view=brief")).toBe("brief");
  });
});
