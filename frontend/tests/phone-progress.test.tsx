import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import type { ProgressCard, ReadProjects } from "@/phone/progress/contract";
import {
  ProjectProgressEntry,
  ProjectProgressPage,
} from "@/phone/progress/ProjectProgress";
import { ReaderFault } from "@/phone/transport";

const first: ProgressCard = {
  alias: "示例甲",
  glyph: "layers",
  stage: "待验收",
  latest: "已核对两份报告。引用可以回查。",
  next: "核对出处",
  due: "2026-12-28",
  updated: "2026-12-26T16:40",
  history: [
    ["12 月 26 日", "甲的核对记录"],
    ["2025-12-20", "甲的最早记录"],
  ],
};
const second: ProgressCard = {
  ...first,
  alias: "示例乙",
  glyph: "voice",
  stage: "原型验证",
  due: "",
  history: [["12月25日", "乙的核对记录"]],
};
const page = (...items: ProgressCard[]) => ({
  schema_version: "phone.projects.v1",
  items,
});
const full = page(first, second);
const entry = () => screen.getByRole("button", { name: "项目进度" });
const toggle = (name: string) =>
  within(screen.getByRole("article", { name })).getByRole("button");
async function open() {
  await act(async () => {
    fireEvent.click(entry());
  });
}
async function tick(ms = 18_000) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}
function hidden(value: boolean) {
  vi.spyOn(document, "hidden", "get").mockReturnValue(value);
  fireEvent(document, new Event("visibilitychange"));
}
const back = () =>
  fireEvent.click(screen.getByRole("button", { name: "返回阅读" }));

