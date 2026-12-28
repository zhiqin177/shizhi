import { describe, expect, it } from "vitest";
import { projectsSchema, type ProgressCard } from "@/phone/progress/contract";

const card: ProgressCard = {
  alias: "示例别名",
  stage: "",
  latest: "已核对摘要",
  next: "",
  due: "",
  updated: "",
  history: [],
};
const page = (items: unknown[]) => ({
  schema_version: "phone.projects.v1",
  items,
});

describe("手机项目仅接收当前设备获准的字段", () => {
  it("accepts the exact 20-card, 5-event Unicode limit without counting surrogate pairs twice", () => {
    const c = "𠀀";
    const items = Array.from({ length: 20 }, (_, n) => ({
      alias: c.repeat(30) + String(n).padStart(2, "0"),
      latest: c.repeat(140),
      stage: c.repeat(24),
      next: c.repeat(120),
      updated: "2026-12-26T16:40",
      due: "2028-02-29",
      history: Array.from({ length: 5 }, () => ["12 月 26 日", c.repeat(64)]),
    }));
    expect(projectsSchema.parse(page(items))).toEqual(page(items));
    expect(projectsSchema.safeParse(page([...items, card])).success).toBe(
      false,
    );
  });

  it.each(["2月29日", "02 月 09 日", "2024-02-29"])(
    "preserves the approved date %s",
    (day) => {
      const input = page([{ ...card, history: [[day, "已完成核对"]] }]);
      expect(projectsSchema.parse(input)).toEqual(input);
    },
  );

  it.each([
    { items: [card] },
    { ...page([card]), schema_version: "phone.progress.v1" },
    { ...page([card]), schema_version: "phone.projects.v2" },
    { ...page([card]), version: 2 },
    page([card, { ...card, latest: "另一项" }]),
    page([
      { name: "请勿展示原名", stage: "已确认", next_step: "准备", due: null },
    ]),
    page([{ ...card, source_id: "原件" }]),
    page([{ ...card, next: undefined }]),
    page([{ ...card, history: null }]),
    page([{ ...card, glyph: "external" }]),
    page([{ ...card, alias: " " }]),
    page([{ ...card, latest: "" }]),
    page([{ ...card, alias: "𠀀".repeat(33) }]),
    page([{ ...card, stage: "测".repeat(25) }]),
    page([{ ...card, latest: "测".repeat(141) }]),
    page([{ ...card, next: "测".repeat(121) }]),
    page([{ ...card, due: "2026-02-29" }]),
    page([{ ...card, due: "0000-01-01" }]),
    page([{ ...card, updated: "2026-12-01T24:00" }]),
    page([{ ...card, updated: "2026-12-01T00:00Z" }]),
    page([{ ...card, updated: "2026-12-01T01:30:00" }]),
    page([{ ...card, history: [["2026-09-31", "日期错误"]] }]),
    page([{ ...card, history: [["2月30日", "日期错误"]] }]),
    page([{ ...card, history: [["2月1日", ""]] }]),
    page([{ ...card, history: [["2月1日", "测".repeat(65)]] }]),
    page([{ ...card, history: [["2月1日", "记录", "多余字段"]] }]),
    page([
      { ...card, history: Array.from({ length: 6 }, () => ["2月1日", "记录"]) },
    ]),
  ])("rejects a mismatched or malformed payload #%#", (value) => {
    expect(projectsSchema.safeParse(value).success).toBe(false);
  });
});
