import "@testing-library/jest-dom/vitest";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { BriefsPage } from "@/components/briefs";
import { Intake as Today } from "@/components/today";
import { BriefInfo } from "@/components/reading";
import { highlights, loadDesk } from "@/lib/today";
import { webcrypto } from "node:crypto";
import { editionSchema } from "@/lib/editions";
import { allowed } from "@/lib/gateway";
import { Phone } from "@/phone/phone";
import { pageFor } from "@/phone/route";
import { Reader } from "@/phone/session";
import { transport } from "@/phone/transport";
import { hasCases, readCase } from "./page-cases";

function desktop(data: unknown) {
  const routes = data as Record<string, unknown>;
  const requests = vi.fn(async (path: string, init: RequestInit) => {
    const url = new URL(path, location.origin);
    const key = path.slice("/api/v1/".length);
    if (
      (init.method ?? "GET") !== "GET" ||
      !allowed(url.pathname, "GET", url.searchParams) ||
      !Object.hasOwn(routes, key)
    )
      throw new Error("Unexpected desktop read " + key);
    return Response.json(routes[key]);
  });
  vi.stubGlobal("fetch", requests);
  return requests;
}

// Rewrap the actual paired response with ephemeral test keys. Only the
// in-memory HTTP endpoint and device store are stand-ins on the UI side.
async function mobile(initial: unknown) {
  vi.stubGlobal("crypto", webcrypto);
  const issue = editionSchema.parse(initial).issue;
  const page = pageFor(issue ? "#issue/" + issue.cutoff : "#home");
  const key = () =>
    crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, [
      "encrypt",
      "decrypt",
    ]);
  const device = {
    id: "a".repeat(32),
    inbound: await key(),
    outbound: await key(),
  };
  const bytes = new TextEncoder();
  let payload = initial;
  let denied = 0;
  const operations: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (url !== "/api/v1/reading" || init.method !== "POST")
      throw new Error("Unexpected endpoint");
    if (denied) return new Response(null, { status: denied });
    const { id, iv, encrypted } = JSON.parse(String(init.body));
    const request = await crypto.subtle.decrypt(
      {
        name: "AES-GCM",
        iv: Buffer.from(iv, "base64url"),
        additionalData: bytes.encode("request:" + id),
      },
      device.outbound,
      Buffer.from(encrypted, "base64url"),
    );
    const { operation } = JSON.parse(new TextDecoder().decode(request));
    operations.push(operation);
    if (!["status", "read"].includes(operation)) throw new Error("Read only");
    const result = operation === "status" ? { paired: true } : payload;
    const nonce = crypto.getRandomValues(new Uint8Array(12));
    const reply = await crypto.subtle.encrypt(
      {
        name: "AES-GCM",
        iv: nonce,
        additionalData: bytes.encode("reply:" + id + ":" + iv),
      },
      device.inbound,
      bytes.encode(JSON.stringify(result)),
    );
    return Response.json({
      id,
      iv: Buffer.from(nonce).toString("base64url"),
      encrypted: Buffer.from(reply).toString("base64url"),
    });
  });
  const reader = new Reader(page, transport, async () => device);
  await reader.start(null);
  reader.hide(); // No background polling during the controlled responses.
  expect(reader.snapshot().screen).toBe("reading");
  render(<Phone reader={reader} />);
  return {
    operations,
    offline: () => act(() => reader.offline()),
    refresh: async (next: unknown, status = 0) => {
      denied = status;
      payload = next;
      await act(async () => {
        await reader.refresh();
      });
    },
  };
}

