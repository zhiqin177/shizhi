import { deadline } from "./management";
import type { ZodType } from "zod";
import {
  detailSchema,
  healthSchema,
  jobSchema,
  jobsSchema,
  librarySchema,
  projectList,
  readingSchema,
  sessionSchema,
  workspaceSchema,
} from "./contracts";

const problems: Record<string, string> = {
  profile_required: "请从应用归类设置中重新核对授权。",
  scan_enabled: "请先关闭扫描，再调整位置。",
  bad_invite: "邀请码不正确。请回到运行中的终端按回车，或重新复制本机邀请码。",
  date_changed: "上海日期已变，请重新核对收录时间。",
  invalid_date: "请核对起止日期，结束日期不能晚于今天。",
  invalid_grant: "读取范围有变，请重新核对来源授权。",
  outside_grant: "所选日期早于恢复授权的日期，请改选授权后的日期。",
  scan_consent_required: "请先选择位置并打开扫描开关。",
  already_classified: "这个工具已有归类或来源，请在权限管理或资料来源中核对。",
  invalid_name: "请只填写工具名称，不要包含路径、账号或凭据。",
  invalid_export: "请选择一份 JSON、JSONL 或 NDJSON 问答导出文件。",
  invalid_target: "只有项目进度需要选择一个跟进中的项目。",
  permission_required: "请先允许读取一个具体位置。",
  scope_exists: "请先撤销原有读取范围，再选择新位置。",
  login_required: "登录已过期，请重新登录。",
  rate_limited: "尝试过多，请稍等一分钟再试。",
  invalid_input: "请检查输入的内容。",
  invalid_origin: "请从本机拾知页面打开。",
  configuration: "请用本机启动入口重新打开拾知。",
  offline: "暂时连不上本机服务，请确认拾知正在运行。",
  not_found: "这条记录已不存在，返回今日看看。",
  issue_not_found: "这期简报暂时不可用，请重新读取。",
  permission_denied: "当前会话无法读取此内容。",
  stale: "数据已变化，请重新读取。",
  stale_version: "另一处已更新这条记录，未覆盖新版本。",
  timeout: "本机服务响应较慢，请重新读取。",
  demo_only: "此操作未在虚构预览中开放，资料没有变更。",
  request_too_large: "内容过长，请缩小文件或精简正文。",
  metered_disabled: "按量调用未授权，已保留本机摘录。",
  project_unverified: "请先在项目详情中选择并核验项目文件夹。",
  project_duplicate:
    "这个目录或项目已登记。请在已授权目录和已有项目中核对，避免重复添加。",
  project_root_changed:
    "授权文件夹已移动或变更。请核对后撤销旧授权，再重新选择。",
  project_selection_stale: "文件夹已变化或核对已失效，请重新选择文件夹。",
  project_list_stale:
    "项目清单已变化或失效。请从已授权应用重新识别，无需再次收录。",
  project_source_unavailable: "应用授权已变化，请重新核对资料来源。",
  project_scan_revoked: "目录授权已撤销，请重新读取记录。",
  project_bound: "文件夹或项目已有其他关联。请重新读取并核对原项目。",
  project_weak:
    "仅发现单个脚本，证据较弱。请取消勾选「加入跟进」，先保存为候选，再到项目详情核验文件夹并确认跟进。",
  project_not_selected: "没有选定项目文件夹。可重新选择，或取消本次核验。",
  project_no_source:
    "未找到项目自己的非空源文件。请重选项目根目录，只有说明、依赖或构建产物无法核验。",
  project_scan_limit: "已达到本次核验上限。请改选范围更小的项目目录。",
  project_picker_busy: "请先完成已打开的文件夹选择。",
  no_selection: "未选定位置，可重新选择或手动填写完整路径。",
  scan_unavailable: "安装位置暂不可读，仍保留上次结果。请稍后重新扫描。",
  invalid_choice: "应用或读取方式不匹配，请重新选择。",
  discovery_disabled: "请从本机个人库打开应用发现。",
  missing_history: "暂未找到匹配的本机记录，可以手动选择导出文件。",
  history_format: "未能识别当前会话格式，建议选择兼容的导出文件。",
  already_selected: "这个位置已添加，请回到已有来源查看或恢复。",
  scope_overlap: "此位置与其他来源重叠，请选择独立位置。",
  invalid_path:
    "请选择本机的单个文件或专用文件夹，避开隐藏位置、链接和宽泛目录。",
  unreadable: "读不到已选位置，请检查路径和本机权限。",
  unsupported: "请选择 PDF、DOCX、Markdown、TXT、HTML 或 CSV。",
  unsafe_file: "文件名或真实格式不符合要求，请核实类型并使用简单的文件名。",
  too_large: "文件上限 5 MiB，提取文字最多 12 万字。请拆分后导入。",
  invalid_text: "文件结构或文字编码无法识别。纯文本请另存为 UTF-8。",
  empty: "未提取到文字。扫描件请先转为可搜索的文字。",
  sensitive: "检测到疑似凭据，请移除后再试。",
  unsafe_content: "请移除疑似凭据，并检查单行字段是否含有换行。",
  empty_body: "正文不能留空。",
  invalid_category: "研究问答不能修改为报告。",
  not_followed: "请先在项目跟进中选择跟进，再操作。",
  no_change: "没有字段发生变化。",
  empty_edit: "请修改内容后再保存。",
  review_closed: "项目或建议已变化，请重新读取。",
  stale_preview: "内容或配置已变化，请重新核对当前版本。",
  invalid_endpoint: "请填写公开的 HTTPS 基础地址，不能含账号、密钥或查询参数。",
  invalid_setting: "配置中含有不支持的字符。",
  key_required: "首次配置或更换地址，请重新输入密钥。",
  secret_in_metadata: "密钥只能填写在专用密码框中。",
  busy: "当前有任务正在处理，请稍后再试。",
  paused: "来源或项目已暂停，请重新读取。",
  already_syncing: "该来源正在同步，请回查最近的任务。",
  api_disabled: "请先保存并启用自填 API。",
  pair_active: "已有配对等待确认。请刷新后查看或取消原配对。",
  pair_closed: "此配对已结束或还未扫码。请重新核对申请。",
  pair_locked: "核对次数已用完，请重新生成二维码。",
  reader_disabled: "本次未开启手机阅读入口。",
  invalid_label: "请填写简单的设备名称，不要包含凭据。",
  wrong_digits: "与手机显示的六位数字不一致，请核对后再试。",
  archived: "原日报已更新，请回到列表查看当前资料。",
  empty_preferences: "没有已保存的偏好，请先重新读取。",
  mixed_version: "请只保留同一版本的依据，不要混用评测。",
  wrong_version: "版本与原文不符，请核对原始记录。",
  wrong_role: "请核对原文链接和证据类别。",
  missing_version: "请重新打开原文，核对版本。",
  vectors_unavailable:
    "本机中文句向量不可用或已更新，请到模型偏好重新确认，或选择全文检索和逐问补查。",
  model_not_ready: "模型暂不可用，请在模型与服务中核对偏好。",
  check_required: "请先在模型与授权中核对账号与额度。",
  skill_inactive: "所属类别已停用或版本已变化，请重新核对。",
  author_busy: "待处理的预览较多，请先关闭旧预览。",
  author_failed: "助写未能完成，未自动重发。",
  voice_busy: "正处理另一段语音，请稍后再试。",
  probe_auth: "服务商拒绝了密钥或模型权限，请核对配置。",
  probe_confirmation: "测试会调用一次模型，请先在「权限管理」允许按量调用。",
  probe_limit: "服务商额度不足或请求过多，请稍后再试。",
  probe_address: "无法连接该地址，请核对 HTTPS 地址。",
  probe_directory: "未取得模型列表，可直接填写服务商提供的模型标识。",
  probe_response: "模型没有完整答对测试短句，请核对型号或服务。",
  probe_unavailable: "服务未正确响应，请核对地址与模型标识。未自动重试。",
  voice_key_required: "请填写百炼北京地域的千问语音专用密钥。",
  voice_key_invalid: "请核对千问语音密钥，不能与文本接口共用。",
  qwen_unavailable: "千问未返回有效结果，请核对北京地域的语音密钥与权限。",
  voice_test_failed:
    "没能正确转写测试短句，原设置未变。请核对模型是否支持音频输入。",
  voice_model_unavailable: "模型未返回可用的转写。请核对音频输入能力和连接。",
  voice_sample_unavailable: "本机无法生成验证短句，请检查系统的中文语音。",
  voice_fallback_failed: "模型和本机转写都未能完成，请改用文字。",
  voice_route_disabled: "请核对语音模型、接口和按量调用权限。",
  composer_model_failed: "模型没有返回可核对的回答。草稿已保留，未自动重发。",
  skill_local: "个人研究及项目只可在本机使用。",
  skill_question_changed: "此 Skill 需要使用保存的研究问题。",
  skill_scope: "项目与进度只查所选项目，请先移除其他材料。",
  order_scope:
    "仅限 API 对话和本次公开附件的 2 至 6 条节选，未附加原文或项目。",
  order_failed: "节选排序失败，没有继续发送给对话模型。未自动重试。",
  service_limit: "已达到接口数量上限，请先移除不再使用的接口。",
  unsafe_config: "本机接口配置暂不可用，请重新核对。",
  vision_local: "尚未选用图像模型，原图留在本机。",
  vision_failed: "无法核对图像模型返回的结果，未自动重试。",
  attachment_expired: "附件已过期，请移除后重新选择。",
  file_busy: "临时附件过多，请先移除不用的文件。",
  voice_device:
    "当前页面无法使用麦克风。请从电脑正式版的今日阅读打开，或改用文字。",
  voice_page:
    "这个页面没有麦克风访问权限。可在新标签中打开今日阅读，保留当前草稿。",
  voice_off: "语音权限已变化，已停止本次输入。请重新确认。",
  voice_invalid: "暂时不能核对本机语音设置，语音输入已暂停。",
  voice_format:
    "语音格式或转写内容不符合要求。请说一句简短的问题，不要包含凭据。",
  voice_empty: "没有听清，请重新说一次或改用文字。",
  voice_unavailable:
    "本机中文转写不可用。请检查浏览器已安装的中文识别能力，或在 macOS 26 上使用已安装的中文听写资源。可随时改用文字。",
  restricted_mode: "此入口只在本机正式版开放。",
  unexpected: "暂时无法读取，请稍后再试。",
};
export class ReadError extends Error {
  constructor(
    readonly code: string,
    readonly status = 0,
    readonly explicitCode = false,
  ) {
    super(Object.hasOwn(problems, code) ? problems[code] : problems.unexpected);
  }
  get unauthorized() {
    return this.status === 401 || this.status === 403;
  }
}

