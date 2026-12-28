<h1 align="center">
  <img src="frontend/components/daily-reading/art/brand.svg" width="52" alt=""><br>
  拾知 · Shizhi
</h1>

<p align="center"><strong>给产品经理的本机阅读与研究工作台</strong></p>
<p align="center">逐条读资讯，回到原文查证，把确认过的结论带进项目。</p>

<p align="center">
  <a href="#快速开始"><strong>试用虚构资料</strong></a> ·
  <a href="docs/guide.md">使用指南</a> ·
  <a href="docs/guide.md#手机授权">手机阅读</a> ·
  <a href="CHANGELOG.md">版本记录</a> ·
  <a href="README.en.md">English</a>
</p>

![今日阅读将资讯逐条展开，列出出处和评测条件，右侧保留伴读面板](docs/images/daily-reading.png)

**一条评测说，首字延迟只有 220 毫秒。能直接用在地铁里吗？** 上图这次虚构测试只录了安静环境里的 12 段语音。拾知把条件和结论放在同一条资讯里。想再核对时，可以从这条回到整份日报。

## 从一条资讯到一个决定

| 你想做什么 | 在拾知里怎么做 |
| --- | --- |
| 快速读完今天的资讯 | 打开「今日阅读」。按主题筛选，在当前范围内搜索、读上一篇或下一篇。有原文就直接展开，只有摘要时会标明。 |
| 检查一个说法 | 在「知识库」打开报告或研究问答，查看来源、原句与上下文。缺少回答的问题会保留缺答提示。 |
| 留下自己的判断 | 选中原句做摘记，把想法和引文保存在一起。下次从摘记回到原处，也可以从收藏和阅读历史继续。 |
| 跟进一个项目 | 在「在研项目」看阶段、下一步、截止日和更新日期。打开详情，核对每项建议的依据，再决定采纳或忽略。 |
| 换到手机阅读 | 在电脑上选择设备和内容。新设备默认只能读公开资讯的基础信息。资讯全文、研究摘要、项目进度和期限都要按范围确认。 |

<details>
<summary><strong>看看「在研项目」怎样并列展示阶段、下一步和期限</strong></summary>

![三个虚构项目，分别显示当前进度、下一步、截止日、待核对项与更新时间](docs/images/projects.png)

图中所有项目、评测和数据均为虚构示例。

</details>

## 快速开始

当前 `main` 为 **RC10 源码**。建议在单人使用的 Mac 上试用。准备 Git、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [Node.js 26 或更高版本](https://nodejs.org/en/download)（含 npm）。首次安装依赖需要联网，uv 可准备 Python 3.12。体验无需模型密钥。

```sh
git clone --depth 1 --branch main https://github.com/zhiqin177/shizhi.git shizhi
cd shizhi
uv sync --directory backend --locked --python 3.12
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/demo_today.py
```

也可[下载当前主分支 ZIP](https://github.com/zhiqin177/shizhi/archive/refs/heads/main.zip)，解压到空目录，从 `uv sync` 开始。上一个已发布的 [v2.0.0](https://github.com/zhiqin177/shizhi/releases/tag/v2.0.0) 保留原有界面。

打开后找「弦音 2.0 · 转写延迟」，读到最后一行的测试限制。再点左边的「在研项目」，看看「语音笔记」下一步要做什么。终端保持运行，按回车重新打开，按 `Ctrl+C` 退出。体验使用临时资料库，正常退出后清理，部分写入和外部能力关闭。

## 使用自己的资料

第一次使用可从仓库根目录运行下面的命令。**已有资料请先[备份并核对升级步骤](docs/guide.md#升级与回退)**，启动时可能升级数据库。

```sh
backend/.venv/bin/python scripts/launch.py --auto-port
```

- **资料放在本机。** 默认资料目录为 `data/`，本机配置为 `backend/.env`。请保护好系统账户与备份，勿提交个人资料、访问凭据或运行目录。
- **读取和发送分别确认。** 在设置里核对资料来源、工具权限和模型偏好。Skill 可使用本机模板，模型助写需要配置可用服务并确认发送，可能产生费用。
- **手机只读。** 真实手机访问需要独立安全入口和配对。浏览器具备相应本机能力时，可对获准原文提问，或从短录音转写后核对问题。能力不可用时仍可查找文字。

## 开发与验证

桌面采用 Next.js 和 React，手机阅读端由 Vite 独立构建。FastAPI 管理本机接口、授权和资料，SQLite 保存数据。安装完成后可以运行离线检查。

```sh
(cd backend && .venv/bin/python -B -m pytest -q)
(cd frontend && npm run typecheck && npm run lint)
backend/.venv/bin/python -IB scripts/check_device_integration_api.py
```

[测试范围与限制](docs/guide.md#开发验证) · [第三方资源声明](THIRD_PARTY_NOTICES.md) · [MIT 许可证](LICENSE)
