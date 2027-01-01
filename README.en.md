<picture>
  <source media="(max-width: 660px)" srcset="docs/overview/cover-compact-en.png">
  <img src="docs/overview/cover-en.png" alt="Shizhi · One local library for your AI answers">
</picture>

<p align="center">
  <a href="README.md">简体中文</a> · <a href="#quick-start">Quick start</a> · <a href="docs/guide.md">Guide</a> · <a href="https://github.com/zhiqin177/shizhi/archive/refs/heads/main.zip">Source</a>
</p>

**Which AI did I ask about that last week?**

Shizhi collects research questions and answers from the AI apps and command-line agents you choose on your Mac. Pick a date range, then search across those conversations for the original wording and its source. Local collection and search work without a model key.

## One search across three agents

Imagine building a voice notes app. You asked **Codex** where old highlights should point after an edit, **Claude Code** how to avoid duplicate uploads, and **Gemini CLI** how to measure transcription speed. A week later, choose local search (本机检索) in the side panel and send `语音笔记` (“voice notes”).

<picture>
  <source media="(max-width: 660px)" srcset="docs/overview/agent-results.png">
  <img src="docs/overview/agent-search.png" alt="Local search found three relevant passages in fictional agent histories">
</picture>

Click **核对原文** below a result. Shizhi opens the saved exchange and highlights the passage. Read the surrounding text or save a quote alongside your own note.

<details>
<summary><strong>See the highlighted passage from Codex</strong></summary>

<p align="center"><img src="docs/overview/passage.png" width="670" alt="The highlighted answer and its source in the reader"></p>

Screenshots show the current Chinese interface. The app inventory and conversation histories are fictional. The actual importer, search service and citation lookup produced the results shown here.

</details>

## What Shizhi can collect

| Source on your Mac | Available material |
| --- | --- |
| Codex, Claude Code, Gemini CLI | Research Q&A saved locally. The Claude Code reader uses the main session and skips subagents and tool output. |
| DeepSeek Harness, WorkBuddy, Qwen Workbench, Orca | Supported local conversations. Orca requires a local index. |
| Grok Bot | Individual stories from local daily reports, with links back to the report when available. Ordinary chats are excluded. |
| Other apps and browser chats | Select a supported export or import a report yourself. |

An installed app needs a readable history in a supported format. The Codex and Gemini CLI readers are limited to those tools’ local records. They do not retrieve entire web chat accounts. [Source details in Chinese](docs/guide.md#应用支持范围)

## Choose apps, then dates

<p align="center">
  <img src="docs/overview/apps.png" width="40%" alt="Codex, Claude Code and Gemini CLI checked. Qwen Workbench left unchecked.">
  &nbsp;&nbsp;
  <img src="docs/overview/dates.png" width="49%" alt="Separate date step with 7 days, 30 days, all available history and custom dates">
</p>

1. **Discover apps.** Choose where Shizhi can look for installed tools. Discovery reads app information. Select a source before Shizhi can read its history.
2. **Import once.** The date step defaults to the last seven days. Choose 30 days, all available records or a custom range, then click 确认收录一次.
3. **Set a schedule if you want one.** In Settings → Sources, set a shared schedule for each type of content. Open 来源明细 to see how each app synced. A one-time import leaves scheduling off for new sources.

Find questions in Today → Research Q&A (研究问答) or in the library. The main news tab is reserved for daily stories. Project tracking requires a separate selection.

## Quick start

On macOS, install Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js 26 or later](https://nodejs.org/en/download). The first installation needs a network connection.

```sh
git clone --depth 1 --branch main https://github.com/zhiqin177/shizhi.git
cd shizhi
uv sync --directory backend --locked --python 3.12
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/demo_today.py
```

The temporary demo contains a separate set of fictional news stories. Open a story to check its source. Writes are restricted and app discovery is disabled. Press `Ctrl+C` to quit. If you downloaded the ZIP, start at `uv sync` in the extracted project directory.

**Ready to bring in your own conversations?** Quit the demo and run the command below from the same directory. If you already use Shizhi, [back up before upgrading](docs/local-package.md). Keep the old program, complete data directory and matching private configuration together, outside the repository.

```sh
backend/.venv/bin/python scripts/launch.py --auto-port
```

Choose 允许扫描 on first launch, or open 设置 → 资料来源 → 添加来源 → 从应用识别 to add an app later. [First import walkthrough in Chinese](docs/guide.md#第一次打开个人资料库)

## After import

| What you want to do | Where to go |
| --- | --- |
| Find the original answer | [Library](docs/guide.md#连续阅读与查证) · Filter by keyword and check quotes against their sources. |
| Follow a development project | [Projects](docs/guide.md#项目核对) · Verify the project folder and review progress, next steps and dates separately. |
| Ask about a file or use a Skill | [Models and services](docs/guide.md#模型与服务) · Search locally or enter an OpenAI-compatible base URL and API key, then choose a model for each task. |
| Read on another device | [Phone access](docs/guide.md#手机授权) · Pair a device, approve specific content and withdraw individual items. |

**Your library stays on your Mac.** If you select a remote model, sending a question submits the question and listed materials to that service. Model checks, remote retrieval, reranking, transcription and read-aloud may incur charges. [Permissions and costs](docs/guide.md#权限页能改什么)

[Development checks](docs/guide.md#开发验证) · [Changelog](CHANGELOG.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [MIT license](LICENSE)
