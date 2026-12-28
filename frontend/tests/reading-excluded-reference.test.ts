import { afterEach, describe, expect, it, vi } from "vitest";
import { recheckExcluded } from "@/components/daily-reading/story";
import { ReadError, call } from "@/lib/client";
import { origin, type Target } from "@/lib/reader-data";

const id = "1".repeat(32);
const edition = "2".repeat(32);
const title = "虚构整份日报";
const span = { start: 2, end: 5, quote: "试用版" };
const key = "entry:" + id;
const target: Target = {
  link: { key, title, version: 5 },
  anchor: key,
  scope: { section: "all", q: "" },
  highlight: span,
  originalEdition: edition,
};
const { signal } = new AbortController();
const reply = {
  id,
  title,
  version: 5,
  edition_id: edition,
  project_id: null,
  ...span,
  body: "🗞️试用版，保留在整份日报。",
};
const missing = new ReadError("not_found", 404, true);

afterEach(() => vi.unstubAllGlobals());

describe("整份日报等列表外的引文", () => {
  it("明确的 not_found 才核原授权和同版全文，按码点换算原句位置", async () => {
    const get = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({ error: { code: "not_found" } }, { status: 404 }),
      )
      .mockResolvedValueOnce(Response.json(reply));
    vi.stubGlobal("fetch", get);
    const cause = await call("desk/reading/feed/detail", origin).catch(
      (e: unknown) => e,
    );
    const { citation } = await recheckExcluded(cause, target, signal, title);
    expect(citation.body.slice(citation.start, citation.end)).toBe(span.quote);
    expect(get).toHaveBeenCalledTimes(2);
    const [path, options] = get.mock.calls[1];
    expect(path).toBe("/api/v1/desk/library/ask/reference");
    expect(options).toMatchObject({
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
    });
    expect(JSON.parse(options.body)).toEqual({
      id,
      version: 5,
      edition_id: edition,
      project_id: null,
      title,
      ...span,
    });
  });
  it.each([
    [401, "login_required"],
    [403, "permission_denied"],
    [409, "stale"],
    [422, "invalid_input"],
    [404, "permission_denied"],
    [404, "unknown_reason"],
    [404, null],
    [503, "not_found"],
  ] as const)("拒绝用 %i %s 回查原文", async (status, code) => {
    const get = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json(code ? { error: { code } } : {}, { status }),
      );
    vi.stubGlobal("fetch", get);
    const cause = await call("desk/reading/feed/detail", origin).catch(
      (e: unknown) => e,
    );
    await expect(recheckExcluded(cause, target, signal, title)).rejects.toBe(
      cause,
    );
    expect(get).toHaveBeenCalledTimes(1);
  });
  it("无版本、无原句、其他类型、取消、非协议 404 均停止", async () => {
    const get = vi.fn();
    vi.stubGlobal("fetch", get);
    for (const modified of [
      { ...target, highlight: undefined },
      { ...target, originalEdition: undefined },
      { ...target, link: { ...target.link, key: "article:" + id } },
    ]) {
      await expect(
        recheckExcluded(missing, modified, signal, title),
      ).rejects.toBe(missing);
    }
    const control = new AbortController();
    control.abort();
    await expect(
      recheckExcluded(missing, target, control.signal, title),
    ).rejects.toBe(missing);
    await expect(
      recheckExcluded(new ReadError("not_found", 404), target, signal, title),
    ).rejects.toMatchObject({ status: 404 });
    expect(get).not.toHaveBeenCalled();
  });
  it.each([
    { id: "3".repeat(32) },
    { title: "另一份日报" },
    { version: 6 },
    { edition_id: "4".repeat(32) },
    { project_id: "5".repeat(32) },
    { start: 1 },
    { end: 6 },
    { quote: "改写版" },
    { body: "🗞️其他段" },
  ])("不接受不匹配的原文 %j", async (delta) => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(Response.json({ ...reply, ...delta })),
    );
    await expect(
      recheckExcluded(missing, target, signal, title),
    ).rejects.toMatchObject({ status: 409, code: "stale" });
  });
  it("撤权和取消后迟到的原文不能显示", async () => {
    const c = new AbortController();
    const get = vi
      .fn()
      .mockResolvedValueOnce(
        Response.json(
          { error: { code: "permission_denied" } },
          { status: 403 },
        ),
      )
      .mockImplementationOnce(async () => {
        c.abort();
        return Response.json(reply);
      });
    vi.stubGlobal("fetch", get);
    await expect(
      recheckExcluded(missing, target, signal, title),
    ).rejects.toMatchObject({ status: 403 });
    await expect(
      recheckExcluded(missing, target, c.signal, title),
    ).rejects.toThrow();
    expect(get).toHaveBeenCalledTimes(2);
  });
});
