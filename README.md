<h1 align="center">
  <img src="frontend/public/icon.svg" width="60" alt=""><br>
  拾知 · Shizhi
</h1>

<p align="center">
  <strong>给产品经理的本机研究工作台</strong><br>
  从今天要做的事出发，读完一篇报告，回到支撑判断的那句话，再决定项目怎么走。
</p>

<p align="center">
  <a href="#快速开始"><strong>安装与试用</strong></a> ·
  <a href="#用两扇窗口试手机阅读">手机预览</a> ·
  <a href="docs/guide.md">使用指南</a> ·
  <a href="https://github.com/zhiqin177/shizhi/releases/tag/v2.0.0">V2.0 发布页</a> ·
  <a href="README.en.md">English</a>
</p>

![拾知桌面。左边是今天的到期事项和待核对进度，右边是午报与值得一读的资料](docs/images/desktop.png)

**V2.0** 把连续阅读、原句查证和项目进度接在了一起。电脑保存原文和修改历史，手机只读你为这台设备开放的内容。以下截图和演练均使用虚构资料。

## 快速开始

适用于单人 Mac。准备 Git、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [Node.js 26](https://nodejs.org/en/download)（含 npm）。uv 可安装 Python 3.12。首次安装依赖需要联网，试用无需模型账号或密钥。

```sh
git clone --branch v2.0.0 --depth 1 https://github.com/zhiqin177/shizhi.git shizhi-2.0.0
cd shizhi-2.0.0
uv sync --directory backend --locked --python 3.12
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/demo_today.py
```

也可以[下载 V2.0 源码 ZIP](https://github.com/zhiqin177/shizhi/archive/refs/tags/v2.0.0.zip)，解压后在项目根目录从 `uv sync` 那行开始。运行中保留终端，按回车重新打开桌面，按 `Ctrl+C` 停止。体验库在正常退出后清理。

**只想先读一份日报？** 完成 `uv sync` 后就能运行 `backend/.venv/bin/python scripts/demo_organizer.py --port 0`。这个轻量入口无需 Node.js，支持查看出处和模拟收件频率。[看演练步骤](docs/guide.md#轻量试读)

## 试读一条评测

“首字延迟 220 毫秒，能说明地铁里的体验吗？” 在「连续阅读」的「跨资料查证」里输入「首字延迟」并点「查找原句」，打开「弦音 2.0」的独立评测。对照原文，220 毫秒来自安静环境的 12 段录音，地铁里漏掉人名是另一条个人反馈。

在自己的工作台中，还可以选中原句，点「记住这句」或「保存摘记」。围绕选文提问后可以接着问，回看记录时能跳回当时引用的位置。可粘贴已确认的转写文字，页面不会启动麦克风。

![选中一句关于摘记来源的原文，在右侧确认选文、保存摘记并依据原句追问](docs/images/reading.png)

## 分开核对进度和期限

在「今日」打开「复核 12 段录音的说话人标签」，点「核对进度与历史」。原定 12 月 25 日，建议改到 27 日。可以先比较两份依据，再选择「采纳期限」或「稍后处理」。只采纳期限会保留原来的下一步。

![语音笔记的当前安排、本人状态及截止日变更建议](docs/images/plan.png)

## 用两扇窗口试手机阅读

停止上一个体验后，运行 `backend/.venv/bin/python scripts/demo_journal.py`。在桌面「手机访问」生成配对二维码，点「打开手机预览」，把预览中的六位数字填回桌面并确认配对。整个过程只在本机进行。

| 今日阅读 | 逐条核准后的项目 | 晚报与往期简报 |
| :---: | :---: | :---: |
| ![手机按分类续读虚构资讯](docs/images/phone-feed.png) | ![项目只读卡片，截止日独立显示，未提供的期限不作推断](docs/images/phone-projects.png) | ![在简报中回看出版时的内容](docs/images/phone-brief.png) |

新设备默认只看公开资讯，初次打开「项目进度」应为空。要分享研究或项目，在该设备的「可见内容」中开启对应类别，再逐条核对摘要。截止日需单独确认。手机搜索只查已加载的内容，向前续读可扩大范围。[了解撤回与旧设备兼容](docs/guide.md#手机授权)

## 使用自己的资料

```sh
backend/.venv/bin/python scripts/launch.py --auto-port
```

首次启动会打开空库。先在「知识库 → 导入报告」导入一份自己写的测试 Markdown 文档，按关键词检索并核对原句。要持续收件，再到「资料来源」选择范围。应用归类、允许读取、开启收件是三个独立决定。

<details>
<summary>查看资料来源和知识库</summary>

![资料来源页中的手动添加应用、位置与扫描选项](docs/images/sources.png)

![按关键词、来源和类别筛选知识库](docs/images/library.png)

</details>

- 数据保存在 `data/`，邀请码和可选模型配置保存在 `backend/.env`。两者按普通本机文件保存，请保护登录账户和备份。**从 V1 升级前先退出并备份两者。** [升级步骤](docs/guide.md#从-v1-升级)
- 本机阅读和查找原句无需付费模型。检查外部账号、发送材料或启用按量调用可能联网并计费。提交前核对内容和目标服务，切勿上传个人库、密钥或运行日志。
- 这是源码发行版。跨网手机访问需自行配置可信的 HTTPS 阅读入口，管理端只供本机使用。本次验证覆盖本机浏览器双端配对，未覆盖物理手机跨网链路。

## 开发与测试

FastAPI、SQLite、Next.js 和 React 构成工作台，独立手机页由 Vite 构建。完成安装和构建后，从项目根目录运行以下检查。

```sh
(cd backend && .venv/bin/ruff check app alembic reading_trial workspace_trial tests && .venv/bin/python -m pytest -q)
(cd frontend && npm run typecheck && npm run lint)
backend/.venv/bin/python -B scripts/check_page_contracts.py --full
```

[完整验证步骤](docs/guide.md#开发验证) · [版本记录](CHANGELOG.md) · [第三方资源声明](THIRD_PARTY_NOTICES.md) · [MIT 许可证](LICENSE)
