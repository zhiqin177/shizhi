# 电脑端伴读侧栏

阅读页提供选文、原句偏移和版本信息，伴读据此查证并定位引用。正式输入栏与虚构体验的语音能力分开。手机端使用独立的 phone 包。

## 正式工作台输入栏

[桌面宿主](../daily-reading/index.tsx)在个人库中启用 `voiceInput`、`modelReading` 和 `allowLibraryLookup`。三个选项全部为真时，使用 [InputDock](input-dock.tsx)。配置和权限仍由后端核对，组件参数不会授予麦克风、模型或资料读取权限。基础模式和虚构体验保留原来的受限输入组件。

- 输入区可选本机检索或已配置的提问模型。通过「+」添加临时资料或选择 Skill，输入 `@` 也可选择 Skill。只发送界面核对过的本次范围。点发送或按回车即提交。
- 麦克风根据后端返回的有效转写方式工作。云端方式在停止并转写时提交录音，转写结果先回到输入区。模型选择和密钥管理位于[模型与服务](../../../docs/guide.md#模型与服务)。不在伴读栏保存密钥。
- 桌面经同源 `/api/v1/desk/` 访问下列接口。手机采用独立的只读协议。详见[输入契约](../../../backend/app/schemas/composer.py)和[语音入口](../../../backend/app/api/voice_input.py)。

| 路径 | 作用 |
| --- | --- |
| GET `reading/companion/input` | 返回当前可用的模型、Skill、状态及版本 |
| GET `reading/companion/input/pins` 或 `projects` 子路径 | 选择已授权引用或在研项目 |
| POST `reading/companion/input/file` 或 `remove` 子路径 | 添加或移除临时附件 |
| POST `reading/companion/input/preview` 或 `send` 子路径 | 后端核对范围，按当次确认提交 |
| GET / PUT `settings/voice/input` | 查看和设置转写方式 |
| POST `reading/voice/input` | 转写当次录音 |
| GET `settings/model-hub` | 获取接口、用途、验证状态和当前偏好 |
| POST `settings/model-hub/catalog` 或 `verify` | 读取模型目录或按指定用途验证 |
| PUT `settings/model-hub/service` 或 `choices` | 保存接口或按用途保存选择 |
| POST `reading/pins/vision/preview` 或 `confirm` | 核对本次公开图片并按确认的范围读取 |
| POST `settings/api/check` | 保留原接口的兼容验证 |

## 宿主接入约定

保持一个已登录的桌面侧栏实例，今日和正文只改变参数。外层应有确定高度和可收缩宽度。设计尺寸 365 × 880，组件自填满可用空间。正文位于外部弹窗时，由页面负责人确保侧栏可见、可聚焦，不能隔在原生模态弹窗之后。组件内部只有受局部样式控制的侧栏和短时弹窗，不依赖页面的全局状态。

```tsx
import { CompanionRail, exactRange } from "@/components/companion-rail";

<CompanionRail
  sessionKey={loginGeneration}
  page={showingArticle ? "reading" : "today"}
  pin={confirmedPin}
  allowLibraryLookup={canReadLocalLibrary}
  voiceInput={!demo}
  modelReading={!demo}
  onAccessLost={returnToLogin}
  onLocate={showVerifiedReference}
/>
```

- `sessionKey` 必填。用本次登录的非敏感代号或代数，登录身份和权限变化时更换，退出时卸载。不要传入 Cookie、邀请码、账号或凭据。组件取消未完成的请求，不接收早先身份的回复。宿主仍需后端鉴权。`onAccessLost` 接到 401 或 403 时切回原有登录流程。
- `page` 必填。今日显示“语音助手”，全文显示“阅读中的问题”。已开始的提问固定在原选段或会话。切换文章不会暗中改写提问目标。切到正文后，今日的单次跨资料查证暂停，可退出查证或回到今日。
- `pin` 是已由服务确认的引用，允许为空。结构为 `{id,version,label,scope}`。`id` 为 32 位小写十六进制定位标识，`version` 为正整数，`label` 仅作显示，`scope` 为 `selection | paragraph | article | source`。不要把文章编号、任意文本或浏览器选区当作定位标识。缺少已确认的定位或既有会话时禁用正式提交。新会话在第一问成功后才产生记录。
- 宿主确需新定位时，由用户确认后通过既有 `POST /api/v1/reading/pins` 创建，核对 `reference.{id,edition_id,version,start,end}`、`expected_quote`、`confirm:true`，如需细选再提供 `selection_utf16`。使用 201 回执中的定位标识和版本。组件不会替用户写入。宿主须保持与后端相同的版本及位置语义。
- `allowLibraryLookup` 默认关闭。只在用户已具备本机资料库访问权、网关已允许两条查证路径时传入 true。基础模式下可进入“查本机资料库”，正式输入栏可选“本机检索”。此权限在今日和正文之间应保持一致。组件不会用查库来替代某篇文章的失败请求。
- `onLocate(location, signal)` 可选，返回布尔值或相应的 Promise。先核对 `entryId, editionId, version, origin`，其中 `origin` 为 original 或 manual。对这一版的未裁剪全文调用 `exactRange(body, location)`，得到 JS 字符串的左闭右开索引，确认未取消，再滚动并突出显示。不要修改换行、取第一个同名句子或用标题猜文章。宿主无法确认、未获权或已取消时返回 false。没有回调时只展示已复查的标题、位置与引文，不声称跳到了正文。
- `start/end` 为全文 Unicode 码点范围，`utf16Start/utf16End` 为可选的 JS 偏移。跨资料查证只把引用交给回调，服务返回的全文只用于当前位置复核。身份或读取权限变化后宿主也应清空高亮和预读内容。

## 阅读会话与原文回查

浏览器统一走既有 `lib/client.call` 的同源 `/api/v1/desk/`。下表路径均接在此后。网关验证后只去掉 `desk/`，交给本机 `/api/v1/`。网关仅转发已列入允许范围的路径和方法。

| 方法及路径 | 本组件请求 | 响应与检查 |
| --- | --- | --- |
| GET `reading/space/sessions/current` | 首次不加参数。更早记录只带 `offset` 和 `limit=20` | `reading.space.v1`。无会话时 dialogue 为空。有会话时只接收 `companion.v1` 和 `processing=local`，复核版本、轮次、引用。 |
| GET `reading/space/sessions/topics` | `offset=0&limit=12` 起，下一页用已读条数 | `reading.session.topics.v1`。不可用项禁用，过期或重复页拒绝。 |
| POST `reading/space/sessions/open` | `confirm:true,version,dialogue_id,dialogue_version` | 新空间版本和被点选的会话一致才切换。再次选择当前会话时只读。 |
| POST `reading/space/sessions/input` | `confirm:true,version,request_id,scope,question,mode,transcript_confirmed`，再加一对定位或会话字段 | 首问 `pin_id,pin_version`，续问 `dialogue_id,dialogue_version`，不能混用。回执必须为对应新一轮，问题与范围完全一致。 |
| POST `library/ask`，可选 | 仅 `{q}` | `library.ask.v1`。分别呈现相关原文、部分依据、冲突、缺失和需澄清。保留并列引文，无模型合成。 |
| POST `library/ask/reference`，可选 | 单条引文 `id,version,edition_id,project_id:null,title,start,end,quote` | 复核响应和正文位置，任何不符即停止。 |

- 网关只需逐条允许方法和路径，查询值不重复，`offset` 为 0 到 1,000,000 的整数。保留现有本机 Host、来源、会话、请求标记、内容类型及大小、超时和重定向约束。写请求为 JSON，带 `X-Shizhi-Action: 1`。本组件不申请额外权限，不需要权限列表接口，不配置地址或密钥。
- 基础模式下问题限单行 1 至 140 个 Unicode 码点。手动粘贴转写需勾选确认并点击提交，改字、失败或清空后撤销核准。演练只读虚构原句，从不写入输入框。尚未提交的本地输入只在当前组件生命周期内保留，已有服务端草稿只能按原样确认或另开会话。
- 错误响应遵循 `{"error":{"code":"…","message":"…"}}`。界面不回显服务端异常。401/403 清空旧记录，404 明示未接通或失效，仅留演练，409 重新核对版本，413/422 提示修正。读取当前会话时若原文撤回，会尝试读历史版本供手动切换。超时、异常结构及未知写入结果均不自动重发。
- 服务端核对资料版本和引用。遇到授权失效、原文变化或定位不唯一时，停止展示旧引文并重新核对。

## 本地检查

侧栏图标随前端构建发布。完成桌面构建后，在仓库根目录运行下面的命令，核对源图、样式、构建文件和桌面快照。

```sh
backend/.venv/bin/python -B frontend/tests/companion-rail/check_assets.py
```
