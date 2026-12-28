import { expect, it } from "vitest";
import {
  excerptText,
  readableExcerpt,
  readableTitle,
  readingTags,
} from "@/lib/readable";

it.each([
  ["# **研究记录**", "研究记录"],
  ["##报告标记", "报告标记"],
  ["## 涂层 1.2 ###", "涂层 1.2"],
  ["#### 织物耐用性\n> 仅作室内观察", "织物耐用性"],
  ["[谈谈雨季](https://fixture.example/a_(test))", "谈谈雨季"],
  ["[粗陶](../pots.md) 和 [细瓷](https://fixture.example/a)", "粗陶 和 细瓷"],
  ["[已读取的文字](https://fixture.example/route…", "已读取的文字"],
  ["见[样本](https://example.com/unfinished，如何复测？", "见样本，如何复测？"],
  ["![示意图](https://fixture.example/tracker)", "示意图"],
  [
    "**注意**：~~已开放~~ 仍在等待确认",
    "注意：（已划去：已开放） 仍在等待确认",
  ],
  [
    "保留 C# 语言、snake_case、a|b 和 2 * 3",
    "保留 C# 语言、snake_case、a|b 和 2 * 3",
  ],
  ["[RFC 9457] API 版本 3.10", "[RFC 9457] API 版本 3.10"],
  ["成本 = 收入 - 退款", "成本 = 收入 - 退款"],
  ["A|B|C 与 2**3", "A|B|C 与 2**3"],
  ["示意图 > 5 和 - 3 °C", "示意图 > 5 和 - 3 °C"],
])("retains visible content in %s", (raw, expected) => {
  expect(readableTitle(raw)).toBe(expected);
});

it("turns a flattened table into a legible ordered excerpt without interpreting column values", () => {
  const folded =
    "## 观测记录 | 位置 | 数值 | | :--- | ---: | | [东侧](https://fixture.example/east) | 10 | | 西侧 | 20 |";
  expect(readableTitle(folded)).toBe("观测记录");
  expect(readableExcerpt(folded)).toBe(
    "观测记录；位置 · 数值；东侧 · 10；西侧 · 20",
  );
  expect(
    readableExcerpt(
      "| 截断 | 片段 | | --- | :--- | | [只剩文字](https://a.example/u…",
    ),
  ).toBe("截断 · 片段；只剩文字");
});

it("does not render a broken URL when a result starts in the middle of a destination", () => {
  expect(readableExcerpt("…report.example/path?tab=3) 甲组 / 乙组")).toBe(
    "… 甲组 / 乙组",
  );
  expect(readableExcerpt("…/index?part=678) 青石桥")).toBe("… 青石桥");
  expect(readableExcerpt("参考 https://q.example/ab…")).toBe("参考 链接");
  expect(readableExcerpt("[节选内容…")).toBe("节选内容…");
  expect(readableExcerpt("[测试](https://fixture.example/ab… 真实结论")).toBe(
    "测试 真实结论",
  );
});

it("keeps compact labels even when the only title is a URL", () => {
  expect(readableTitle("https://fixture.example/folio", "### 噪声记录")).toBe(
    "噪声记录",
  );
  expect(readableTitle("", "")).toBe("未命名资料");
  expect(readableTitle("|-----|------|", "### 调研示例")).toBe("调研示例");
});

it("hides markup-only automatic tags without editing saved tags or losing real terms", () => {
  const saved = Object.freeze([
    "##",
    "C#",
    "###",
    "C++",
    "#音频",
    "F#",
    "|---|",
    "AI",
  ]);
  expect(readingTags(saved)).toEqual(["C#", "C++", "#音频", "F#", "AI"]);
  expect(saved[0]).toBe("##");
});

it("retains a search hit outside the header of a flattened table-only question", () => {
  const text = "| 设备 | 延迟 | | --- | --- | | 甲 | TTS Flash | 如何复测？";
  expect(readableTitle(text, "", "tts flash")).toContain("TTS Flash");
});

it("keeps the original case and never splits an astral character when shortening around the search hit", () => {
  const long = "🌿".repeat(156) + "Vela 3.0" + "静音测试".repeat(65);
  for (const [format, max] of [
    [(v: string) => readableTitle(v, "", "vela 3.0"), 48],
    [(v: string) => readableExcerpt(v, "vela 3.0"), 128],
  ] as const) {
    const text = format(long);
    expect(Array.from(text).length).toBeLessThanOrEqual(max);
    expect(text).toContain("Vela 3.0");
    expect(text).not.toMatch(/[\ud800-\udfff]/u);
  }
  expect(excerptText(long)).toBe(long);
  expect(readableTitle(long)).toMatch(/…$/);
});
