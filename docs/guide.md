# 拾知 V2.0 使用指南

[中文首页](../README.md) · [English](../README.en.md) · [版本记录](../CHANGELOG.md) · [下载源码](https://github.com/zhiqin177/shizhi/archive/refs/tags/v2.0.0.zip)

第一次用，先打开[安装与试用](../README.md#快速开始)。已经用过 V1，请先看[升级步骤](#从-v1-升级)。以下操作以 Mac 为例，命令都从项目根目录执行。

## 先选资料库

先打开终端，进入 [V2.0 项目目录](../README.md#快速开始)。以下脚本都用 `backend/.venv/bin/python` 运行。例如，运行 `backend/.venv/bin/python scripts/demo_today.py` 即可打开带虚构资料的桌面。

### 体验完整桌面

先完成桌面构建。两个演示入口分别使用临时目录，正常退出后清理。

- **阅读和项目**　`scripts/demo_today.py` 可以核对进度、查资料、看午报。
- **配对和简报**　`scripts/demo_journal.py` 在本机连接电脑和只读手机页，能看午报和晚报。
- **个人工作台**　`scripts/launch.py --auto-port` 打开自己的资料库，默认使用 `data/` 和 `backend/.env`。

### 只安装了 Python 依赖

下面三个入口使用各自的演示目录。具体操作见[轻量试读](#轻量试读)。

- **今日与来源**　`scripts/demo_organizer.py --port 0` 使用 `data/home-2-5/`。模拟收件频率保存在当前浏览器。
- **文内问答**　`scripts/demo_reading.py --port 0` 使用 `data/reading-2-5/`，按浏览器会话区分。
- **项目演练**　`scripts/demo_workspace.py` 在 `data/fictional-workspace/` 展示虚构清单和建议冲突。

一次运行一个入口，正常退出用 `Ctrl+C`。不同本机端口可能共享浏览器 Cookie，隔离不同用户时请使用独立系统账户和浏览器配置。

## 从 V1 升级

1. 停止 V1 的桌面和收件进程。把整个 `data/` 与 `backend/.env` 一起备份到仅自己能读取的位置。用过 `SHIZHI_INSTANCE_DIR` 时，备份该目录里的 `data/` 与 `.env`。
2. 将 [V2.0 源码](https://github.com/zhiqin177/shizhi/archive/refs/tags/v2.0.0.zip) 解压到另一个空文件夹，按首页安装和构建。先运行临时桌面体验，退出后再迁移个人资料。
3. 在 V2 首次打开个人库之前，把备份的副本放回相同的相对位置。曾指定实例目录的，请改用另一份完整目录副本。不要覆盖已经写入资料的目录，也不要让两个版本同时打开同一库。
4. 运行 `backend/.venv/bin/python scripts/launch.py --auto-port`。核对知识库条目、项目期限和手机权限。需要退回时，关闭 V2，用 V1 打开保留的旧副本。回到旧副本看不到后来在 V2 新做的改动。

## 连续阅读与查证

在桌面演练里选「连续阅读」，按类别或日期找资料。打开一篇后可以读相邻篇，返回列表时核对原位置。点「跨资料查证」里的输入框，试试下列问题。

1. 输入 `首字延迟`。独立评测中的 12 段录音和地铁体验来自不同记录。
2. 输入 `弦音 2.0 的首字延迟是多少？`。屏幕会显示「只有部分依据」，原句保留 220 毫秒和未测嘈杂环境的说明。
3. 输入 `甲模型首字延迟是多少？`。回到同一段录音的对比记录，能分清甲、乙两项数值。

查找依据时请带上对象、版本或原文里的词。表述差异很大时可能漏查，结果不全时先缩短检索词，再核对引用和材料版本。库中没有可核对依据时，请保留问题。

在个人库「知识库 → 导入报告」选择一份新建的测试文档，点「确认导入」。例如可以保存以下两段到一个 UTF-8 Markdown 文件中。

> 每条摘记都保留来源、版本和所选原句。
>
> 地图更新后，回到旧摘记仍能查看当时的路线说明。

从「连续阅读」打开这份文档，选中第一句，点「记住这句」，写一条摘记并保存。输入「每条摘记都保留什么？」并确认选文，再追问「这句话的原文是什么？」。退出并重开工作台，通过摘记和伴读记录分别回到引用位置。伴读接受已核对的转写文字。此入口使用本机文本，不会录音。

![选文、提问、原句和引用位置](images/reading.png)

## 项目核对

在桌面演练点「今日 → 复核 12 段录音的说话人标签 → 核对进度与历史」。核对 12 月 25 日与 27 日两份日期。修改截止日时只处理期限，修改进度时另行决定下一步。遇到其他窗口先保存的情况，重新读取后再核对。旧简报仍按当时出刊内容显示。

![当前安排和建议期限并列核对](images/plan.png)

## 手机授权

运行 `backend/.venv/bin/python scripts/demo_journal.py`。这个入口只在电脑上开两个窗口，不要求物理手机。

1. 在桌面打开「手机访问」，填写设备名称，点「生成配对二维码 → 打开手机预览」。在原桌面输入预览页显示的六位数字并点「确认配对」。配对链接与数字只用于这一次操作，请勿分享。
2. 新设备先看「今日阅读」。从底栏打开「项目进度」，默认应为空。点「简报」查看晚报或往期。搜索限于手机已加载的内容，可向前继续读。
3. 在电脑的设备行点「可见内容」。研究、项目需先打开相应类别，再逐条核对并确认脱敏后的文字。请用自己的话概括，避免带入原文、姓名或地址。项目下一步和截止日分别确认。手机显示「未提供」时，不能据此判断电脑是否设置了期限。
4. 可单条撤下、关闭一类，或撤销整台设备。手机在下次联网核对时更新，前台核对通常约每 18 秒一次，可以手动刷新。离线设备没有即时推送。撤销整台设备后再次访问需重新配对。

| 默认资讯 | 已确认的进度 | 深色模式下的历程入口 |
| :---: | :---: | :---: |
| ![虚构资讯](images/phone-feed.png) | ![独立授权的期限与下一步](images/phone-projects.png) | ![深色模式中的查看历程按钮](images/phone-history.png) |

旧配对保留原有整机只读范围。切换到分项授权后需重新选择可见内容，不能切回旧范围。配对设备只读，不能修改项目、授权电脑读取资料或代为调用模型。

正式跨网使用时只允许自己控制的可信 HTTPS 阅读入口。不要转发桌面或管理接口。中继可以向手机提供页面，请把它视为受信任组件。仓库不提供中继、域名、云资源或预配账户。此次浏览器联调仅在本机回环完成。

## 轻量试读

只运行 `uv sync` 那一步也可以从本机看以下演示。轻量演示的界面和数据与个人工作台分开。

- 运行 `backend/.venv/bin/python scripts/demo_organizer.py --port 0`。从「今日重点」点开弦音 2.0 的 220 毫秒，再选「查看出处 → 本期日报原件」。打开「个人设置 → 数据来源 → 体验首次授权」试设收集频率。模拟授权只在当前浏览器的同一地址保存，换端口会看不到原设置。点「整理过程 → 试一段对话」，检查问答、过程消息和操作指令的处理差异。
- 运行 `backend/.venv/bin/python scripts/demo_reading.py --port 0`。在窄屏布局中打开文章，点一段正文和「示例问答」，再从摘记回到那一段。这里演示文内查找。
- 运行 `backend/.venv/bin/python scripts/demo_workspace.py`。进入「虚构演练」，切换「下一步变更」或「记录冲突」。清单使用虚构项目，选择跟进和采纳字段分开操作。

| 虚构日报 | 试设频率 | 核对整理过程 |
| :---: | :---: | :---: |
| ![今日重点](images/today.png) | ![每周一三五试设收集时刻](images/frequency.png) | ![逐条核对分拣理由](images/process.png) |

<details>
<summary>查看出处、摘记与演练截图</summary>

![核对来源原句与收录时间](images/source.png)

| 今日 | 正文 | 原句 |
| :---: | :---: | :---: |
| ![手机布局的今日](images/mobile.png) | ![虚构文章](images/reader.png) | ![从问答回到原句](images/answer.png) |

![虚构项目的跟进和进度变化](images/project.png)

</details>

## 分来源计划

个人工作台中，一次性文档可以走「知识库 → 导入报告」。要反复读取同一个文件夹，可在「资料来源 → 添加来源」选择「报告收件箱」，先选专用文件夹、授权手动同步，再点「立即同步」。报告收件箱只读取第一层。请使用有文字的文档。

对于应用来源，在「资料来源」手动添加应用并选择用途。预览影响、确认归类后再允许读取指定位置。进入「收件计划」查看后续时刻并确认保存。要自动收件还需单独开启。重新归类前会提示影响，暂停收件保留历史资料。收件只在拾知运行期间执行。

「连续阅读 → 设置」可以调整排版、查看权限总览、按用途管理模型偏好，或在技能库保存自建技能。技能初始停用，预览只生成文字。应用发现、读取、收件与模型外发有各自的控制项。选择模型偏好不会自动发送内容。

后端的 `POST /api/v1/collection/preview` 接受以下请求体。只有登录的本机客户端可用。预览按上海时间给出后续时刻，不读取资料。

```json
{
  "schedule": {
    "mode": "fixed",
    "days": [1, 3, 5],
    "times": ["08:30", "18:00"]
  }
}
```

星期一至星期日对应 1 至 7。手动计划用 `{"mode":"manual"}`，每 3 小时用 `{"mode":"interval","hours":3}`。服务的来源创建和修改接口也接受 `schedule`。改动要求明确确认，修改已有来源还需当前版本与启用状态。错过多个时段会合并，固定计划不追补上一天。关闭服务期间没有后台守护进程执行同步。

以下离线测试在临时目录写入虚构日报和对话，控制测试时钟，检查计划生效、分拣、去重、重启、暂停与恢复。模型调用使用测试替身。

```sh
(cd backend && .venv/bin/python -m pytest -q tests/test_collection.py tests/test_grok_daily.py tests/test_organizer.py tests/test_home_projection.py tests/test_public_demos.py)
```

[计划数据结构](../backend/app/schemas/collection.py) · [下次执行时间](../backend/app/services/collection.py) · [收集调度](../backend/app/services/scheduler.py) · [今日内容](../backend/app/services/home.py)

## 配置和隐私

第一次启动个人工作台时，程序会生成本机邀请码并保存到 `backend/.env`。桌面通过一次性入口建立 HttpOnly 会话。重开页面可在运行中的终端按回车。只有手动登录需要备用邀请码，终端输入 `C` 并回车可复制到剪贴板，粘贴到本机登录框后请覆盖剪贴板内容。已解锁 Mac 上能启动该程序的人可以进入工作台。

- `SHIZHI_INSTANCE_DIR` 是可选的进程环境变量。指定后使用该目录的 `data/` 和 `.env`。适合全新、独立的测试目录，此模式不启用桌面应用发现。
- 兼容 API 默认关闭。确认要使用时再配置 `MODEL_ENABLED`、`MODEL_BASE_URL`、`MODEL_NAME` 和 `MODEL_API_KEY`。只填写受信任服务的 HTTPS 基础地址。
- `SHIZHI_ALLOW_METERED` 默认为 `false`。按量调用还需在发送时确认，使用前自行核对提供方的计费方式。
- `SHIZHI_TIMEOUT_SECONDS` 与 `SHIZHI_MAX_OUTPUT_TOKENS` 的示例值分别为 70 秒和 1800 个输出 token。

[后端空白配置](../backend/.env.example)供核对字段，勿覆盖已有文件。桌面启动器会指定本机后端地址，通常不用单独设置[前端示例](../frontend/.env.example)。前端配置不要放任何密钥。

授权本机历史或文件读取后，工作台可能保存原文、来源路径、项目进度、偏好和历史版本。报告收件箱只读取第一层，支持有文字的 PDF、DOCX、Markdown、TXT、HTML、CSV。建议先用合成文件验证。暂停读取和移除已收录资料是不同操作。

账号检查可能通过已安装的客户端联网。模型调用可能消耗额度，服务商可能处理或保留发送的材料。请在确认前检查服务、费用、原句与附件。查证时只使用已授权的资料。单人本机数据库和配置不会由应用加密。

分享代码请使用发布页的源码归档。不要把使用过的目录、数据库、备份、邀请码、配对链接、转写、录音或测试日志发到公开仓库。

## 开发验证

从[首页](../README.md#开发与测试)运行基础测试，先完成 Python 环境安装和桌面构建。`check_page_contracts.py --full` 还会生成临时接口样例并运行前端用例。应用归类和设备权限各有一条测试需要单独生成真实的本机接口返回。下面的命令会补齐这两条测试，并检查项目核对流程。

```sh
backend/.venv/bin/python -IB scripts/check_profile_integration.py
backend/.venv/bin/python -IB scripts/check_project_integration.py
(
  set -e
  scratch=$(mktemp -d)
  backend/.venv/bin/python -IB scripts/check_device_integration_api.py --output "$scratch/device.json"
  cd frontend
  SHIZHI_DEVICE_FIXTURE="$scratch/device.json" npm test -- tests/device-scope.test.ts
)
```

浏览器检查需要与 Python 锁文件匹配的 Playwright 浏览器。第一次安装浏览器需要联网。项目页的布局检查还会使用本机 Google Chrome。以下命令从根目录执行，使用虚构数据和新的浏览器上下文。

```sh
backend/.venv/bin/python -m playwright install chromium webkit
backend/.venv/bin/python -IB scripts/check_project_integration_ui.py
for engine in chromium webkit
do
  backend/.venv/bin/python -IB scripts/check_reader_integration.py --engine "$engine" --axe
  backend/.venv/bin/python -B scripts/check_phone_integration.py --engine "$engine"
  for phone in chromium webkit
  do
    backend/.venv/bin/python -IB scripts/check_device_integration_browser.py --browser "$engine" --phone-browser "$phone" --audit
  done
done
```

主要核对阅读位置、摘记和追问的重启恢复，项目建议的并发修改，设备配对、授权、撤回和断线重连。测试使用本机临时库。设备页与手机页分别运行，核对已授权的数据实际到达手机，未授权数据保持为空。
