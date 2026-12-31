<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/showcase/wordmark-dark.png">
    <img src="docs/showcase/wordmark.png" width="272" alt="拾知 · Shizhi">
  </picture>
</h1>

<p align="center">
  <strong>读到一个结论，随时能翻回那句原话。</strong><br>
  给产品经理的本机阅读工作台。逐条读资讯，摘录原句，跟进项目。
</p>

<p align="center">
  <a href="#快速开始"><img src="docs/showcase/mac.png" width="90" alt="macOS · 本机运行"></a>
  <a href="CHANGELOG.md"><img src="docs/showcase/source-version.svg" width="92" alt="RC12 源码"></a>
  <a href="LICENSE"><img src="docs/showcase/mit.png" width="84" alt="MIT 许可证"></a>
</p>

<p align="center">
  <a href="#快速开始"><strong>本机试读</strong></a> ·
  <a href="#手机阅读">手机阅读</a> ·
  <a href="docs/guide.md">指南</a> ·
  <a href="https://github.com/zhiqin177/shizhi/archive/refs/heads/main.zip">下载源码</a><br>
  <sub><strong>简体中文</strong> · <a href="README.en.md">English</a></sub>
</p>

<p align="center">
  <a href="docs/showcase/read.webp">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/showcase/today.png">
      <img src="docs/showcase/read.webp" width="100%" alt="虚构评测演示。从今日阅读打开弦音转写延迟，核对安静环境下的 12 段录音，再回到整份日报第 2 条。">
    </picture>
  </a><br>
  <sub>虚构示例 · 看大图　<a href="docs/showcase/today.png">① 资讯</a>　<a href="docs/showcase/story.png">② 原文</a>　<a href="docs/showcase/report.png">③ 日报</a></sub>
</p>

## 地铁里也能这么快吗？

「弦音 2.0」的评测说，首字延迟中位数是 **220 毫秒**。同一份日报里，另一位用户说在地铁上漏掉了人名。写进产品方案时，你会怎么引用这两条消息？

1. **先看原文。** 「今日阅读」把日报里的资讯逐条展开。点开评测，能看到测试用的是同一部手机、安静环境下的 12 段录音。嘈杂环境还没测。
2. **再看出处。** 点「查看整份日报 · 第 2 条」。独立评测测的是速度，地铁里的个人反馈说的是漏字。两条材料回答了不同的问题。
3. **留下自己的判断。** 在个人资料库里选中原句，写下「地铁场景还要补测」。以后从「我的摘记」回到这段原文，连当时的测试条件也能一起核对。

按分类或关键词缩小范围后，用上一篇、下一篇连续读。只有摘要、缺少原文或研究问题暂时没有回答时，拾知会标明资料的状态。

## 快速开始