beforeAll(() => {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
  }
});
beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-12-27T00:01:01+08:00") });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("手机只读项目进度", () => {
  it("can mount as a standalone page without a route and clears the old reader before a new one replies", async () => {
    const done = vi.fn();
    const next = Promise.withResolvers<unknown>();
    const firstRead = async () => full;
    const secondRead = () => next.promise;
    const view = render(<ProjectProgressPage read={firstRead} back={done} />);
    await tick(0);
    expect(screen.getByText(first.alias)).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
    view.rerender(<ProjectProgressPage read={secondRead} back={done} />);
    expect(screen.queryByRole("article")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("正在读取");
    await act(async () => {
      next.resolve(page(second));
    });
    expect(screen.queryByText(first.alias)).toBeNull();
    expect(screen.getByText(second.alias)).toBeVisible();
    back();
    expect(done).toHaveBeenCalledOnce();
  });

  it("does not probe a legacy or unavailable reader, or read before a tap", async () => {
    const read = vi.fn<ReadProjects>().mockResolvedValue(page());
    const view = render(<ProjectProgressEntry />);
    expect(screen.queryByRole("button")).toBeNull();
    view.rerender(<ProjectProgressEntry read={read} />);
    await tick();
    expect(read).not.toHaveBeenCalled();
    await open();
    expect(read).toHaveBeenCalledExactlyOnceWith(
      { operation: "projects" },
      expect.any(AbortSignal),
    );
    expect(screen.getByText("暂无可查看的项目进度")).toBeVisible();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("keeps disclosures independent, includes dates and resets the overlay on return", async () => {
    const read = vi.fn<ReadProjects>().mockResolvedValue(full);
    const url = location.href;
    render(<ProjectProgressEntry read={read} />);
    await open();
    expect(screen.getByRole("dialog", { name: "项目进度" })).toBeVisible();
    expect(screen.getByText("只读")).toBeVisible();
    expect(screen.getByText("原型验证")).toBeVisible();
    expect(screen.getByText("12 月 28 日")).toHaveAttribute(
      "datetime",
      first.due,
    );
    expect(screen.getAllByText("12 月 26 日 16:40 更新")).toHaveLength(2);
    expect(screen.getByText("未提供")).toBeVisible();
    expect(screen.queryByRole("list")).toBeNull();
    const a = toggle(first.alias),
      b = toggle(second.alias);
    expect(a).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(a);
    const log = screen.getByRole("list", { name: "示例甲的历程" });
    expect(log).toHaveAttribute("id", a.getAttribute("aria-controls"));
    expect(a).toHaveAccessibleName(/收起历程.*示例甲/);
    expect(within(log).getByText("2025 年 12 月 20 日")).toBeVisible();
    expect(within(log).getAllByRole("listitem")[0]).toHaveTextContent(
      "甲的核对记录",
    );
    expect(b).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(b);
    expect(screen.getAllByRole("list")).toHaveLength(2);
    fireEvent.click(a);
    expect(screen.queryByText("甲的核对记录")).toBeNull();
    expect(screen.getByText("乙的核对记录")).toBeVisible();
    expect(read).toHaveBeenCalledTimes(1);
    back();
    expect(document.body).not.toHaveTextContent(/示例甲|示例乙|核对记录/);
    expect(location.href).toBe(url);
    await open();
    expect(read).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("list")).toBeNull();
    fireEvent(
      screen.getByRole("dialog"),
      new Event("cancel", { cancelable: true }),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it.each(Array.from({ length: 16 }, (_, n) => n))(
    "only renders approved fields, bitmask %i",
    async (n) => {
      const item = {
        ...first,
        stage: "",
        glyph: undefined,
        next: n & 1 ? first.next : "",
        due: n & 2 ? "2027-01-01" : "",
        updated: n & 4 ? "2025-12-31T23:45" : "",
        history: n & 8 ? first.history : [],
      };
      render(<ProjectProgressEntry read={async () => page(item)} />);
      await open();
      const card = screen.getByRole("article");
      expect(card.querySelector("dl") !== null).toBe(Boolean(n & 3));
      expect(Boolean(screen.queryByText("下一步"))).toBe(Boolean(n & 1));
      expect(Boolean(screen.queryByText("截止日"))).toBe(Boolean(n & 3));
      expect(Boolean(screen.queryByText("未提供"))).toBe((n & 3) === 1);
      expect(Boolean(screen.queryByText("2027 年 1 月 1 日"))).toBe(
        Boolean(n & 2),
      );
      expect(
        Boolean(screen.queryByText("2025 年 12 月 31 日 23:45 更新")),
      ).toBe(Boolean(n & 4));
      expect(Boolean(within(card).queryByRole("button"))).toBe(Boolean(n & 8));
      expect(card).not.toHaveTextContent(/待验收|未定|待定/);
      if (n & 8) {
        fireEvent.click(toggle(first.alias));
        expect(screen.getByText("甲的核对记录")).toBeVisible();
      }
    },
  );

  it("does not parse content as markup or contact the desktop", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    const text = "<img src=x> 仅作为文字";
    const read = async () => page({ ...first, latest: text });
    render(<ProjectProgressEntry read={read} />);
    await open();
    expect(screen.getByText(text)).toBeVisible();
    expect(document.querySelector("img,a,input,textarea,form")).toBeNull();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("does not transfer an open history to a new approval with the same alias", async () => {
    const changed: ProgressCard = {
      ...first,
      history: [["12 月 27 日", "新的核准记录"]],
    };
    const read = vi
      .fn<ReadProjects>()
      .mockResolvedValueOnce(full)
      .mockResolvedValueOnce(page(changed, second))
      .mockResolvedValue(full);
    render(<ProjectProgressEntry read={read} />);
    await open();
    fireEvent.click(toggle(first.alias));
    fireEvent.click(toggle(second.alias));
    await tick();
    expect(toggle(first.alias)).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("新的核准记录")).toBeNull();
    expect(toggle(second.alias)).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(toggle(first.alias));
    expect(screen.getByText("新的核准记录")).toBeVisible();
    await tick();
    expect(toggle(first.alias)).toHaveAttribute("aria-expanded", "false");
  });

  it("rechecks the display year across Shanghai midnight without shifting approved dates", async () => {
    vi.setSystemTime(new Date("2026-12-31T23:59:55+08:00"));
    const read = async () => page({ ...first, due: "2027-01-01" });
    render(<ProjectProgressEntry read={read} />);
    await open();
    expect(screen.getByText("2027 年 1 月 1 日")).toBeVisible();
    await tick();
    expect(screen.getByText("1 月 1 日")).toBeVisible();
    expect(screen.getByText("2026 年 12 月 26 日 16:40 更新")).toBeVisible();
  });

  it("preserves unchanged expansions on revalidation and drops withdrawn content", async () => {
    const read = vi
      .fn<ReadProjects>()
      .mockResolvedValueOnce(full)
      .mockResolvedValueOnce(page(second, first))
      .mockResolvedValue(page());
    render(<ProjectProgressEntry read={read} />);
    await open();
    fireEvent.click(toggle(second.alias));
    await tick();
    expect(toggle(second.alias)).toHaveAttribute("aria-expanded", "true");
    expect(toggle(first.alias)).toHaveAttribute("aria-expanded", "false");
    await tick();
    expect(screen.getByText("暂无可查看的项目进度")).toBeVisible();
    expect(document.body).not.toHaveTextContent(/示例甲|示例乙|16:40|核对记录/);
    back();
    await tick();
    expect(read).toHaveBeenCalledTimes(3);
  });

  it.each(["denied", "rate", "mismatch", "offline", "missing"] as const)(
    "clears stale content and stops retries after %s",
    async (kind) => {
      const read = vi
        .fn<ReadProjects>()
        .mockResolvedValueOnce(full)
        .mockRejectedValueOnce(new ReaderFault(kind))
        .mockResolvedValue(page(second));
      render(<ProjectProgressEntry read={read} />);
      await open();
      fireEvent.click(toggle(first.alias));
      await tick();
      expect(screen.getByRole("alert")).toBeVisible();
      expect(document.body).not.toHaveTextContent(/示例甲|16:40|核对记录/);
      await tick(120_000);
      expect(read).toHaveBeenCalledTimes(2);
      const retry = screen.queryByRole("button", { name: "重新读取" });
      if (kind === "denied") expect(retry).toBeNull();
      else {
        await act(async () => {
          fireEvent.click(retry!);
        });
        expect(screen.getByText(second.alias)).toBeVisible();
        expect(screen.queryByText(first.alias)).toBeNull();
      }
    },
  );

  it("rejects a partial page instead of rendering even the first valid card", async () => {
    const read = vi
      .fn<ReadProjects>()
      .mockResolvedValueOnce(full)
      .mockResolvedValue({
        ...full,
        items: [first, { ...second, source_version: 1 }],
      });
    render(<ProjectProgressEntry read={read} />);
    await open();
    await tick();
    expect(screen.getByRole("alert")).toHaveTextContent(/无法核对/);
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("drops a pending response on exit, aborts the next timeout and ignores both late replies", async () => {
    const slow = Promise.withResolvers<unknown>(),
      late = Promise.withResolvers<unknown>();
    const read = vi
      .fn<ReadProjects>()
      .mockReturnValueOnce(slow.promise)
      .mockReturnValueOnce(late.promise)
      .mockResolvedValue(page(second));
    render(<ProjectProgressEntry read={read} />);
    await open();
    expect(screen.getByRole("status")).toHaveTextContent(/正在读取/);
    back();
    expect(read.mock.calls[0][1].aborted).toBe(true);
    await open();
    await tick(10_000);
    expect(read.mock.calls[1][1].aborted).toBe(true);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "重新读取" }));
    });
    await act(async () => {
      late.resolve(full);
      slow.resolve(full);
    });
    expect(screen.queryByText(first.alias)).toBeNull();
    expect(screen.getByText(second.alias)).toBeVisible();
  });

  it("invalidates a replaced or disconnected session before its request settles", async () => {
    const slow = Promise.withResolvers<unknown>();
    const old = vi
      .fn<ReadProjects>()
      .mockResolvedValueOnce(full)
      .mockReturnValue(slow.promise);
    const fresh = vi.fn<ReadProjects>().mockResolvedValue(page(second));
    const view = render(<ProjectProgressEntry read={old} />);
    await open();
    await tick();
    view.rerender(<ProjectProgressEntry read={fresh} />);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(old.mock.calls[1][1].aborted).toBe(true);
    expect(fresh).not.toHaveBeenCalled();
    await open();
    await act(async () => {
      slow.resolve(full);
    });
    expect(screen.queryByText(first.alias)).toBeNull();
    view.rerender(<ProjectProgressEntry />);
    expect(document.body).not.toHaveTextContent(second.alias);
    view.rerender(<ProjectProgressEntry read={fresh} />);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("erases cards in the background, on page hide and offline, and checks again on restore", async () => {
    const read = vi.fn<ReadProjects>().mockResolvedValue(full);
    render(<ProjectProgressEntry read={read} />);
    await open();
    fireEvent.click(toggle(first.alias));
    hidden(true);
    expect(screen.queryByRole("article")).toBeNull();
    await tick(50_000);
    expect(read).toHaveBeenCalledTimes(1);
    await act(async () => hidden(false));
    expect(toggle(first.alias)).toHaveAttribute("aria-expanded", "false");
    fireEvent(window, new Event("pagehide"));
    expect(screen.queryByRole("article")).toBeNull();
    await act(async () => {
      fireEvent(
        window,
        new PageTransitionEvent("pageshow", { persisted: true }),
      );
    });
    expect(screen.getAllByRole("article")).toHaveLength(2);
    fireEvent(window, new Event("offline"));
    expect(screen.getByRole("alert")).toBeVisible();
    expect(screen.queryByRole("article")).toBeNull();
    expect(read).toHaveBeenCalledTimes(3);
  });
});
