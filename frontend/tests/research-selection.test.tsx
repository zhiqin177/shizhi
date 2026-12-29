import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ResearchGap, Row } from "@/components/daily-reading/feed";
import { allowed } from "@/lib/gateway";
import {
  filterTokens,
  libraryMatch,
  localMatches,
  uniqueMatches,
} from "@/lib/interaction";
import { card as sampleCard, desk } from "./samples";
import { clearFilters, query } from "@/lib/library";
import { managementAllowed } from "@/lib/management";
import { questionHeading } from "@/lib/readable";
import type { Story } from "@/lib/reader-data";

const title = "我想请教一下，为什么重试会重复投递？";
const summary = "没有核对幂等键时，同一条消息可能被执行两次。";
const id = "d".repeat(32);
const story: Story = {
  key: "entry:" + id,
  id,
  title,
  section: "research",
  version: 1,
  source: "orca",
  summary,
  summary_kind: "excerpt",
  missing: "",
  risk: "",
  topic: "",
  favorite: false,
  corrected: false,
  tags: [],
  day: "2031-04-16",
  day_end: true,
  today_end: true,
  time_info: {
    basis: "record",
    precision: "minute",
    datetime: null,
    label: "4 月 16 日 09:18",
  },
};

function card(patch: Partial<Story> = {}) {
  const item = { ...story, ...patch };
  return renderToStaticMarkup(
    <Row
      item={item}
      target={{
        link: item,
        scope: { section: "research", q: "" },
        anchor: item.key,
      }}
      open={() => {}}
    />,
  );
}

describe("research list projections", () => {
  it("keeps the topic and an attributed answer on the card without rewriting the original", () => {
    const html = card();
    for (const value of [
      "为什么重试会重复投递？",
      "回答摘录",
      summary,
      "Orca",
      "4 月 16 日 09:18",
    ])
      expect(html).toContain(value);
    expect(html).not.toContain("我想请教");
    expect(story.title).toBe(title);
    expect(card({ summary_kind: "ai" })).toContain("AI 总结");
    expect(card({ section: "tech" })).toContain(title);
    expect(card({ section: "tech" })).not.toContain("回答摘录");
  });

  it.each([
    ["ambiguous", "回答待核"],
    ["no_answer", "原回答待补充"],
    ["incomplete", "原回答待补充"],
  ])("never fills a %s gap with a stale excerpt", (reason, label) => {
    const html = card({ missing: reason, summary_kind: "missing" });
    expect(html).toContain(label);
    expect(html).not.toContain(summary);
    expect(html).not.toContain("回答摘录");
    expect(html).toContain("Orca");
    expect(renderToStaticMarkup(<ResearchGap reason={reason} />)).toContain(
      label,
    );
  });

  it("preserves an explicit search hit, negation and meaningful follow-ups", () => {
    expect(questionHeading(title, "请教")).toBe(title);
    expect(questionHeading("请问，哪些模型不支持离线推理？")).toBe(
      "哪些模型不支持离线推理？",
    );
    for (const q of [
      "那多副本呢？",
      ":has() 选择器适合哪些场景？",
      "为什么不能确认？",
      "请问？",
      "我想问卷调查中的偏差如何控制？",
    ])
      expect(questionHeading(q)).toBe(q);
  });

  it("defaults to the filtered read route and can explicitly recover the archive", () => {
    const input = {
      ...clearFilters,
      category: "question" as const,
      q: "键&readable_only=false",
      missing: true,
    };
    const curated = new URLSearchParams(query(input, 12).split("?")[1]);
    expect(curated.getAll("readable_only")).toEqual(["true"]);
    expect(curated.get("q")).toBe(input.q);
    expect(managementAllowed("library", "GET", curated)).toBe(true);
    expect(managementAllowed("library", "POST", curated)).toBe(false);
    curated.append("readable_only", "true");
    expect(managementAllowed("library", "GET", curated)).toBe(false);
    expect(
      managementAllowed(
        "library",
        "GET",
        new URLSearchParams("readable_only=false"),
      ),
    ).toBe(false);
    const raw = { ...input, includeRecords: true };
    const archive = new URLSearchParams(query(raw, 12).split("?")[1]);
    expect(archive.has("readable_only")).toBe(false);
    expect(archive.has("includeRecords")).toBe(false);
    expect(archive.get("missing")).toBe("true");
    expect(archive.get("offset")).toBe("12");
    expect(managementAllowed("library", "GET", archive)).toBe(true);
    expect(
      filterTokens(raw, []).find((t) => t.name === "含已过滤记录")?.remove,
    ).toEqual({ includeRecords: false });
  });
});

it("uses a single narrowing flag for recent library records without allowing new writes", () => {
  const path = "/api/v1/library";
  const search = new URLSearchParams("limit=12&readable_only=true");
  expect(allowed(path, "GET", search)).toBe(true);
  expect(allowed(path, "GET", new URLSearchParams("limit=12"))).toBe(true);
  expect(allowed(path, "POST", search)).toBe(false);
  expect(allowed("/api/v1/jobs", "GET", search)).toBe(false);
  for (const v of ["false", "1", "", "true&readable_only=true"])
    expect(
      allowed(path, "GET", new URLSearchParams("readable_only=" + v)),
    ).toBe(false);
});

it.each(["一下，", "，", "请问，", "好的，那", "请问一下，"])(
  "removes only a detached question lead %s from cards and quick search",
  (intro) => {
    const heading = "语音转写有什么限制？";
    const v = intro + heading;
    const label = intro === "好的，那" ? "那" + heading : heading;
    const entry = { ...sampleCard, category: "question" as const, title: v };
    expect(card({ title: v })).toContain("<h2>" + label + "</h2>");
    expect(libraryMatch(entry).title).toBe(label);
    expect(uniqueMatches([], [entry])[0].title).toBe(label);
    const current = {
      ...desk,
      library: { data: { items: [entry], total: 1 } },
    };
    expect(localMatches("限制", current).find((r) => "entry" in r)?.title).toBe(
      label,
    );
    expect(questionHeading(v, intro)).toBe(v);
    expect(libraryMatch({ ...entry, category: "report" }).title).toBe(v);
    expect(entry.title).toBe(v);
  },
);