const stale = /220 毫秒|仅限内部机型记录|甲砂|乙泥/;
const privateText = /220 毫秒|315 毫秒|仅限内部机型记录|甲砂|乙泥/;
describe.runIf(hasCases)("FR2–FR6 desktop and paired reader", () => {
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
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    history.replaceState({}, "", "/");
  });
  afterEach(() => {
    cleanup();
    history.replaceState({}, "", "/");
  });

  it("removes the live phone reminder after a pause without showing the pending fields", async () => {
    const c = readCase("pending");
    const phone = await mobile(c.live);
    expect(screen.getByText(/2 项变更待电脑核对/)).toBeVisible();
    expect(document.body).not.toHaveTextContent(/等回访|主进度\.md|回访\.md/);
    await phone.refresh(c.paused);
    expect(screen.queryByText(/项变更待电脑核对/)).toBeNull();
    expect(screen.getByText(/今天暂无已确认的安排/)).toBeVisible();
  });

  it.each(["phone", "desktop"])(
    "labels the frozen count as of cutoff on %s",
    async (client) => {
      const c = readCase("pending");
      if (client === "phone") {
        await mobile(c.archive);
      } else {
        desktop(c.desk);
        render(
          <BriefsPage
            cutoff={String(editionSchema.parse(c.archive).issue!.cutoff)}
          />,
        );
      }
      expect(await screen.findByText(/项变更待电脑核对/)).toHaveTextContent(
        "本期截止时有 2 项变更待电脑核对",
      );
      expect(document.body).not.toHaveTextContent(/等回访|主进度\.md|回访\.md/);
    },
  );

  it("renders a corrected desktop edition and never quotes either tied answer", async () => {
    const c = readCase("briefs");
    const cutoff = editionSchema.parse(c.evening).issue!.cutoff;
    desktop(c.desk);
    render(<BriefsPage cutoff={String(cutoff)} />);
    expect(await screen.findByText(/315 毫秒/)).toBeVisible();
    expect(document.body).not.toHaveTextContent(stale);
    expect(screen.getByText(/哪种虚构陶土/)).toBeVisible();
    expect(screen.getByText(/暂无可靠回答|回答待核/)).toBeVisible();
  });

  it("keeps corrected data without opening the retired desktop cover", async () => {
    desktop(readCase("briefs").desk);
    const dashboard = await loadDesk(new AbortController().signal);
    const current = highlights(dashboard);
    expect(current[0].excerpt).toContain("315 毫秒");
    expect(JSON.stringify(current)).not.toMatch(stale);
    const home = render(<Today />);
    await screen.findByRole("button", { name: /查找项目、资讯和知识库/ });
    expect(home.container.querySelector('a[href^="/briefs"]')).toBeNull();
    expect(home.container.querySelector(".issue-card")).toBeNull();
    expect(home.container).not.toHaveTextContent(stale);
    home.unmount();
    // Keep testing the compact response independently of desktop navigation.
    const { container: detail } = render(
      <BriefInfo initial={dashboard.issue.data!} authLost={vi.fn()} />,
    );
    expect(detail).toHaveTextContent("315 毫秒");
    expect(detail).not.toHaveTextContent(stale);
    expect(detail).not.toHaveTextContent("仅问题");
    expect(detail).toHaveTextContent(/暂无可靠回答|回答待核/);
  });

  it("retains lead status in the desktop quick results", async () => {
    desktop(readCase("briefs").leadDesk);
    render(<Today />);
    fireEvent.click(
      await screen.findByRole("button", { name: /查找项目、资讯和知识库/ }),
    );
    const results = await screen.findByRole("group", { name: "查找结果" });
    expect(results).not.toHaveTextContent(/每日简报|最近一期/);
    expect(
      within(results).getByRole("button", { name: /星图/ }),
    ).toHaveTextContent("待核线索");
  });

  it("keeps lead status in highlights and the compact reading contract", async () => {
    desktop(readCase("briefs").leadDesk);
    const dashboard = await loadDesk(new AbortController().signal);
    expect(highlights(dashboard)[0].kind).toBe("lead");
    const { container: detail } = render(
      <BriefInfo initial={dashboard.issue.data!} authLost={vi.fn()} />,
    );
    expect(detail).toHaveTextContent("待核线索");
    expect(detail).not.toHaveTextContent("独立评测");
  });

  it("drops an open source dialog on correction and clears the reader on revocation", async () => {
    const c = readCase("briefs");
    const phone = await mobile(c.original);
    fireEvent.click(screen.getByRole("button", { name: /查看摘录与出处/ }));
    expect(screen.getByRole("dialog")).toHaveTextContent("220 毫秒");
    await phone.refresh(c.corrected);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(/原文已更正/)).toBeVisible();
    expect(document.body.innerHTML).not.toMatch(privateText);
    expect(c.denied).toBe(401);
    await phone.refresh(c.original, Number(c.denied));
    expect(screen.getByText("配对已失效或被撤销")).toBeVisible();
    expect(document.body).not.toHaveTextContent(/原文已更正|220 毫秒/);
    expect(phone.operations).toEqual(["status", "read", "status", "read"]);
  });

  it("keeps private review data off the phone before and after opening a source", async () => {
    const c = readCase("briefs");
    const phone = await mobile(c.evening);
    expect(JSON.stringify(c.evening)).not.toMatch(privateText);
    expect(document.body.innerHTML).not.toMatch(privateText);
    const open = screen.getByRole("button", { name: /查看摘录与出处 · 弦音/ });
    fireEvent.click(open);
    const detail = screen.getByRole("dialog");
    // The migrated device receives the original protocol label, never the review marker.
    const issue = editionSchema.parse(c.evening);
    expect(issue.news_total).toBe(1);
    expect(issue.news_offset).toBe(0);
    expect(issue.news).toEqual([
      {
        state: "available",
        title: "弦音-2.0",
        topic: "弦音-2.0",
        kind: "benchmark",
        excerpt: "请在电脑上核对这条资讯。",
        url: "https://test.example/result",
        source: "Grok Bot 日报",
        published_at: 1798678740000,
        received_at: 1798678800000,
        late: true,
        stated_date: false,
        method: "",
        step: "",
      },
    ]);
    expect((c.evening as { news: unknown }).news).toEqual(issue.news);
    expect(JSON.stringify(c.evening)).not.toMatch(
      /本人核对|原摘录已更新|查看核对结果/,
    );
    expect(detail).toHaveTextContent("请在电脑上核对这条资讯。");
    expect(detail).toHaveTextContent("来源每日资讯");
    expect(document.body.innerHTML).not.toMatch(/本人核对|核对结果|Grok Bot/);
    expect(document.body.innerHTML).not.toMatch(privateText);
    await phone.refresh(c.removed);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(/来源已撤回/)).toBeVisible();
    expect(document.body.innerHTML).not.toMatch(
      /弦音|核对结果|请在电脑上核对这条资讯|本人核对/,
    );
    expect(document.body.innerHTML).not.toMatch(privateText);
  });

  it("retains reader compatibility with the previous RC8 review label", async () => {
    // Only this historical reader fixture uses the RC8 label. Never allow it in a fresh reply.
    const current = readCase("briefs");
    const prior = {
      ...editionSchema.parse(current.evening),
      news: [
        {
          state: "available",
          title: "弦音-2.0",
          topic: "弦音-2.0",
          kind: "benchmark",
          excerpt: "原摘录已更新，请在电脑查看核对结果。",
          url: "https://test.example/result",
          source: "Grok Bot 日报 · 本人核对",
          published_at: 1798678740000,
          received_at: 1798678800000,
          late: true,
          stated_date: false,
          method: "",
          step: "",
        },
      ],
    };
    const c = { evening: prior, removed: current.removed };
    const phone = await mobile(c.evening);
    expect(JSON.stringify(c.evening)).not.toMatch(privateText);
    expect(document.body.innerHTML).not.toMatch(privateText);
    const open = screen.getByRole("button", { name: /查看摘录与出处 · 弦音/ });
    fireEvent.click(open);
    const detail = screen.getByRole("dialog");
    expect(detail).toHaveTextContent(/在电脑查看核对结果/);
    const issue = editionSchema.parse(c.evening);
    expect(issue.news.map((n) => n.source)).toContain(
      "Grok Bot 日报 · 本人核对",
    );
    expect(detail).toHaveTextContent("每日资讯 · 本人核对");
    expect(detail).not.toHaveTextContent("Grok Bot");
    expect(document.body.innerHTML).not.toMatch(privateText);
    await phone.refresh(c.removed);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(/来源已撤回/)).toBeVisible();
    expect(document.body.innerHTML).not.toMatch(/弦音|核对结果/);
  });

  it("does not treat conflicting answers as a request to supply a missing reply", async () => {
    await mobile(readCase("briefs").evening);
    const open = screen.getByRole("button", {
      name: /查看摘录与出处 · 哪种虚构陶土/,
    });
    expect(open.closest("article")).toHaveTextContent(/暂无可靠回答|回答待核/);
    fireEvent.click(open);
    expect(screen.getByRole("dialog")).toHaveTextContent(
      /暂无可靠回答|回答待核/,
    );
    expect(document.body.innerHTML).not.toMatch(privateText);
  });

  it("marks an unresolved question on the phone home card before opening it", async () => {
    const c = readCase("briefs");
    await mobile(c.home);
    const clip = screen.getByRole("button", { name: /哪种虚构陶土/ });
    expect(clip).toHaveTextContent(/暂无可靠回答|回答待核/);
    fireEvent.click(clip);
    expect(screen.getByRole("dialog")).toHaveTextContent(
      /暂无可靠回答|回答待核/,
    );
    expect(document.body.innerHTML).not.toMatch(privateText);
  });

  it("shows a disconnected copy as old and replaces it after reconnect", async () => {
    const c = readCase("briefs");
    const phone = await mobile(c.original);
    phone.offline();
    expect(screen.getByText(/仍显示.*读取的内容/)).toBeVisible();
    await phone.refresh(c.corrected);
    expect(screen.queryByText(/仍显示.*读取的内容/)).toBeNull();
    expect(document.body.innerHTML).not.toMatch(privateText);
    expect(screen.getByText(/原文已更正/)).toBeVisible();
  });

  it("shows old-version evidence on the phone as a lead without selection advice", async () => {
    await mobile(readCase("briefs").lead);
    expect(screen.getByText("待核线索")).toBeVisible();
    expect(document.body).not.toHaveTextContent("独立评测");
    expect(document.querySelector(".edition-advice")).toBeNull();
  });
});
