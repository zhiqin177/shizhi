// These four lists are shared by the reader and Settings. Only closed choices
// can reach a CSS selector or the service.
export const faces = [
  { key: "serif", label: "宋体" },
  { key: "sans", label: "黑体" },
  { key: "kai", label: "文楷" },
  { key: "song_medium", label: "中宋" },
  { key: "sans_medium", label: "中黑" },
] as const;
export const papers = [
  { key: "white", label: "素白" },
  { key: "warm", label: "暖纸" },
  { key: "gray", label: "米灰" },
  { key: "sage", label: "豆绿" },
  { key: "mist", label: "雾蓝" },
  { key: "night", label: "夜灰" },
  { key: "dark", label: "深色" },
] as const;
export const leading = [
  { key: 30, label: "紧凑行距" },
  { key: 32, label: "偏紧行距" },
  { key: 34, label: "标准行距" },
  { key: 37, label: "宽松行距" },
  { key: 40, label: "舒展行距" },
] as const;
export const sizes = Array.from({ length: 8 }, (_, i) => ({
  key: i + 16,
  label: String(i + 16),
}));
export function darkPaper(key: string) {
  return key === "night" || key === "dark";
}
