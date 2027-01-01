import type { HubTask, ModelHub, Purpose, Selection } from "@/lib/model-hub";
import { serviceName } from "@/lib/model-hub";
import { shortModel } from "@/lib/settings-connection";

export const taskCopy: Record<
  Purpose,
  { label: string; detail: string; sample: string }
> = {
  chat: {
    label: "对话问答",
    detail: "伴读中的提问与回答",
    sample: "发送一条测试短句，核对文字回答。",
  },
  text: {
    label: "轻量生成",
    detail: "Skill 助写、项目简介等",
    sample: "发送一条测试短句，核对文字结果。",
  },
  vision: {
    label: "图像阅读",
    detail: "仅读取本次选中的公开图片",
    sample: "发送专用测试图片，核对图像识别结果。",
  },
  retrieval: {
    label: "资料检索",
    detail: "按语义查找公开材料中的相关节选",
    sample: "使用测试文字，核对检索向量。",
  },
  rerank: {
    label: "证据重排",
    detail: "排列本次选中的公开证据",
    sample: "使用测试问题和片段，核对排序结果。",
  },
  voice_input: {
    label: "语音输入",
    detail: "把录音转换为可编辑的文字",
    sample: "发送一段合成短句，核对转写结果。不会打开麦克风。",
  },
  voice_output: {
    label: "语音朗读",
    detail: "朗读文章与回答",
    sample: "发送一条测试短句，核对返回的语音。",
  },
};

export function titleFor(
  hub: ModelHub,
  task: HubTask,
  choice: Selection = task,
) {
  return choice.service === "local"
    ? (task.local_options.find((o) => o.id === choice.model)?.label ?? "待核对")
    : shortModel(choice.model) + " / " + serviceName(hub, choice.service);
}

export const stateLabel = {
  verified: "可用",
  denied: "未开通",
  pending: "待验证",
  unavailable: "暂不支持",
};
