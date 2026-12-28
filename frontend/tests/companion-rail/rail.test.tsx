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
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import {
  CompanionRail,
  type CompanionRailProps,
} from "@/components/companion-rail";
import {
  another,
  current,
  empty,
  failure,
  key,
  pin,
  quote,
  sampleTopic,
  success,
  topics,
} from "./samples";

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
  vi.restoreAllMocks();
});

const defaults: CompanionRailProps = { sessionKey: 1, page: "today" };
const send = "向伴读提问";
const voice = "语音示例，语音助手，不录音";
const q = "原句在哪？";
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const click = (name: string | RegExp) => fireEvent.click(button(name));
const field = () => screen.getByRole("textbox");
const write = (value: string) =>
  fireEvent.change(field(), { target: { value } });

function mount(
  responses: (Response | Promise<Response>)[],
  props: Partial<CompanionRailProps> = {},
) {
  const fetch = vi.fn();
  for (const response of responses) fetch.mockResolvedValueOnce(response);
  vi.stubGlobal("fetch", fetch);
  const original = { ...defaults, ...props };
  const view = render(<CompanionRail {...original} />);
  return {
    fetch,
    unmount: view.unmount,
    update: (patch: Partial<CompanionRailProps>) =>
      view.rerender(<CompanionRail {...original} {...patch} />),
    post: (index = 1) => JSON.parse(fetch.mock.calls[index][1].body),
  };
}
function pending() {
  let reply!: (res: Response) => void;
  const promise = new Promise<Response>((done) => {
    reply = done;
  });
  return { promise, reply };
}
async function ready() {
  await waitFor(() => expect(button("切换会话")).toBeEnabled());
}

