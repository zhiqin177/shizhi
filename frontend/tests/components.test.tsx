import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { Login } from "@/components/login";
import { ArticleInfo, BriefInfo, EntryInfo, JobInfo, ProjectInfo } from "@/components/reading";
import { ProjectRows, Entries } from "@/components/lists";
import { DeskDialog } from "@/components/sheets";
import { client, ReadError } from "@/lib/client";
import { card, desk, issue, job, noon, project } from "./samples";

beforeAll(() => {
  // Older jsdom versions have the HTMLDialogElement type without the native methods.
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function () {
      this.open = false;
    };
  }
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  history.replaceState({}, "", "/");
});

describe("login", () => {
  it("locks the form until the local session check and a non-empty value", async () => {
    const user = userEvent.setup();
    vi.spyOn(client, "session").mockResolvedValue({ authenticated: false });
    render(<Login />);
    const submit = screen.getByRole("button", { name: "进入拾知" });
    expect(submit).toBeDisabled();
    await screen.findByText("本机服务已连接");
    const field = screen.getByLabelText("本机邀请码");
    expect(field).toHaveAttribute("type", "password");
    expect(field).not.toHaveAttribute("name");
    await user.type(field, "  ");
    expect(submit).toBeDisabled();
    await user.type(field, "input");
    expect(submit).toBeEnabled();
  });
  it("clears failed secrets immediately and blocks a second submission", async () => {
    const user = userEvent.setup();
    vi.spyOn(client, "session").mockResolvedValue({ authenticated: false });
    let reject: (error: Error) => void = () => {};
    const login = vi.spyOn(client, "login").mockImplementation(
      () =>
        new Promise((_, fail) => {
          reject = fail;
        }),
    );
    render(<Login />);
    await screen.findByText("本机服务已连接");
    const field = screen.getByLabelText("本机邀请码");
    await user.type(field, "  temporary  ");
    await user.click(screen.getByRole("button", { name: "进入拾知" }));
    expect(field).toHaveValue("");
    expect(screen.getByRole("button", { name: "正在登录…" })).toBeDisabled();
    fireEvent.submit(field.closest("form")!);
    expect(login).toHaveBeenCalledTimes(1);
    expect(login).toHaveBeenCalledWith("temporary");
    await act(async () => reject(new ReadError("bad_invite", 401)));
    expect(await screen.findByRole("alert")).toHaveTextContent("邀请码不正确");
    expect(document.body.innerHTML).not.toContain("temporary");
    expect(field).toHaveFocus();
  });
  it("rechecks the session after a timeout and never resends", async () => {
    const session = vi.spyOn(client, "session").mockResolvedValue({ authenticated: false });
    const login = vi.spyOn(client, "login").mockRejectedValue(new ReadError("timeout"));
    render(<Login />);
    await screen.findByText("本机服务已连接");
    fireEvent.change(screen.getByLabelText("本机邀请码"), { target: { value: "temporary" } });
    fireEvent.click(screen.getByRole("button", { name: "进入拾知" }));
    await screen.findByRole("alert");
    expect(session).toHaveBeenCalledTimes(2);
    expect(login).toHaveBeenCalledTimes(1);
  });
  it("recovers from a disconnected service without sending the form", async () => {
    const session = vi
      .spyOn(client, "session")
      .mockRejectedValueOnce(new ReadError("offline"))
      .mockResolvedValueOnce({ authenticated: false });
    render(<Login />);
    fireEvent.click(await screen.findByRole("button", { name: "重新连接本机" }));
    await screen.findByText("本机服务已连接");
    expect(session).toHaveBeenCalledTimes(2);
  });
  it("announces expiration once and removes the URL marker", async () => {
    history.replaceState({}, "", "/login?expired");
    vi.spyOn(client, "session").mockResolvedValue({ authenticated: false });
    render(<Login />);
    expect(await screen.findByRole("alert")).toHaveTextContent("登录已失效");
    expect(location.search).toBe("");
  });
});

