import type { Card, Issue } from "./contracts";
export const labels: Record<Card["category"], string> = {
  question: "研究问答",
  report: "报告",
  competitor: "竞品分析",
  investigation: "项目调研",
};
export const originNames: Record<Card["sources"][number]["source"], string> = {
  orca: "Orca",
  grok: "Grok Bot",
  reports: "报告收件箱",
  grok_daily: "Grok Bot 日报",
  manual: "手动导入",
  codex: "Codex",
  claude: "Claude Code",
  deepseek: "DeepSeek Harness",
  workbuddy: "WorkBuddy",
  qwen: "千问工作台",
  gemini: "Gemini CLI",
  ai: "AI 导出记录",
};
export const fieldNames: Record<string, string> = {
  stage: "阶段",
  next_step: "下一步",
  due: "截止日",
  risk: "风险",
};
export const kindNames = {
  announcement: "官方发布",
  benchmark: "独立评测",
  feedback: "个人反馈",
  practice: "产品方法",
  lead: "待核线索",
};
const format = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", ...options });
const clock = format({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const calendar = format({ year: "numeric", month: "2-digit", day: "2-digit" });
const weekday = format({ weekday: "long" });
export function hm(time: number) {
  return clock.format(time);
}
export function iso(time: number) {
  return calendar.format(time).replaceAll("/", "-");
}
export function shortDay(day: string, full = false) {
  const [year, month, number] = day.split("-").map(Number);
  return (full ? year + " 年 " : "") + month + " 月 " + number + " 日";
}
export function dateLabel(day: string) {
  return (
    shortDay(day) + "，" + weekday.format(new Date(day + "T12:00:00+08:00"))
  );
}
export function stamp(time: number, today?: string) {
  const d = iso(time);
  return (
    (d === today
      ? ""
      : shortDay(d, !today || today.slice(0, 4) !== d.slice(0, 4)) + " ") +
    hm(time)
  );
}
export function issueTitle(issue: Issue) {
  return issue.kind === "noon" ? "拾知午报" : "拾知晚报";
}
