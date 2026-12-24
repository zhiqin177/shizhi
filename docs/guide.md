# 拾知使用与验证指南

[回到首页](../README.md) · [English overview](../README.en.md)

## 先选资料库

在 Mac 终端进入仓库根目录，按[快速开始](../README.md#快速开始)安装 Python 依赖。每次只启动需要的入口。命令均使用 `backend/.venv/bin/python` 运行下表中的脚本。

| 入口 | 用途 | 数据位置 |
| --- | --- | --- |
| `scripts/demo_organizer.py --port 0` | 今日、出处和收集频率演示 | `data/home-2-5/`，模拟频率保存在当前浏览器来源 |
| `scripts/demo_reading.py --port 0` | 虚构文章、文内查找和摘记 | `data/reading-2-5/`，按浏览器会话区分 |
| `scripts/demo_workspace.py` | 模拟项目清单和变更核对 | `data/workspace-2-6/` |
| `scripts/demo_today.py` | 用虚构资料体验构建后的桌面 | 临时目录，正常退出后清理 |
| `scripts/launch.py --auto-port` | 使用自己的工作台 | 默认使用仓库内的 `data/` 和 `backend/.env` |

最后两项还需要完成[桌面构建](../README.md#使用自己的资料)。按 `Ctrl+C` 结束当前进程。若端口变化，浏览器保存的频率试设可能看不到，个人工作台的资料仍会从同一数据库读回。多个副本即使端口不同也可能共用浏览器的本机 Cookie，请用独立浏览器配置隔离不同用户。

## 为什么要回到原文

演示中的「弦音 2.0」是虚构产品。点「今日重点」的 220 毫秒，再点「查看出处」，可以看到原句、收录时间及来源是否注明发布日期。点「本期日报原件」可回到完整材料。示例网址只作标识。

<p align="center"><img src="images/source.png" width="480" alt="独立评测的原句、收录时间和缺失的发布日期"></p>

- 本机规则过滤操作指令和过程消息。没有可靠回答的问题仍可检索，不能作为已确认结论。
- 日报按原文中的证据类别区分公告、独立测试、个人反馈、方法与线索。阅读偏好影响排序，不能修改原文。
- 在项目演练里，先切到「虚构演练」，点「确认跟进」再逐项核对。切换「下一步变更」和「记录冲突」，观察原有记录与新建议。清单里的近期活动不会自动变成跟进决定。

## 分来源计划

首页的「试设收集频率」只预览。通过首次授权演示保存的模拟选择只影响本浏览器。日常桌面为普通资料来源提供手动或默认自动同步选项，日报来源有单独的授权与检查时刻。读取范围和外发权限相互独立。使用电脑上的本地文件时，拾知不会代替上游工具生成日报或从互联网搜索新文章。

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

要验证真实调度逻辑而不触碰个人文件，可以运行以下离线测试。它们在临时目录写入虚构日报和对话，控制测试时钟，检查计划生效、分拣、去重、重启、暂停与恢复。模型调用使用测试替身。

```sh
(cd backend && .venv/bin/python -m pytest -q tests/test_collection.py tests/test_grok_daily.py tests/test_organizer.py tests/test_home_projection.py tests/test_public_demos.py)
```

[计划数据结构](../backend/app/schemas/collection.py) · [下次执行时间](../backend/app/services/collection.py) · [收集调度](../backend/app/services/scheduler.py) · [今日内容](../backend/app/services/home.py)

## 配置和隐私

第一次启动个人工作台时，程序会生成本机邀请码并保存到 `backend/.env`。桌面通过一次性入口建立 HttpOnly 会话。重开页面可在运行中的终端按回车。只有手动登录需要备用邀请码，终端输入 `C` 并回车可复制到剪贴板，粘贴到本机登录框后请覆盖剪贴板内容。已解锁 Mac 上能启动该程序的人可以进入工作台。

| 设置 | 默认行为 |
| --- | --- |
| `SHIZHI_INSTANCE_DIR` | 可选的进程环境变量，改用指定目录下的 `data/` 和 `.env`。适合使用全新、独立的测试目录。此模式不启用桌面应用发现 |
| `MODEL_ENABLED`、`MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY` | 兼容 API 默认关闭，地址、模型、密钥留空。若自行设置，只填写受信任服务的 HTTPS 基础地址 |
| `SHIZHI_ALLOW_METERED` | 默认 `false`。按量调用还需要在发送时确认，使用前自行核对提供方的计费方式 |
| `SHIZHI_TIMEOUT_SECONDS`、`SHIZHI_MAX_OUTPUT_TOKENS` | 示例值为 70 秒和 1800 个输出 token |

[后端空白配置](../backend/.env.example)供核对字段，勿覆盖已有文件。桌面启动器会指定本机后端地址，通常不用单独设置[前端示例](../frontend/.env.example)。前端配置不要放任何密钥。

授权本机历史或文件读取后，工作台可能保存原文、来源路径、项目进度、偏好和历史版本。报告收件箱只读取第一层，支持有文字的 PDF、DOCX、Markdown、TXT、HTML、CSV。建议先用合成文件验证。暂停读取和移除已收录资料是不同操作。

桌面「模型与授权」仅用内置样例演示发送确认。账号检查可能访问本机 Codex 或 DeepSeek Harness。后端另有按选定材料生成整理预览的接口，确认发送前应检查原文和目标服务，不能假设过滤器已移除全部敏感信息。服务商可能处理或留存发送的内容。试读与项目演练不需要账号。

请勿将桌面端口转发到公网。跨网手机阅读涉及额外的受信任 HTTPS 入口及设备配对，默认关闭。仓库不含可直接使用的中继或云账号。分享时使用 GitHub 的源码归档，避免打包运行过的工作目录。