describe("saved results and source provenance", () => {
  it("marks a pending change without offering an edit", () => {
    render(<ProjectInfo project={project} />);
    expect(screen.getByText(/1 项变化待核对/)).toBeVisible();
    expect(screen.getByText(/12 月 25 日/)).toBeVisible();
    expect(screen.getByText(/试用进度.md/)).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
  });
  it("displays only a question if a reliable answer is missing", async () => {
    vi.spyOn(client, "detail").mockResolvedValue({
      ...card,
      body: "wrong material",
      missing: "no pair",
    });
    render(<EntryInfo authLost={vi.fn()} id={card.id} />);
    expect(await screen.findByText(/仅问题/)).toBeVisible();
    expect(screen.queryByText("wrong material")).toBeNull();
    expect(screen.getByText("Orca")).toBeVisible();
  });
  it("renders source text as inert text and keeps its locator", async () => {
    const value = "<strong>资料内容</strong>";
    vi.spyOn(client, "detail").mockResolvedValue({ ...card, body: value });
    render(<EntryInfo authLost={vi.fn()} id={card.id} />);
    expect(await screen.findByText(value)).toBeVisible();
    expect(document.querySelector(".original strong")).toBeNull();
    expect(screen.getByText(/语音研究/)).toBeVisible();
  });
  it("rejects mismatched IDs and supports a clean retry", async () => {
    const fn = vi
      .spyOn(client, "detail")
      .mockResolvedValueOnce({ ...card, id: job.id, body: "unrelated" })
      .mockResolvedValueOnce({ ...card, body: "right answer" });
    render(<EntryInfo authLost={vi.fn()} id={card.id} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("数据已变化");
    expect(screen.queryByText("unrelated")).toBeNull();
    fireEvent.click(screen.getByText("重新读取"));
    expect(await screen.findByText("right answer")).toBeVisible();
    expect(fn).toHaveBeenCalledTimes(2);
  });
  it("cancels a detail read on close", () => {
    let current: AbortSignal | undefined;
    vi.spyOn(client, "detail").mockImplementation((_id, signal) => {
      current = signal;
      return new Promise(() => {});
    });
    const { unmount } = render(<EntryInfo authLost={vi.fn()} id={card.id} />);
    expect(screen.getByRole("status")).toBeVisible();
    unmount();
    expect(current?.aborted).toBe(true);
  });
  it.each([401, 403])("immediately reports revoked access %s", async (status) => {
    const lost = vi.fn();
    vi.spyOn(client, "detail").mockRejectedValue(new ReadError("permission_denied", status));
    render(<EntryInfo authLost={lost} id={card.id} />);
    await waitFor(() => expect(lost).toHaveBeenCalledWith(expect.objectContaining({ status })));
  });
  it.each(["withdrawn", "corrected"] as const)("hides obsolete excerpts marked %s", (state) => {
    const n = { ...issue.news[0], state };
    render(
      <>
        <ArticleInfo item={n} />
        <BriefInfo
          authLost={vi.fn()}
          initial={{
            ...issue,
            items: [{ ...issue.items[0], state }],
            news: [n],
          }}
        />
      </>,
    );
    expect(screen.queryByText(n.excerpt)).toBeNull();
    expect(screen.queryByText(issue.items[0].title)).toBeNull();
    expect(screen.getAllByText(/旧摘录已隐藏/)).toHaveLength(2);
  });
  it("reads further pages of the same cutoff without duplicate requests", async () => {
    const first = { ...issue, total: 2 };
    const second = {
      ...issue,
      offset: 1,
      news_offset: 1,
      total: 2,
      items: [{ ...issue.items[0], late: true, title: "迟到补充" }],
      news: [],
    };
    const fn = vi.spyOn(client, "issue").mockResolvedValue(second);
    render(<BriefInfo authLost={vi.fn()} initial={first} />);
    const button = screen.getByText("继续阅读本期");
    fireEvent.click(button);
    fireEvent.click(button);
    expect(await screen.findByText("迟到补充")).toBeVisible();
    expect(screen.getByText(/迟到收录/)).toBeVisible();
    expect(fn).toHaveBeenCalledTimes(1);
    expect(fn).toHaveBeenCalledWith(noon, expect.any(AbortSignal), 1, 1);
    expect(screen.queryByText("继续阅读本期")).toBeNull();
  });
  it("traces each summary to saved material without fetching it again", async () => {
    const fn = vi.fn();
    vi.stubGlobal("fetch", fn);
    const user = userEvent.setup();
    render(<JobInfo job={job} />);
    expect(screen.getByText(/只有试用用户可用/)).toBeVisible();
    await user.click(screen.getByText("出处 N1"));
    expect(screen.getByText(job.materials[0].text)).toBeVisible();
    expect(fn).not.toHaveBeenCalled();
  });
  it("keeps fallback wording and never promotes invalid model output", () => {
    render(<JobInfo job={{ ...job, state: "fallback", error: { code: "interrupted" } }} />);
    expect(screen.getByText(/上次中断/)).toBeVisible();
    expect(screen.queryByText(job.summary!.items[0].text)).toBeNull();
    expect(screen.getByText(job.local[0].text)).toBeVisible();
  });
  it("selects records by ID even with identical display names", () => {
    const open = vi.fn();
    render(
      <>
        <ProjectRows projects={[project]} today="2026-12-23" open={open} />
        <Entries
          cards={[card, { ...card, id: job.id }]}
          projects={[project]}
          open={open}
          today="2026-12-23"
        />
      </>,
    );
    fireEvent.click(screen.getByText(project.next_step));
    fireEvent.click(screen.getAllByText(card.title)[1]);
    expect(open.mock.calls).toEqual([["project:" + project.id], ["entry:" + job.id]]);
  });
  it("keeps lookup local and ignores the Enter key from an IME", async () => {
    const open = vi.fn();
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    render(
      <DeskDialog
        desk={desk}
        view="find"
        today="2026-12-23"
        open={open}
        close={vi.fn()}
        authLost={vi.fn()}
        logout={vi.fn()}
        signingOut={false}
        reload={vi.fn()}
      >
        <span />
      </DeskDialog>,
    );
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "转写对比" } });
    fireEvent.keyDown(input, { key: "Enter", isComposing: true });
    expect(open).not.toHaveBeenCalled();
    const passToNextButton = fireEvent.keyDown(input, { key: "Enter" });
    expect(passToNextButton).toBe(false);
    expect(open).toHaveBeenCalledWith("entry:" + card.id);
    expect(fetcher).not.toHaveBeenCalled();
  });
});
