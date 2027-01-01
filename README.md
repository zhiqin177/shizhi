<picture>
  <source media="(max-width: 660px)" srcset="docs/overview/cover-compact-zh.png">
  <img src="docs/overview/cover-zh.png" alt="拾知 Shizhi · 把不同 Agent 的问答收进本机知识库">
</picture>

<p align="center">
  <a href="README.en.md">English</a> · <a href="#快速开始">快速开始</a> · <a href="docs/guide.md">使用指南</a> · <a href="https://github.com/zhiqin177/shizhi/archive/refs/heads/main.zip">下载源码</a>
</p>

**上次那个好办法，我是在哪个 AI 里问的？**

拾知把 Mac 上多个 AI 应用和命令行 Agent 里有用的问答收在一起。勾选应用、选好日期，之后只要记得几个关键词，就能查到当时的问题、回答和出处。收录和本机查找都无需模型密钥。

## 一次搜索，找回三次讨论

比如，做「语音笔记」时，你在 **Codex** 里讨论过摘记如何定位，在 **Claude Code** 里问过断网重传，又用 **Gemini CLI** 研究过转写延迟。过了一周，打开拾知，在右侧伴读栏选「本机检索」，输入 `语音笔记` 并发送。

<picture>
  <source media="(max-width: 660px)" srcset="docs/overview/agent-results.png">
  <img src="docs/overview/agent-search.png" alt="在本机搜索语音笔记，查到三个来源的虚构问答原文">
</picture>

点结果下的 **核对原文**，拾知会打开收录的对话，标出那句话。想留作判断依据，可以连同上下文一起读，再把原句和自己的想法存进摘记。

<details>
<summary><strong>展开看 Codex 这条回答和高亮原句</strong></summary>

<p align="center"><img src="docs/overview/passage.png" width="670" alt="Codex 原文中的高亮句子和出处"></p>

这次用三个应用格式的虚构记录演示，界面取自当前源码。应用列表来自模拟环境，收录、查找和引文定位走实际程序。示例中的项目和问答均为虚构。

</details>

## 哪些资料能收进来

| 电脑上的来源 | 可以收录的内容 |
| --- | --- |
| Codex、Claude Code、Gemini CLI | 本机保存的研究问答。Claude Code 只取主会话，跳过子任务和工具输出。 |
| DeepSeek Harness、WorkBuddy、千问工作台、Orca | 对应应用的本地问答记录。Orca 需要已有本机索引。 |
| Grok Bot | 本机日报，按资讯逐条阅读，可回查整份日报。普通聊天不收录。 |
| 其他应用与网页对话 | 选择自己导出的、格式受支持的文件，也可以单独添加报告。 |

拾知还需要找到格式受支持的本机记录才能收录。Codex 和 Gemini CLI 的读取范围不包含对应网站的全部聊天。[查看各应用的读取范围](docs/guide.md#应用支持范围)

## 先选应用，再选时间

<p align="center">
  <img src="docs/overview/apps.png" width="40%" alt="勾选 Codex、Claude Code、Gemini CLI，千问工作台保持未勾选">
  &nbsp;&nbsp;
  <img src="docs/overview/dates.png" width="49%" alt="单独选择近 7 天、近 30 天、全部或自定义日期">
</p>

1. **允许查找应用。** 初次打开个人库，先决定允许检查哪些位置。发现应用时只识别应用信息，读取历史需要再勾选。
2. **选定收录范围。** 日期默认近 7 天，可改成近 30 天、全部或自定义。点「确认收录一次」后，只读取所选来源。图中为虚构示例。
3. **需要时再同步。** 在「设置 → 资料来源」给研究问答、每日资讯等分别设置同步频率。点「来源明细」查看各应用的收录情况。首次收录不会开启定时同步。

问答在「今日阅读 → 研究问答」和知识库中查找。「全部」留给每日资讯。项目跟进需要另外选择和核对。

## 快速开始

用 Mac 试读虚构资料。先准备 Git、[uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [Node.js 26 或更新版本](https://nodejs.org/en/download)，首次安装需要联网。

```sh
git clone --depth 1 --branch main https://github.com/zhiqin177/shizhi.git
cd shizhi
uv sync --directory backend --locked --python 3.12
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/demo_today.py
```

体验库打开后，点一条资讯查看正文和出处。体验库有独立的日报样例，部分写入受限，不会扫描你的应用。按 `Ctrl+C` 退出。下载 ZIP 的用户在解压后的项目根目录从 `uv sync` 开始。

**想收录自己的 Agent 记录？** 退出体验库后，在同一个目录运行下方命令。已有资料的用户请先[备份与核对版本](docs/local-package.md)。

```sh
backend/.venv/bin/python scripts/launch.py --auto-port
```

在空库点「允许扫描」，或从「设置 → 资料来源 → 添加来源 → 从应用识别」开始。[跟着界面收录第一批资料](docs/guide.md#第一次打开个人资料库)

## 收录之后

| 接下来想做什么 | 从这里开始 |
| --- | --- |
| 找回回答，核对摘记 | [知识库与原文](docs/guide.md#连续阅读与查证) · 按关键词筛选，查看出处和版本变化 |
| 跟进一个开发项目 | [在研项目](docs/guide.md#项目核对) · 核对真实目录，分别确认进度、下一步和期限 |
| 用文件、Skill 或语音继续问 | [模型与服务](docs/guide.md#模型与服务) · 可直接在本机查找，也可填入 OpenAI 兼容接口的地址和 API Key，按用途选择模型 |
| 通勤时用手机读 | [手机与设备](docs/guide.md#手机授权) · 先配对，再按设备核准可读内容，支持单条撤下 |

**资料保存在本机。** 选用外部模型后，发送会把本次问题和界面列出的材料交给相应服务。模型验证、外部检索与重排、云端转写和朗读都可能产生费用。请先查看[权限与费用](docs/guide.md#权限页能改什么)。

[开发验证](docs/guide.md#开发验证) · [版本记录](CHANGELOG.md) · [第三方声明](THIRD_PARTY_NOTICES.md) · [MIT 许可证](LICENSE)