describe("示例、真实文字与范围", () => {
  it("首次打开今日只恢复一次，不自动搜索或建会话", async () => {
    const { fetch } = mount([success(empty)]);
    await ready();
    expect(screen.getByRole("heading", { name: "语音助手" })).toBeVisible();
    expect(field()).toHaveAttribute("readonly");
    expect(button(send)).toBeDisabled();
    expect(screen.queryByRole("button", { name: /查本机资料库/ })).toBeNull();
    click("新会话");
    expect(fetch).toHaveBeenCalledOnce();
    expect(fetch.mock.calls[0][0]).toBe(
      "/api/v1/desk/reading/space/sessions/current",
    );
  });
  it("从新会话示例问题进入语音演练，退出后没有真实问题或记录", async () => {
    const { fetch } = mount([success(empty)], { allowLibraryLookup: true });
    await ready();
    expect(
      screen.getByRole("heading", { name: "从一处原文开始" }),
    ).toBeVisible();
    click(/示例.*扫描件也能回查脚注/);
    expect(screen.getByRole("dialog")).toHaveTextContent("本次为示例演练");
    click("关闭");
    expect(field()).toHaveValue("");
    expect(button(send)).toBeDisabled();
    expect(fetch).toHaveBeenCalledOnce();
  });
  it("网关未接入时仍可演练，所有步骤都没有网络写入", async () => {
    const { fetch } = mount([failure(404)]);
    expect(await screen.findByRole("alert")).toHaveTextContent("未接通");
    expect(button(send)).toBeDisabled();
    expect(button("新会话")).toBeDisabled();
    click(voice);
    expect(screen.getByText(/不调用麦克风，不录音/)).toBeVisible();
    click("试用语音示例");
    expect(screen.getByText(/模拟转写/)).toBeVisible();
    click("换一句示例");
    fireEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: send }),
    );
    expect(screen.getByText(/未调用模型/)).toBeVisible();
    click(/视界笔记/);
    expect(screen.getByText(/虚构样刊/)).toBeVisible();
    click("继续追问");
    click("关闭");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(fetch).toHaveBeenCalledOnce();
  });
  it("未确认的选段不能直接当正文发送", async () => {
    const { fetch } = mount([success(empty)], {
      pin: { ...pin, id: "任意正文" },
    });
    await ready();
    expect(screen.getByRole("alert")).toHaveTextContent("选段信息不完整");
    write(q);
    expect(field()).toHaveValue("");
    expect(button(send)).toBeDisabled();
    expect(fetch).toHaveBeenCalledOnce();
  });
  it("转写每次编辑后撤销确认，回车无效，示例不挪用草稿", async () => {
    const { fetch, post } = mount([success(empty), success(current())], {
      pin,
      page: "reading",
    });
    await ready();
    click("粘贴转写");
    write("有误问题");
    fireEvent.click(screen.getByRole("checkbox"));
    write(q);
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    expect(button("确认转写并提问")).toBeDisabled();
    expect(button("改用文字")).toBeDisabled();
    click(voice);
    click("试用语音示例");
    expect(screen.getByRole("dialog")).not.toHaveTextContent(q);
    click("关闭窗口");
    expect(field()).toHaveValue(q);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.keyDown(field(), { key: "Enter" });
    expect(fetch).toHaveBeenCalledOnce();
    click("确认转写并提问");
    expect(await screen.findByText(quote)).toBeVisible();
    expect(post()).toMatchObject({
      mode: "transcript",
      transcript_confirmed: true,
      question: q,
      pin_id: pin.id,
    });
    expect(field()).toHaveValue("");
  });
  it("中文候选确认、组合键和长按不触发，发送至多一次", async () => {
    const wait = pending();
    const { fetch } = mount([success(empty), wait.promise], { pin });
    await ready();
    write(q);
    for (const event of [
      { isComposing: true },
      { keyCode: 229 },
      { repeat: true },
      { shiftKey: true },
      { ctrlKey: true },
      { altKey: true },
      { metaKey: true },
    ]) {
      fireEvent.keyDown(field(), { key: "Enter", ...event });
    }
    expect(fetch).toHaveBeenCalledOnce();
    fireEvent.keyDown(field(), { key: "Enter" });
    fireEvent.keyDown(field(), { key: "Enter" });
    click(send);
    expect(fetch).toHaveBeenCalledTimes(2);
    await act(async () => wait.reply(success(current())));
    expect(await screen.findByText(quote)).toBeVisible();
  });
  it("输入时更换文章仍锁定首段，再明确切换到第二段", async () => {
    const { fetch, post, update } = mount(
      [success(empty), success(current())],
      { pin },
    );
    await ready();
    write(q);
    update({ page: "reading", pin: another });
    expect(screen.getByText(/仍关联/)).toBeVisible();
    expect(button("新会话")).toBeDisabled();
    click(send);
    await screen.findByText(quote);
    expect(post().pin_id).toBe(pin.id);
    click(/改问当前选段/);
    expect(screen.getByText("本段 · 另一段")).toBeVisible();
    expect(screen.queryByText(quote)).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(2);
  });
  it("同一选段版本更新后旧问题不可发送", async () => {
    const { update, fetch } = mount([success(empty)], { pin });
    await ready();
    write(q);
    update({ pin: { ...pin, version: 2 } });
    expect(button(send)).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("版本已变化");
    click("清空草稿");
    expect(field()).not.toHaveAttribute("readonly");
    expect(fetch).toHaveBeenCalledOnce();
  });
  it("单次查证需显式进入，切换正文暂停，回到今日仍保持原范围", async () => {
    const result = {
      schema_version: "library.ask.v1",
      status: "empty",
      message: "未找到可核对的原文。",
      queries: [q],
      items: [],
      truncated: false,
    };
    const { post, update, fetch } = mount(
      [success(current()), success(result)],
      { allowLibraryLookup: true },
    );
    await ready();
    click(/查本机资料库/);
    write(q);
    update({ pin: another, page: "reading" });
    expect(button("查证问题")).toBeDisabled();
    expect(screen.getByText(/查证草稿/)).toBeVisible();
    expect(fetch).toHaveBeenCalledOnce();
    update({ page: "today" });
    click("查证问题");
    expect(await screen.findByText(result.message)).toBeVisible();
    expect(post()).toEqual({ q });
    expect(screen.queryByText(quote)).toBeNull();
    click("回到会话");
    expect(screen.getByText(quote)).toBeVisible();
  });
});

