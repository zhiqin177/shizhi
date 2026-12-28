import { afterEach, describe, expect, it, vi } from "vitest";
import { companionAllowed } from "@/lib/companion-routes";
import {
  cancelModel,
  confirmModel,
  previewModel,
  readModel,
  selection,
  type Evidence,
  type ModelPlan,
} from "@/components/companion-rail/model-client";
import { current, key, sampleCite, success, turn } from "./samples";

const signal = new AbortController().signal;
const source: Evidence = {
  kind: "turn",
  version: 3,
  dialogue: current(2).dialogue!,
  turn: turn(2),
};
const library: Evidence = {
  kind: "library",
  answer: {
    schema_version: "library.ask.v1",
    status: "evidence",
    message: "相关原文",
    truncated: false,
    queries: ["虚构问题"],
    items: [
      sampleCite,
      { ...sampleCite, id: key(9), quote: "第二句。", end: 9 },
    ],
  },
};
const ticket = {
  schema_version: "companion.model.v1" as const,
  id: key(20),
  binding: "b".repeat(64),
};
const plan: ModelPlan = {
  ...ticket,
  provider: "chatgpt",
  target: "ChatGPT 订阅",
  model: "sample",
  metered: false,
  max_calls: 1,
  max_output_tokens: null,
  expires_at: Date.now() + 600_000,
  instruction: "仅使用以下原句解释。",
  materials: [
    { ref: "Q", text: source.turn.question },
    { ref: "E1", text: sampleCite.quote },
  ],
};
const done = {
  ...ticket,
  status: "done",
  interpretation: {
    answer: "这是虚构的解读。",
    citations: [{ ref: "E1", quote: sampleCite.quote }],
  },
};
function fake(...responses: unknown[]) {
  const fetch = vi.fn();
  for (const value of responses) fetch.mockResolvedValueOnce(success(value));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => vi.unstubAllGlobals());

describe("桌面伴读模型白名单", () => {
  it.each(["preview", "confirm", "result", "cancel"])(
    "只接受无查询参数的 POST %s",
    (action) => {
      const path = "reading/companion/model/" + action;
      expect(companionAllowed(path, "POST", new URLSearchParams())).toBe(true);
      for (const method of ["GET", "PATCH", "PUT", "DELETE", "post"])
        expect(companionAllowed(path, method, new URLSearchParams())).toBe(
          false,
        );
      expect(
        companionAllowed(path, "POST", new URLSearchParams("send=1")),
      ).toBe(false);
      for (const altered of [
        path + "/",
        "phone/" + path,
        path + "/more",
        path + "\n",
        "reading/companion/model/run",
      ])
        expect(companionAllowed(altered, "POST", new URLSearchParams())).toBe(
          false,
        );
    },
  );
});

