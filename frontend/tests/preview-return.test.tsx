import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import type { ReactNode, Ref } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { FocusList } from "@/components/focus-list";
import { LibraryJourney } from "@/components/library-journey";
import { EntryInfo } from "@/components/reading";
import { useDesk } from "@/components/use-desk";
import { client } from "@/lib/client";
import * as today from "@/lib/today";
import { card, desk } from "./samples";

vi.mock("next/navigation", () => ({ usePathname: () => location.pathname }));
vi.mock("next/link", () => ({
  default: ({
    href,
    ref,
    children,
    onNavigate,
  }: {
    href: string;
    ref?: Ref<HTMLAnchorElement>;
    children: ReactNode;
    onNavigate?: () => void;
  }) => (
    <a
      href={href}
      ref={ref}
      onClick={(event) => {
        event.preventDefault();
        onNavigate?.();
      }}
    >
      {children}
    </a>
  ),
}));

const hash = "#view=entry%3A" + card.id;
const other = { ...card, id: "9".repeat(32), category: "report" as const };
const withFilter = {
  ...desk,
  library: { data: { items: [card, other], total: 2 } },
};

function Recent() {
  const { desk: current, open, view, close, authLost } = useDesk();
  if (!current) return null;
  return (
    <>
      <FocusList
        desk={current}
        open={open}
        today="2026-12-23"
        retry={() => {}}
      />
      {view?.startsWith("entry:") && (
        <div className="modal-body">
          <button onClick={close}>关闭</button>
          <EntryInfo id={view.slice(6)} authLost={authLost} />
        </div>
      )}
    </>
  );
}

beforeEach(() => {
  history.replaceState({}, "", "/today");
  vi.spyOn(today, "loadDesk").mockResolvedValue(withFilter);
  vi.spyOn(client, "detail")
    .mockResolvedValueOnce({ ...card, body: "首轮原文" })
    .mockResolvedValue({ ...card, body: "重新读取的原文" });
  vi.spyOn(history, "back").mockImplementation(() => {});
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  vi.stubGlobal("scrollY", 602);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  history.replaceState({}, "", "/");
});

async function roundTrip(mode: "back" | "removed" | "sidebar" = "back") {
  const tree = (
    <LibraryJourney>
      <Recent />
    </LibraryJourney>
  );
  const page = render(tree);
  fireEvent.click(await screen.findByRole("button", { name: "研究问答" }));
  fireEvent.click(document.querySelector(".recent .entry-row")!);
  const link = await screen.findByRole("link", { name: "在知识库打开" });
  expect(location.hash).toBe(hash);
  link.parentElement!.scrollTop = 370;
  fireEvent.click(link);
  history.replaceState({}, "", "/library/" + card.id);
  page.rerender(<LibraryJourney>详情</LibraryJourney>);
  if (mode === "removed")
    vi.mocked(today.loadDesk).mockResolvedValue({
      ...desk,
      library: { data: { items: [other], total: 1 } },
    });
  history.replaceState({}, "", mode === "sidebar" ? "/today" : "/today" + hash);
  page.rerender(tree);
  if (mode === "sidebar") return;
  await screen.findByText("重新读取的原文");
  expect(client.detail).toHaveBeenCalledTimes(2);
}

function closePreview() {
  fireEvent.click(screen.getByText("关闭"));
  expect(history.back).toHaveBeenCalledOnce();
  act(() => {
    history.replaceState({}, "", "/today");
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

it("restores the matching preview, filter and initiating row only after a fresh read", async () => {
  await roundTrip();
  const link = screen.getByRole("link", { name: "在知识库打开" });
  await waitFor(() => expect(link).toHaveFocus());
  expect(link.parentElement!.scrollTop).toBe(370);
  expect(screen.getByRole("button", { name: "研究问答" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  closePreview();
  await waitFor(() =>
    expect(document.querySelector(".recent .entry-row")).toHaveFocus(),
  );
  expect(window.scrollTo).toHaveBeenCalledWith(0, 602);
});

it("does not focus a replacement row when the original has left the list", async () => {
  await roundTrip("removed");
  closePreview();
  await new Promise(requestAnimationFrame);
  expect(document.querySelector(".recent .entry-row")).not.toHaveFocus();
  expect(window.scrollTo).not.toHaveBeenCalled();
});

it("starts a fresh Today view when the sidebar is used instead of browser Back", async () => {
  await roundTrip("sidebar");
  expect(
    await screen.findByRole("button", { name: "全部", pressed: true }),
  ).toBeVisible();
  expect(document.querySelectorAll(".recent .entry-row")).toHaveLength(2);
  expect(screen.queryByText("关闭")).not.toBeInTheDocument();
  expect(client.detail).toHaveBeenCalledOnce();
  await new Promise(requestAnimationFrame);
  expect(window.scrollTo).not.toHaveBeenCalled();
});

it("closing an incoming deep link never goes back to an unrelated page", async () => {
  history.replaceState({}, "", "/today" + hash);
  render(
    <LibraryJourney>
      <Recent />
    </LibraryJourney>,
  );
  await screen.findByText("首轮原文");
  fireEvent.click(screen.getByText("关闭"));
  expect(history.back).not.toHaveBeenCalled();
  expect(location.hash).toBe("#today");
});