describe("恢复、失效与并发保护", () => {
  it.each([401, 403])(
    "收到 %d 清空旧会话和草稿，并通知宿主",
    async (status) => {
      const onAccessLost = vi.fn();
      const { fetch } = mount([success(current()), failure(status)], {
        pin,
        onAccessLost,
      });
      await ready();
      write("刚写的追问");
      click(send);
      expect(await screen.findByRole("alert")).toHaveTextContent("权限已失效");
      expect(screen.queryByText(quote)).toBeNull();
      expect(screen.queryByText(q)).toBeNull();
      expect(screen.queryByText(/虚构手记/)).toBeNull();
      expect(field()).toHaveValue("");
      expect(button(send)).toBeDisabled();
      expect(screen.queryByText("重新读取")).toBeNull();
      expect(onAccessLost).toHaveBeenCalledOnce();
      expect(onAccessLost.mock.calls[0][0]).toMatchObject({ status });
      expect(fetch).toHaveBeenCalledTimes(2);
    },
  );
  it("宿主更换登录身份时取消请求，旧账号的迟到回复不落入新账号", async () => {
    const wait = pending();
    const { fetch, update } = mount(
      [success(empty), wait.promise, success(empty)],
      { pin },
    );
    await ready();
    write(q);
    click(send);
    const signal: AbortSignal = fetch.mock.calls[1][1].signal;
    expect(signal.aborted).toBe(false);
    update({ sessionKey: "second", pin: null });
    expect(signal.aborted).toBe(true);
    await ready();
    await act(async () => wait.reply(success(current())));
    expect(field()).toHaveValue("");
    expect(screen.queryByText(quote)).toBeNull();
    expect(screen.queryByText("虚构手记")).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(3);
  });
  it("服务中断后不重试写入，重读发现已保存则冻结旧稿", async () => {
    const { fetch } = mount(
      [success(empty), failure(503), success(current())],
      { pin },
    );
    await ready();
    write(q);
    click(send);
    expect(await screen.findByRole("alert")).toHaveTextContent("避免重复提问");
    expect(screen.queryByText("不得展示内部报错")).toBeNull();
    expect(button(send)).toBeDisabled();
    expect(field()).toHaveValue(q);
    click("重新读取");
    await screen.findByText(quote);
    expect(screen.getByRole("alert")).toHaveTextContent("版本已变化");
    expect(button(send)).toBeDisabled();
    click("清空草稿");
    expect(field()).toHaveValue("");
    expect(fetch.mock.calls.map((c) => c[1].method)).toEqual([
      "GET",
      "POST",
      "GET",
    ]);
  });
  it("重读不把原本准备新建的问题改为旧会话追问", async () => {
    const { post } = mount(
      [success(current()), failure(503), success(current()), failure(422)],
      { pin: another },
    );
    await ready();
    click("新会话");
    write(q);
    click(send);
    await screen.findByRole("alert");
    click("重新读取");
    await waitFor(() => expect(button(send)).toBeEnabled());
    expect(screen.queryByText(quote)).toBeNull();
    expect(screen.getByText("本段 · 另一段")).toBeVisible();
    click(send);
    await screen.findByRole("alert");
    expect(post(3).pin_id).toBe(another.id);
    expect(post(3)).not.toHaveProperty("dialogue_id");
  });
  it("拒绝写入后需再次核对转写", async () => {
    mount([success(empty), failure(422)], { pin });
    await ready();
    click("粘贴转写");
    write(q);
    fireEvent.click(screen.getByRole("checkbox"));
    click("确认转写并提问");
    expect(await screen.findByRole("alert")).toHaveTextContent("请核对");
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    expect(button("确认转写并提问")).toBeDisabled();
    expect(field()).toHaveValue(q);
  });
  it("服务端已有草稿时只允许按原样主动确认或开新会话", async () => {
    const d = current();
    d.dialogue!.has_draft = true;
    d.dialogue!.draft = "已有草稿";
    const { fetch } = mount([success(d)], { pin });
    await ready();
    expect(field()).toHaveValue("已有草稿");
    expect(field()).toHaveAttribute("readonly");
    write(q);
    fireEvent.keyDown(field(), { key: "Enter" });
    expect(field()).toHaveValue("已有草稿");
    expect(fetch).toHaveBeenCalledOnce();
    click("新会话");
    expect(field()).toHaveValue("");
    expect(field()).not.toHaveAttribute("readonly");
    click("回到会话");
    expect(field()).toHaveValue("已有草稿");
  });
  it("打开原文前按当前版本再读，失配时不跳转", async () => {
    const onLocate = vi.fn();
    const { fetch } = mount([success(current()), success(current(2))], {
      onLocate,
    });
    await ready();
    click(/查证原句/);
    expect(await screen.findByRole("alert")).toHaveTextContent("重新读取");
    expect(onLocate).not.toHaveBeenCalled();
    expect(screen.queryByText(quote)).toBeNull();
    expect(fetch).toHaveBeenCalledTimes(2);
  });
  it("不能精准定位时让宿主拒绝跳转，不猜测第一处", async () => {
    const onLocate = vi.fn().mockResolvedValue(false);
    mount([success(current()), success(current())], { onLocate });
    await ready();
    click(/查证原句/);
    await screen.findByRole("alert");
    expect(onLocate).toHaveBeenCalledWith(
      expect.objectContaining({
        entryId: key(1),
        editionId: key(2),
        start: 5,
        end: 8,
        utf16Start: 6,
        utf16End: 9,
        quote,
      }),
      expect.any(AbortSignal),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  it("没有宿主回调时展示已核对的确切范围，翻页不改变会话", async () => {
    const { fetch } = mount([
      success(current(21)),
      success(current(21, 20)),
      success(current(21, 20)),
      success(current(21)),
    ]);
    await ready();
    expect(screen.getAllByText(quote)).toHaveLength(20);
    click("查看更早的对话");
    await screen.findByText("查看较新的对话");
    expect(screen.getAllByText(quote)).toHaveLength(1);
    click(/查证原句/);
    expect(await screen.findByRole("dialog")).toHaveTextContent("第 6 至 8 字");
    click("回到阅读");
    click("查看较新的对话");
    await screen.findByText("查看更早的对话");
    expect(screen.getAllByText(quote)).toHaveLength(20);
    expect(fetch.mock.calls.every((c) => c[1].method === "GET")).toBe(true);
  });
  it("当前资料已撤回时可换到可用的其他会话，隐藏失效标题", async () => {
    const other = {
      ...topics,
      items: [
        {
          ...sampleTopic,
          id: key(8),
          current: true,
          title: "不再显示的题目",
          available: false,
        },
        sampleTopic,
      ],
    };
    const { fetch, post } = mount([
      failure(409),
      success(other),
      success(other),
      success(current()),
    ]);
    await ready();
    expect(screen.getByRole("alert")).toHaveTextContent("原文已变化");
    click("切换会话");
    const panel = within(await screen.findByRole("dialog"));
    expect(panel.queryByText("不再显示的题目")).toBeNull();
    expect(panel.getByRole("button", { name: /原文已变化/ })).toBeDisabled();
    fireEvent.click(panel.getByRole("button", { name: /原句在哪/ }));
    expect(await screen.findByText(quote)).toBeVisible();
    expect(fetch.mock.calls[3][0]).toMatch(/sessions\/open$/);
    expect(post(3)).toEqual({
      confirm: true,
      version: 1,
      dialogue_id: key(4),
      dialogue_version: 2,
    });
  });
  it("再次选择当前会话只读刷新，不重复切换", async () => {
    const repeated = {
      ...topics,
      version: 2,
      items: [{ ...sampleTopic, current: true }],
    };
    const { fetch } = mount([
      success(current()),
      success(repeated),
      success(current()),
    ]);
    await ready();
    click("切换会话");
    fireEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", {
        name: /当前/,
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(fetch.mock.calls.map((c) => c[1].method)).toEqual([
      "GET",
      "GET",
      "GET",
    ]);
  });
});