用一台 Mac 试读，**无需模型密钥，也不用导入个人资料**。准备好 Git、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [Node.js 26 或更新版本](https://nodejs.org/en/download)（含 npm）。首次安装需要联网，uv 可准备 Python 3.12。

```sh
git clone --depth 1 --branch main https://github.com/zhiqin177/shizhi.git shizhi
cd shizhi
uv sync --directory backend --locked --python 3.12
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/demo_today.py
```

打开「今日阅读」，找 **弦音 2.0 · 转写延迟**。点标题，向下读到「原文与出处」，就能走一遍上面的示例。保持终端运行，按回车重新打开，按 `Ctrl+C` 退出。体验库使用虚构资料，限制部分写入和外部调用，正常退出后清理。

<details>
<summary><strong>下载了 ZIP，或看到 Releases 里的旧版？</strong></summary>

[下载 main 分支源码](https://github.com/zhiqin177/shizhi/archive/refs/heads/main.zip)并解压到空目录。在终端进入含有 `frontend`、`backend` 和 `scripts` 的目录，从 `uv sync` 那一行开始运行。当前首页展示 RC12 源码，[v2.0.0 发布包](https://github.com/zhiqin177/shizhi/releases/tag/v2.0.0)保留旧版界面。

</details>

## 项目有了新进展

打开「在研项目」里的「语音笔记」。项目还在小范围试用，下一步是复核 12 段录音的说话人标签。列表同时显示截止日和最后更新日期，方便判断先跟哪一件事。

![虚构项目。每个项目分别列出当前进度、下一步、截止日、待核对项和更新时间](docs/images/projects.png)

在个人资料库里，点「项目详情」查看时间线和建议的依据。只想改截止日，就单独确认日期。阶段和下一步可以留到以后再核对。

## 手机阅读

电脑上打开「设置 → 手机与设备」，为每台设备选择可读内容。新配对的手机默认只看公开资讯的标题、摘录和可用出处。想带走哪条原文、哪份研究摘要或哪个项目的进度，再分别确认。

<p align="center">
  <a href="docs/showcase/phone.png"><img src="docs/showcase/phone.png" width="680" alt="手机只读预览。左侧展示一条经确认的原文，右侧展示项目历程入口、下一步、单独授权的截止日和更新时间。"></a><br>
  <sub>手机端界面 · 虚构资料与模拟传输 · 真实设备需另行配置安全入口并配对</sub>
</p>

「未提供」只表示手机没有收到这个字段。电脑上可能已经有期限。可在电脑撤下某一条内容或撤销整台设备的访问。[查看授权范围与撤下说明](docs/guide.md#手机授权)

## 从原文问到项目

想知道评测里的数字对自己的产品有没有用？在「今日阅读」勾选公开资讯，先核对「智能整理」要处理的摘录。进入文章后，选中原句，让伴读查找依据。需要模型解读时，再确认要发出的原句、问题和服务。

在「在研项目」里选「发现本机项目」，可授权检查一个项目文件夹或包含多个项目的工作区。拾知在本机检查源码文件的名称、类型和大小，发现候选后由你确认跟进。项目无需 PRD。要把问题交给协作者，可从 Skill 预览生成交接草稿，指定已授权的本机收件端，回报逐条核对。

## 使用自己的资料

**已有资料要先[备份并核对升级步骤](docs/guide.md#升级与回退)。** 启动时可能升级数据库。完成上面的安装后，退出体验库，在项目根目录运行以下命令。

```sh
backend/.venv/bin/python scripts/launch.py --auto-port
```

首次打开空的个人资料库，「今日阅读」会询问是否查找本机 AI 应用。你可以[选应用、手动导入或暂时跳过](docs/guide.md#第一次打开个人资料库)。首次收录只执行一次。想定期更新，打开「设置 → 资料来源」，为需要的来源单独调整收件计划。

- **收资料。** 在「设置 → 资料来源」选定文件或专用文件夹。资料默认保存在 `data/`，本机配置在 `backend/.env`。请保护好系统账户、配置和备份。
- **查资料。** 研究问答优先展示原回答摘录，缺答会标明。可按出处回查原文，从收藏或阅读历史接着读。本机阅读、搜索和 Skill 模板无需模型密钥。
- **开口提问。** 在伴读栏录一段最多 20 秒的语音，先检查转写，再决定是否提问。电脑端支持本机语音，也可选用千问转写和分段朗读。[设置语音与费用](docs/guide.md#电脑语音)
- **核对权限。** 读取资料、发送内容、按量调用分别确认。收藏或摘记不会自动把原文交给模型。[权限和数据范围](docs/guide.md#权限页能改什么)

<details>
<summary><strong>开发与验证</strong></summary>

桌面端使用 Next.js 和 React，手机端由 Vite 单独构建。FastAPI 管理本机接口和授权，SQLite 保存资料。安装后可运行离线检查。

```sh
(cd backend && .venv/bin/python -B -m pytest -q)
(cd frontend && npm run typecheck && npm run lint)
backend/.venv/bin/python -IB scripts/check_device_integration_api.py
backend/.venv/bin/python -IB scripts/check_voice_settings_api.py
node --test scripts/test_qwen_voice.mjs
```

检查使用临时库和虚构资料。真实模型、音频输入和跨网真机配对还需单独验证。[完整检查命令与范围](docs/guide.md#开发验证)

</details>

[使用指南](docs/guide.md) · [版本记录](CHANGELOG.md) · [第三方资源声明](THIRD_PARTY_NOTICES.md) · [MIT 许可证](LICENSE)
