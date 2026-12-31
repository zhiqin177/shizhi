import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { ApiSettings } from "@/components/model-accounts";
import { SourceForm } from "@/components/source-form";
import { ImportReport } from "@/components/import-report";
import { ProjectForm } from "@/components/project-form";
import { usePolling, useAction, useRead } from "@/components/use-work";
import { ReadError } from "@/lib/client";
import { cfg, plan } from "./ops-samples";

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
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("desktop forms", () => {
  it("changing a target clears a typed credential, and cancelling never makes a request", async () => {
    const user = userEvent.setup();
    const fn = vi.fn();
    vi.stubGlobal("fetch", fn);
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<ApiSettings cfg={cfg} done={vi.fn()} />);
    await user.click(screen.getByText("编辑接口"));
    const key = screen.getByLabelText(/API 密钥/);
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    await user.type(key, "example-value");
    await user.type(screen.getByLabelText(/接口基础地址/), "/moved");
    expect(key).toHaveValue("");
    expect(screen.getByText("保存并启用")).toBeDisabled();
    await user.click(screen.getByText("取消"));
    expect(fn).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
  it("wipes the credential immediately even when the update fails", async () => {
    const user = userEvent.setup();
    const fn = vi.fn(async () =>
      Response.json({ error: { code: "invalid_setting", message: "private text" } }, { status: 422 }),
    );
    vi.stubGlobal("fetch", fn);
    render(<ApiSettings cfg={cfg} done={vi.fn()} />);
    await user.click(screen.getByText("编辑接口"));
    const key = screen.getByLabelText(/API 密钥/);
    await user.type(key, "ephemeral");
    await user.click(screen.getByText("保存并启用"));
    expect(await screen.findByRole("alert")).not.toHaveTextContent("private text");
    expect(key).toHaveValue("");
    expect(screen.getByLabelText(/模型名称/)).toHaveValue(cfg.model);
    expect(fn).toHaveBeenCalledOnce();
  });
  it("keeps new projects as candidates until selected", async () => {
    const user = userEvent.setup();
    const fn = vi.fn(async (...args: [string, RequestInit]) => {
      expect(args[0]).toContain("projects");
      return Response.json(plan);
    });
    vi.stubGlobal("fetch", fn);
    render(<ProjectForm close={vi.fn()} save={vi.fn()} />);
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    await user.type(screen.getByLabelText(/项目名称/), "时间核验");
    await user.click(screen.getByText("保存为候选"));
    expect(JSON.parse(String(fn.mock.calls[0][1].body))).toMatchObject({
      confirm: true,
      follow: false,
      name: "时间核验",
      due: null,
    });
  });
  it("starts an edited decision with only the affected fields", () => {
    render(<ProjectForm close={vi.fn()} project={plan} change={plan.changes[0]} save={vi.fn()} />);
    expect(screen.getByLabelText(/截止日/)).toHaveValue("2026-12-27");
    expect(screen.queryByLabelText(/项目名称/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/下一步/)).not.toBeInTheDocument();
  });
  it("picking a location only fills the path, and changing source clears it", async () => {
    const user = userEvent.setup();
    const fn = vi.fn(async (...args: [string, RequestInit]) => {
      expect(args[0]).toBe("/api/v1/desk/sources/pick");
      return Response.json({ location: "/example/report" });
    });
    vi.stubGlobal("fetch", fn);
    render(<SourceForm initial="grok_folder" projects={[plan]} close={vi.fn()} added={vi.fn()} />);
    const consent=screen.getByRole("checkbox",{name:/持续自动同步/});
    expect(consent).not.toBeChecked();
    expect(screen.getByText("授权手动同步")).toBeDisabled();
    await user.click(consent);
    expect(screen.getByText("开启日报检查")).toBeDisabled();
    await user.click(screen.getByText("选择文件夹"));
    await waitFor(() =>
      expect(screen.getByPlaceholderText("选择或粘贴本机完整路径")).toHaveValue("/example/report"),
    );
    expect(screen.getByText("开启日报检查")).toBeEnabled();
    await user.selectOptions(screen.getByRole("combobox"), "progress_file");
    expect(screen.getByPlaceholderText("选择或粘贴本机完整路径")).toHaveValue("");
    expect(screen.getByText("授权手动同步")).toBeDisabled();
    expect(fn).toHaveBeenCalledOnce();
  });
  it("does not send an oversize or deselected file", async () => {
    const user = userEvent.setup();
    const fn = vi.fn();
    vi.stubGlobal("fetch", fn);
    render(<ImportReport close={vi.fn()} finish={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("报告文件"), {
      target: { files: [new File([new Uint8Array(5242881)], "too-big.txt")] },
    });
    expect(screen.getByRole("alert")).toHaveTextContent("5 MiB");
    expect(screen.getByText("确认导入")).toBeDisabled();
    await user.click(screen.getByText("移除待导入文件"));
    expect(screen.queryByText("更换文件")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /选择文件/ })).toHaveFocus();
    expect(fn).not.toHaveBeenCalled();
  });
  it("preserves a selected file after a type mismatch and permits replacement", async () => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", async () =>
      Response.json({ error: { code: "unsafe_file", message: "hidden" } }, { status: 422 }),
    );
    render(<ImportReport close={vi.fn()} finish={vi.fn()} />);
    const picker = screen.getByLabelText("报告文件");
    fireEvent.change(picker, { target: { files: [new File(["wrong"], "假格式.pdf")] } });
    await user.click(screen.getByText("确认导入"));
    expect(await screen.findByRole("alert")).toHaveTextContent("真实格式");
    expect(screen.getByText(/假格式.pdf/)).toBeInTheDocument();
    fireEvent.change(picker, { target: { files: [new File(["plain"], "可读.txt")] } });
    expect(screen.getByText(/可读.txt/)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

async function tick(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}
describe("race handling", () => {
  it("discards a late search instead of overwriting current results", async () => {
    const first = Promise.withResolvers<string>();
    const { result, rerender } = renderHook(
      (q: string) => useRead(q, () => (q === "first" ? first.promise : Promise.resolve("latest"))),
      { initialProps: "first" },
    );
    await act(async () => {
      await Promise.resolve();
    });
    rerender("next");
    await waitFor(() => expect(result.current.data).toBe("latest"));
    await act(async () => {
      first.resolve("old");
      await first.promise;
    });
    expect(result.current.data).toBe("latest");
  });
  it("locks synchronously and holds a version conflict until the record is reloaded", async () => {
    const send = vi.fn(async () => {
      throw new ReadError("stale_version", 409);
    });
    const { result } = renderHook(() => useAction());
    await act(async () => {
      const { submit } = result.current;
      await Promise.all([submit(send, vi.fn()), submit(send, vi.fn())]);
    });
    expect(send).toHaveBeenCalledOnce();
    expect(result.current.blocked).toBe(true);
    await act(async () => {
      await result.current.submit(send, vi.fn());
    });
    expect(send).toHaveBeenCalledOnce();
  });
  it("uses one timer with backoff, then waits for an explicit retry", async () => {
    vi.useFakeTimers();
    const read = vi.fn().mockRejectedValue(new ReadError("offline"));
    const { result } = renderHook(() => usePolling("task", read, () => false));
    await tick(1999);
    expect(read).not.toHaveBeenCalled();
    await tick(1);
    expect(read).toHaveBeenCalledOnce();
    await tick(3999);
    expect(read).toHaveBeenCalledOnce();
    await tick(1);
    expect(read).toHaveBeenCalledTimes(2);
    await tick(7999);
    expect(read).toHaveBeenCalledTimes(2);
    await tick(1);
    expect(read).toHaveBeenCalledTimes(3);
    await tick(60000);
    expect(read).toHaveBeenCalledTimes(3);
    read.mockResolvedValue("done");
    act(() => result.current.reconnect());
    await tick();
    expect(read).toHaveBeenCalledTimes(4);
    expect(result.current.fault).toBeNull();
    await tick(30000);
    expect(read).toHaveBeenCalledTimes(4);
  });
  it("pauses when hidden and does not overlap an in-flight read on resume", async () => {
    vi.useFakeTimers();
    let hidden = true;
    vi.spyOn(document, "hidden", "get").mockImplementation(() => hidden);
    const result = Promise.withResolvers<boolean>();
    const read = vi.fn(() => result.promise);
    renderHook(() => usePolling("sync", read, () => false));
    await tick(30000);
    expect(read).not.toHaveBeenCalled();
    hidden = false;
    document.dispatchEvent(new Event("visibilitychange"));
    await tick();
    expect(read).toHaveBeenCalledOnce();
    window.dispatchEvent(new Event("online"));
    await tick(30000);
    expect(read).toHaveBeenCalledOnce();
    result.resolve(true);
    await tick(30000);
    expect(read).toHaveBeenCalledOnce();
  });
});