describe("只解释已核对的本次原句", () => {
  it("本地预览只提交轮次标识。确认、读回和撤销不携带历史、原句、服务地址或凭据", async () => {
    const fetch = fake(
      plan,
      { ...ticket, status: "pending", interpretation: null },
      done,
      { ...ticket, status: "cancelled", interpretation: null },
    );
    const preview = await previewModel(signal, source, [0]);
    expect(fetch).toHaveBeenCalledTimes(1);
    const body = (i: number) => JSON.parse(fetch.mock.calls[i][1].body);
    expect(body(0)).toEqual({
      source: {
        kind: "turn",
        session_version: 3,
        dialogue_id: source.dialogue.id,
        dialogue_version: 3,
        turn_id: source.turn.id,
        number: 2,
        entry_version: 1,
      },
    });
    for (const approvals of [
      [false, false],
      [true, true],
    ])
      await expect(
        confirmModel(signal, preview, ...(approvals as [boolean, boolean])),
      ).rejects.toThrow();
    expect(fetch).toHaveBeenCalledTimes(1);
    await confirmModel(signal, preview, true, false);
    expect(await readModel(signal, preview)).toEqual(done);
    await cancelModel(preview);
    const tag = { id: ticket.id, binding: ticket.binding };
    expect(body(1)).toEqual({
      ...tag,
      confirm: true,
      public_only: true,
      accept_metered: false,
    });
    expect(body(2)).toEqual(tag);
    expect(body(3)).toEqual({ ...tag, confirm: true });
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(
      ["preview", "confirm", "result", "cancel"].map(
        (action) => "/api/v1/desk/reading/companion/model/" + action,
      ),
    );
  });
  it("跨资料仅选择第二条，保留原编号，正文和标题不进入请求", async () => {
    const subset = {
      ...plan,
      materials: [
        { ref: "Q", text: "虚构问题" },
        { ref: "E2", text: "第二句。" },
      ],
    };
    const fetch = fake(subset, plan);
    expect(await previewModel(signal, library, [1])).toEqual(subset);
    const { source } = JSON.parse(fetch.mock.calls[0][1].body);
    expect(source.selected).toEqual([1]);
    expect(Object.keys(source.items[1]).sort()).toEqual([
      "edition_id",
      "end",
      "id",
      "start",
      "version",
    ]);
    await expect(previewModel(signal, library, [1])).rejects.toThrow();
    for (const indices of [[], [2], [1, 1], [1, 0], [-1], [0.5]])
      await expect(previewModel(signal, library, indices)).rejects.toThrow();
    expect(fetch).toHaveBeenCalledTimes(2);
  });
  it("缺少依据、引用不完整或发生冲突时只保留本机查证", () => {
    for (const status of ["empty", "partial", "conflict", "clarify"] as const)
      expect(
        selection({ ...library, answer: { ...library.answer, status } }),
      ).toBeNull();
    expect(
      selection({ ...library, answer: { ...library.answer, truncated: true } }),
    ).toBeNull();
    expect(
      selection({ ...source, turn: { ...source.turn, origin_kind: "manual" } }),
    ).toBeNull();
    expect(
      selection({ ...source, turn: { ...source.turn, citation: null } }),
    ).toBeNull();
  });
  it("拒绝过期、暗改模型费用、错引、加入未授权材料或改变字句的预览", async () => {
    const bad = [
      { expires_at: 1 },
      { metered: true },
      { max_calls: 2 },
      { max_output_tokens: 1800 },
      { provider: "api" },
      { materials: [...plan.materials, { ref: "E2", text: "多余。" }] },
      { materials: [plan.materials[0], { ref: "E1", text: "改字。" }] },
    ];
    fake(...bad.map((patch) => ({ ...plan, ...patch })));
    for (let i = 0; i < bad.length; i++)
      await expect(previewModel(signal, source, [0])).rejects.toThrow();
  });
  it("拒绝错配、重复、伪造、未完成的回答", async () => {
    const answer = done.interpretation;
    const bad = [
      { id: key(8) },
      { binding: "0".repeat(64) },
      { status: "pending" },
      { interpretation: null },
      ...[
        [],
        [...answer.citations, ...answer.citations],
        [{ ref: "E2", quote: sampleCite.quote }],
        [{ ref: "E1", quote: "不同。" }],
      ].map((citations) => ({ interpretation: { ...answer, citations } })),
    ];
    fake(...bad.map((patch) => ({ ...done, ...patch })));
    for (let i = 0; i < bad.length; i++)
      await expect(readModel(signal, plan)).rejects.toThrow();
  });
  it("退出授权和无按量同意均不能触发确认", async () => {
    const fetch = fake();
    const stop = new AbortController();
    stop.abort();
    await expect(
      confirmModel(stop.signal, plan, true, false),
    ).rejects.toThrow();
    await expect(
      confirmModel(
        signal,
        { ...plan, provider: "deepseek", metered: true },
        true,
        false,
      ),
    ).rejects.toThrow();
    expect(fetch).not.toHaveBeenCalled();
  });
});
