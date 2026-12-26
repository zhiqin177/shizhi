import "@testing-library/jest-dom/vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { DeviceAccess } from "@/components/device-access";
import { DevicesPage } from "@/components/devices";
import type { Device } from "@/lib/journal";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(location.search),
}));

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
  vi.unstubAllGlobals();
});

const phone: Device = {
  id: "a".repeat(32),
  label: "随身机",
  state: "active",
  created_at: 1770000000000,
  expires_at: 1890000000000,
  revoked_at: null,
};
const other = { ...phone, id: "b".repeat(32), label: "备用机" };
const root = "/api/v1/journal/phones";
const path = root + "/" + phone.id + "/scope";
const scope = {
  schema_version: "phone.scope.v1",
  public_news: true,
  research: true,
  projects: false,
  legacy: false,
  version: 3,
  summaries: [
    {
      id: "c".repeat(32),
      kind: "research",
      source_id: "d".repeat(32),
      source_version: 1,
      summary: "只给随身机的摘要",
    },
  ],
};
const empty = { ...scope, research: false, summaries: [] };

function popup(device = phone, refreshDevices = vi.fn()) {
  return (
    <DeviceAccess
      device={device}
      close={vi.fn()}
      refreshDevices={refreshDevices}
    />
  );
}
function button(name: string) {
  return screen.getByRole("button", { name });
}

it("only active pairings have management actions, even when no new pairing is available", async () => {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push(init.method + " " + url);
    if (url === "/api/v1/workspace")
      return Response.json({ demonstration: false });
    if (url === root)
      return Response.json({
        mode: "disabled",
        url: null,
        grant: null,
        devices: [
          phone,
          { ...other, state: "expired", expires_at: 1771000000000 },
          {
            ...other,
            id: "f".repeat(32),
            label: "已停用手机",
            state: "revoked",
            revoked_at: 1771000000000,
          },
        ],
      });
    if (url === path) return Response.json(scope);
    throw new Error("Unexpected operation");
  });
  render(<DevicesPage />);
  await screen.findByText("随身机");
  for (const name of ["备用机", "已停用手机"]) {
    const row = screen.getByText(name).closest<HTMLElement>(".device-row")!;
    expect(within(row).queryByRole("button")).toBeNull();
  }
  expect(calls).toEqual(["GET /api/v1/workspace", "GET " + root]);
  fireEvent.click(button("可见内容"));
  await screen.findByText("只给随身机的摘要");
  expect(calls.slice(2)).toEqual(["GET " + path]);
});

it.each([404, 409])(
  "drops an expired pairing after a %i and offers a list refresh without writes",
  async (status) => {
    const read = vi
      .fn()
      .mockResolvedValueOnce(Response.json(scope))
      .mockResolvedValueOnce(
        Response.json(
          { error: { code: "pair_closed", message: "closed" } },
          { status },
        ),
      );
    vi.stubGlobal("fetch", read);
    const refresh = vi.fn();
    render(popup(phone, refresh));
    // The fetched panel replaces the loading dialog. Wait for showModal
    // before interacting, since its text is present even while it is closed.
    const reread = await screen.findByRole("button", { name: "重新读取" });
    expect(screen.getByText("只给随身机的摘要")).toBeVisible();
    fireEvent.click(reread);
    expect(await screen.findByRole("alert")).toHaveTextContent("撤销或过期");
    expect(screen.queryByText("只给随身机的摘要")).toBeNull();
    expect(screen.queryByText("调整可见范围")).toBeNull();
    fireEvent.click(button("刷新设备列表"));
    expect(refresh).toHaveBeenCalledOnce();
    expect(
      read.mock.calls.map(([url, init]) => init.method + " " + url),
    ).toEqual(["GET " + path, "GET " + path]);
  },
);

it("discards a late response after switching to another phone", async () => {
  let resolve!: (r: Response) => void;
  const late = new Promise<Response>((done) => {
    resolve = done;
  });
  const read = vi
    .fn()
    .mockReturnValueOnce(late)
    .mockResolvedValueOnce(Response.json(empty));
  vi.stubGlobal("fetch", read);
  const { rerender } = render(popup());
  await waitFor(() => expect(read).toHaveBeenCalledOnce());
  rerender(popup(other));
  await screen.findByText("备用机");
  expect(read.mock.calls[0][1].signal.aborted).toBe(true);
  await act(async () => {
    resolve(Response.json(scope));
    await late;
  });
  expect(screen.queryByText("只给随身机的摘要")).toBeNull();
  expect(screen.queryByText("随身机")).toBeNull();
  expect(screen.getByText("备用机")).toBeVisible();
  expect(read.mock.calls.map(([url]) => url)).toEqual([
    path,
    root + "/" + other.id + "/scope",
  ]);
});

it("requires a consistent reread before displaying any card after a version change", async () => {
  const read = vi
    .fn()
    .mockResolvedValueOnce(Response.json({ ...scope, projects: true }))
    .mockResolvedValueOnce(
      Response.json({
        schema_version: "phone.progress.v1",
        version: 4,
        items: [],
      }),
    )
    .mockResolvedValueOnce(Response.json({ ...empty, version: 4 }));
  vi.stubGlobal("fetch", read);
  render(popup());
  expect(await screen.findByRole("alert")).toHaveTextContent("数据已变化");
  expect(screen.queryByText("只给随身机的摘要")).toBeNull();
  expect(screen.queryByText("添加项目进度")).toBeNull();
  fireEvent.click(button("重新读取"));
  await screen.findByText("调整可见范围");
  expect(screen.queryByText("只给随身机的摘要")).toBeNull();
  expect(read.mock.calls.map(([url]) => url)).toEqual([
    path,
    path + "/progress",
    path,
  ]);
});

it("keeps an unconfirmed change local while away and rejects a stale save without resubmitting", async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(Response.json(scope))
    .mockResolvedValueOnce(
      Response.json(
        { error: { code: "stale_version", message: "changed" } },
        { status: 409 },
      ),
    )
    .mockResolvedValueOnce(Response.json({ ...empty, version: 4 }));
  vi.stubGlobal("fetch", fetcher);
  render(popup());
  await screen.findByText("只给随身机的摘要");
  fireEvent.click(
    await screen.findByRole("button", { name: "全部关闭并撤下" }),
  );
  expect(screen.getByText("只给随身机的摘要")).toBeVisible();
  fireEvent(document, new Event("visibilitychange"));
  expect(fetcher).toHaveBeenCalledOnce();
  fireEvent.click(button("确认全部关闭"));
  expect(await screen.findByRole("alert")).toHaveTextContent("未覆盖新版本");
  expect(button("确认全部关闭")).toBeDisabled();
  fireEvent.click(button("确认全部关闭"));
  fireEvent.click(button("重新读取"));
  await screen.findByText("调整可见范围");
  expect(screen.queryByText("只给随身机的摘要")).toBeNull();
  expect(fetcher.mock.calls.map(([, init]) => init.method)).toEqual([
    "GET",
    "PUT",
    "GET",
  ]);
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({
    version: 3,
    confirm: true,
    public_news: false,
    research: false,
    projects: false,
  });
});
