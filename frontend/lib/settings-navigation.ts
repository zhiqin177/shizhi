import { panels, type Panel } from "./reading-navigation";

export const outline = [
  "sources",
  "appearance",
  "preferences",
  "skills",
  "models",
  "permissions",
  "devices",
] as const satisfies readonly Panel[];
export const configure = { api: "API 配置", model: "模型配置" };
export type Destination = Panel | keyof typeof configure;
export const titles = { ...panels, ...configure };
const keywords: Record<Destination, string> = {
  sources:
    "收录 应用识别 本机文件 工作区 研究问答 每日资讯 在研项目 同步时间 自动导入",
  appearance: "字体 字号 行距 颜色 纸色 排版 试读",
  preferences: "阅读历史 资料缺失提醒 推荐 主题 到期 临期",
  skills: "技能 研究 自定义 指令 辅助编写",
  models: "账号 任务 语音输入 转写 千问 朗读 语速",
  api: "接口 密钥 密码 地址 服务商 OpenAI 中转 API Key Base URL",
  model: "对话 问答 轻量 生成 图片 文本 识字 图像 OCR 检索 证据重排 偏好 本机",
  permissions: "应用发现 扫描 按量调用 麦克风 费用 发送 伴读 写回项目进度 工具",
  devices: "手机 可见范围 摘要 配对 撤销 授权",
};
const links: Destination[] = [
  "sources",
  "appearance",
  "preferences",
  "skills",
  "models",
  "api",
  "model",
  "permissions",
  "devices",
];
export function settingsMatches(text: string) {
  const terms = text.normalize("NFKC").trim().toLowerCase().split(/\s+/u);
  return links.filter((id) => {
    const description = (titles[id] + " " + keywords[id]).toLowerCase();
    return terms.every((part) => description.includes(part));
  });
}

// Sections can change height after a receipt or a later asynchronous read.
// Work from their current bounds rather than assumed row counts.
export function visiblePanel(
  rows: { key: Panel; top: number }[],
  bottom: boolean,
): Panel {
  if (!rows.length) return "sources";
  if (bottom) return rows[rows.length - 1].key;
  return rows.reduce(
    (match, item) => (item.top <= 82 ? item.key : match),
    rows[0].key,
  );
}