export function explain(error: unknown) {
  return error instanceof ReadError ? error : new ReadError("unexpected");
}

function fromStatus(status: number, value: unknown) {
  const fault =
    value && typeof value === "object" && "error" in value ? value.error : null;
  const code =
    fault && typeof fault === "object" && "code" in fault ? fault.code : "";
  if (typeof code === "string" && Object.hasOwn(problems, code))
    return new ReadError(code, status, true);
  const map: Record<number, string> = {
    401: "login_required",
    403: "permission_denied",
    404: "not_found",
    409: "stale",
    413: "invalid_input",
    415: "invalid_input",
    422: "invalid_input",
    429: "rate_limited",
    503: "offline",
  };
  return new ReadError(map[status] ?? "unexpected", status);
}

const events: {
  time: number;
  page: string;
  code: string;
  status: number;
  task?: string;
  recoverable: boolean;
  version: string;
}[] = [];
export function recentErrors() {
  return events.slice();
}

export async function call<T>(
  path: string,
  schema: ZodType<T>,
  signal?: AbortSignal,
  method = "GET",
  data?: object,
): Promise<T> {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  const timer = setTimeout(
    cancel,
    deadline(path.replace(/^desk\//, ""), method) + 1000,
  );
  signal?.addEventListener("abort", cancel, { once: true });
  try {
    if (signal?.aborted) throw new DOMException("Stopped", "AbortError");
    const response = await fetch("/api/v1/" + path, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      referrerPolicy: "no-referrer",
      signal: controller.signal,
      ...(data && {
        headers: { "Content-Type": "application/json", "X-Shizhi-Action": "1" },
        body: JSON.stringify(data),
      }),
    });
    let result: unknown;
    try {
      result = await response.json();
    } catch {
      throw new ReadError("stale", response.status);
    }
    if (!response.ok) throw fromStatus(response.status, result);
    const parsed = schema.safeParse(result);
    if (!parsed.success) throw new ReadError("stale", response.status);
    return parsed.data;
  } catch (error) {
    if (signal?.aborted) throw error;
    const clean =
      error instanceof ReadError
        ? error
        : new ReadError(controller.signal.aborted ? "timeout" : "offline");
    // An in-memory diagnostic ring contains no URLs, request bodies or response text.
    events.push({
      time: Date.now(),
      page:
        /^\/(login|projects|sources|library|models|devices|briefs|news|preferences|bookmarks|methods)(?:\/|$)/.exec(
          location.pathname,
        )?.[1] ?? "today",
      task: /^(?:desk\/)?(?:jobs|sync-runs)\/([0-9a-f]{32})(?:\/confirm)?$/.exec(
        path,
      )?.[1],
      code: clean.code,
      status: clean.status,
      recoverable: !clean.unauthorized,
      version: "2.0.0+rc12",
    });
    if (events.length > 10) events.shift();
    throw clean;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", cancel);
  }
}

export const client = {
  health: (s?: AbortSignal) => call("health", healthSchema, s),
  session: (s?: AbortSignal) => call("session/status", sessionSchema, s),
  login: (code: string) =>
    call("session", sessionSchema, undefined, "POST", { invite_code: code }),
  logout: () => call("session", sessionSchema, undefined, "DELETE", {}),
  workspace: (s?: AbortSignal) => call("workspace", workspaceSchema, s),
  projects: (s?: AbortSignal) => call("projects", projectList, s),
  library: (s?: AbortSignal) =>
    call("library?limit=12&readable_only=true", librarySchema, s),
  detail: (id: string, s?: AbortSignal) =>
    call("library/" + id, detailSchema, s),
  live: (s?: AbortSignal) => call("briefs", readingSchema, s),
  issue: (cutoff: number, s?: AbortSignal, offset = 0, newsOffset = 0) =>
    call(
      "briefs?cutoff=" +
        cutoff +
        "&offset=" +
        offset +
        "&news_offset=" +
        newsOffset,
      readingSchema,
      s,
    ),
  jobs: (s?: AbortSignal) => call("jobs?limit=1", jobsSchema, s),
  job: (id: string, s?: AbortSignal) => call("jobs/" + id, jobSchema, s),
};
