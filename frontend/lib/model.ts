import { useEffect, useState } from "react";
import { ReadError } from "./client";
import { write, type Category, type Task, task } from "./operations";

export const providers = {
  local: "仅本机",
  chatgpt: "ChatGPT",
  deepseek: "DeepSeek",
  api: "自填 API",
};
export const categoryNames = {
  public: "公开资讯",
  research: "脱敏研究摘录",
  project: "脱敏项目摘要",
};
export const descriptions = {
  public: "标题、来源类型和必要的事实摘录",
  research: "去掉姓名与客户信息，只保留有回答的记录",
  project: "项目代号、阶段、相对期限与下一步",
};
export const categories = Object.keys(categoryNames) as Category[];
export function sameSet(a: Category[], b: Category[]) {
  return (
    a.length === b.length &&
    new Set(a).size === a.length &&
    a.every((k) => b.includes(k))
  );
}
// A rejected account preflight has no model turn. A transport error after a
// turn started must never get the same reassurance.
export function blockedBeforeSend(job: Task) {
  return (
    job.state === "fallback" &&
    !job.usage.attempted &&
    job.error?.code === "unverified" &&
    job.provider === "chatgpt"
  );
}
export const previewLifetime = 30 * 60 * 1000;

// Both callers are keyed by task ID. A waiting preview cannot be renewed in place.
export function useExpiredPreview(job?: Task) {
  const deadline =
    job?.state === "waiting" ? job.created_at + previewLifetime : null;
  const [expired, expire] = useState(
    () => deadline !== null && Date.now() >= deadline,
  );
  useEffect(() => {
    if (deadline === null || expired) return;
    const timer = setTimeout(
      () => expire(true),
      Math.max(0, deadline - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [deadline, expired]);
  return deadline !== null && (expired || job?.error?.code === "stale_preview");
}
export function serviceState(job: Task) {
  if (job.error?.code === "stale_preview") return "预览已失效";
  if (job.state === "done")
    return job.usage.structure === "omissions"
      ? "部分完成"
      : job.purpose === "connection"
        ? "连接成功"
        : "摘要完成";
  if (job.state === "fallback")
    return job.purpose === "connection" ? "连接未完成" : "保留本机摘录";
  return {
    queued: "已排队",
    running: "正在处理",
    waiting: job.can_confirm ? "待你确认" : "未发送",
    local: "本机摘录",
  }[job.state];
}
export function jobLabel(purpose: Task["purpose"], chosen: Category[]) {
  return purpose === "connection"
    ? "连接测试"
    : chosen.length
      ? chosen.map((c) => categoryNames[c]).join(" ")
      : "未选择材料";
}
export async function preview(
  provider: Task["provider"],
  chosen: Category[],
  purpose: Task["purpose"],
  preferenceVersion?: number,
) {
  const result = await write("jobs", task, "POST", {
    ...(preferenceVersion === undefined
      ? {}
      : { preference_version: preferenceVersion }),
    purpose,
    provider,
    categories: chosen,
    label: jobLabel(purpose, chosen),
  });
  if (
    result.provider !== provider ||
    result.purpose !== purpose ||
    !sameSet(result.categories, chosen) ||
    !["waiting", "local", "fallback"].includes(result.state) ||
    result.usage.attempted
  )
    throw new ReadError("stale");
  return result;
}
export const failureReasons: Record<string, string> = {
  stale_preview: "预览已到期，或配置已经变化。请重新选择目标和材料。",
  interrupted: "服务中断，未自动重复提交。请核对上次用量。",
  check_required: "请在账号与接口中核实登录和可用额度，然后重新预览。",
  api_disabled: "自填 API 尚未启用。请先保存并启用配置。",
  changed: "服务配置已改变，请重新预览。",
  unverified: "无法核实本机账号或额度，请重新检查。",
  unavailable: "未找到对应服务。",
  auth: "模型服务拒绝验证，请核对配置。",
  limit: "额度不足或受到限流。没有自动切换服务。",
  upstream: "服务未能完成请求，请核对服务状态和用量。",
  unreachable: "无法建立安全连接，请检查地址和网络。",
  timeout: "响应超时，没有自动重发。请先核对本次用量。",
  unsafe_address: "地址未通过安全检查，没有发送材料。",
  invalid_response: "结构或引用无效，已拒绝该结果。",
  forbidden_action: "检测到工具动作，已拒绝该结果。",
  internal: "模型初始化或处理失败。",
};
export function readableError(code: string) {
  return Object.hasOwn(failureReasons, code)
    ? failureReasons[code]
    : "当前任务无法继续，请核对目标和材料。";
}
