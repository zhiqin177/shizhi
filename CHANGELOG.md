# 版本记录 · Changelog

## main · 2027-01-01 · 设置 1.7

- 通过地址和 API Key 接入 OpenAI 兼容服务。支持多个账号、读取目录和手动补录。
- 七项用途分别验证和保存。伴读可以读取确认过的公开图片，为本次问题排列公开节选，分开选择转写和朗读模型。
- 研究问答、每日资讯和在研项目按类型设置同步频率，保留逐来源状态和已有授权。详见[操作指南](docs/guide.md#模型与服务)。

Configure OpenAI-compatible endpoints and choose models independently for seven tasks. The reading assistant supports public images and optional excerpt ranking. Sync schedules are grouped by content type. Paused sources stay paused.

## 2027-01-01 · 首次收录与项目识别

- 收录本机 Agent 研究问答时，可独立选择近 7 天、近 30 天、全部或自定义日期。支持按来源补收，保留原有同步安排。
- 在研项目可从已授权的应用识别。同名线索并排核对，位置明确且核验通过时可直接加入。工作区支持按日检查，新项目仍由本人确认。
- 设置可单独管理兼容 API 和千问语音，查询模型、测试连接，按用途选择模型与语音输入。伴读栏新增附件、Skill 和提问模型选择。
- 用虚构会话重新制作双语首页和[收录指南](docs/guide.md)。从此前的公开源码升级前，请先[备份并核对迁移](docs/local-package.md)。

The source branch adds date-bounded imports, project discovery from authorized apps, daily workspace checks and a new model setup flow. The reading assistant supports attachments, Skills, model selection and voice input. The new screenshots use synthetic records in the current app. Back up your data and matching private configuration before upgrading.

## RC12 · 2026-12-31

- 空的个人资料库增加[首次引导](docs/guide.md#第一次打开个人资料库)。可选择查找范围、搜索并勾选应用，也可跳过或手动导入。
- 确认后仅收录一次。修复勾选日报时其他来源也被开启自动同步的问题。已有收件计划保持不变。
- 工作区按最近修改时间列出项目，可批量加入候选。新发现的项目等本人核对。
- 今日阅读的「全部」只展示资讯，长文可打开阅读全文。研究问答单独查看。
- 分批日报按实际收到的资讯逐条显示。同一时间的条目按原顺序排列。总览和栏目留在整份日报中，可随时回查，无需重新导入。

First-run setup now supports app selection, manual import and skipping. Imports run once unless you schedule a source. Project discovery sorts by recent changes and keeps new projects pending review. Today separates news previews from research questions. Counted sections now open as individual stories in source order when timestamps match. The original report retains its overview and section headings. No reimport is required.

## RC12 · 2026-12-28

### 中文

- 本次源码包含 RC11 与 RC12。电脑端可用本机语音，或单独启用千问转写与分段朗读。转写先生成可编辑草稿，语音外发和正式提问分别确认。
- 公开资讯可在今日阅读选取后整理。伴读解读可核对问题、选文和引用。新增项目目录核验和可选的本机 Skill 收件端。
- 权限管理可配置语音、接口、扫描位置和按量授权。原有设备授权不会随更新扩大。请先[备份](docs/guide.md#升级与回退)，再核对[语音设置](docs/guide.md#电脑语音)。
- 主分支提供源码。离线测试使用虚构资料和模拟服务，实际设备、音色、模型及收费需另行确认。

### English

- This source update includes RC11 and RC12. Desktop speech now supports local input and optional Qwen transcription and read-aloud. Review transcripts before submitting a question.
- Select public items for a digest, check cited passages, verify a project's source folder and review handoffs to an optional local Skill receiver.
- Review service, microphone, scan and billing settings separately. Offline tests use synthetic data and simulated providers. Live audio, devices and billing require separate verification.

## RC10 · 2026-12-28

### 中文

- 用「今日阅读」逐条展示多来源资讯，保留正文、出处和整份日报的关联。摘要、缺文与研究缺答分别标识。
- 整合连续阅读、选文伴读、原句摘记、阅读历史、项目进度与七组设置。旧桌面简报链接返回今日阅读，历史和手机简报继续保留。
- 手机按设备管理资讯原文、脱敏摘要和项目进度。旧版整份简报权限需单独核对。撤下后重新开启类别仍需逐条确认。
- 新增可选的 Skill 助写确认、模型偏好、工具权限与手机本机伴读。外部服务和浏览器能力有各自的前置条件。
- 更新双语首页、虚构示例截图和[备份与回退指南](docs/guide.md#升级与回退)。主分支提供源码，历史发布包保持原样。

### English

- Read individual news items with source context. Missing text, excerpts and unanswered questions are labeled separately.
- Navigate between reading, quotes, notes, history, active projects and settings. Legacy desktop briefing links return to Today. Phone briefings remain available.
- Review and withdraw news text, edited summaries and project progress per device. Check the scope of legacy devices before upgrading.
- Review optional Skill drafting, model preferences and tool access. On-device assistance requires compatible browser capabilities.
- The main branch contains source code. Previous releases remain unchanged. Back up the matching program, data and configuration before migrating.

## v2.0.0 · 2026-12-27

[安装与试用](https://github.com/zhiqin177/shizhi/blob/v2.0.0/README.md#快速开始) · [升级与备份](https://github.com/zhiqin177/shizhi/blob/v2.0.0/docs/guide.md#从-v1-升级) · [版本对比](https://github.com/zhiqin177/shizhi/compare/v1.0.0...v2.0.0)

- **连续阅读**　桌面可按四类、日期和项目筛选，切换相邻篇目，回到原位。选中一句话就能添加摘记、围绕选文追问，或从历史记录重新定位引用。支持手动确认的转写文字。
- **原句查证**　跨资料检索保留版本和上下文。改进多问句中的路线名称、相近型号、标题与正文的核对。未覆盖的测试条件跟随原句展示，避免把有限的测量写成通用结论。
- **项目进度**　展示项目简介与历程，建议中的进度和期限分开核对。其他窗口已先保存时，旧页面会提示重新读取。
- **来源和偏好**　应用归类、允许读取、开启收件分开确认。可预览收件时刻、设置阅读排版、查看权限、按用途管理模型偏好和编写本地技能。
- **手机阅读**　默认打开「今日阅读」。新配对默认只读公开资讯。研究、项目摘要逐条确认，截止日独立核准。旧设备保留原授权，可主动切换到分项范围。断线、撤权、过期响应和设备切换会触发清空或重新核对。

请先备份原有资料与配置。个人库与虚构演示分开。此版本通过浏览器在本机模拟两台设备，跨网真机、物理麦克风和外部中继不在验证范围内。源码不附账号、模型凭据、录音、安装包或托管服务。

### English

[Install and try](https://github.com/zhiqin177/shizhi/blob/v2.0.0/README.en.md#quick-start) · [Upgrade notes](https://github.com/zhiqin177/shizhi/blob/v2.0.0/README.en.md#use-your-own-library)

- Read by category, date or project. Resume a passage, annotate it, ask follow-up questions and reopen the cited version. Reviewed transcript text is supported.
- Source lookup better distinguishes similar names and versions. A headline cannot supply a missing product name in a measured claim. A quoted measurement keeps its stated limits.
- Review progress and deadlines separately. Concurrent edits require a fresh read. Classify a source, grant local access and enable collection in separate steps.
- Manage reading preferences, permission summaries, model choices and local skills. Pair a read-only phone, approve individual summaries and control the visibility of due dates per device.

Back up existing data and settings before upgrading. Paired browser tests ran over loopback. Physical devices on different networks, live microphone input and external relays are outside these checks. This source release includes no accounts, recordings, model credentials or hosted service.

## v1.0.0 · 2026-12-24

拾知首次独立开源发布，面向单人 Mac，提供源码和依赖锁文件。

- **研究与回查**　按授权读取本地报告、对话导出和日报。保留问题、原文、版本和来源，可检索、筛选和收藏。
- **项目与简报**　核对下一步和期限变动，分别查看午报、晚报与后续补充。
- **分来源收集**　后端支持手动、按小时间隔、按星期多时刻的计划，包含预览、暂停与重启恢复。首页试设使用浏览器内的模拟授权，日常工作台沿用默认同步选项。
- **独立演示**　提供虚构日报、文内查找、项目进度核对与桌面工作台。试读不调用外部模型，项目清单使用虚构数据。

从[快速开始](README.md#快速开始)运行。当前验证范围包括 macOS 上的离线自动化测试、前端构建、桌面和窄屏浏览器交互、合成材料同步及服务重启。真实模型推理、私人来源、跨网手机配对未纳入本次验证。不含预构建应用、托管服务或模型权重。

### English

First standalone source release for a single Mac user. Includes a searchable research library, source evidence, project review, noon and evening briefings, and a backend scheduler with per-source intervals and weekday slots. The daily demo simulates authorizations in browser storage. The everyday desktop UI keeps its default sync controls. The reading and project demos use fictional inputs.

See the [quick start](README.en.md#quick-start). Tested with local fixtures, a production build, browser interactions and a service restart. Live model calls, private accounts and remote pairing were outside this release check. No installer, hosted service or model weights are bundled.
