<h1 align="center">
  <img src="frontend/public/icon.svg" width="60" alt=""><br>
  拾知 · Shizhi
</h1>

<p align="center">
  <strong>A local research desk for product managers</strong><br>
  Connect conversations, reports and daily briefings to the project at hand. Check what needs attention and trace a claim back to the passage that supports it.
</p>

<p align="center">
  <a href="#quick-start"><strong>Quick start</strong></a> ·
  <a href="#follow-a-claim">Follow a claim</a> ·
  <a href="#use-your-own-material">Use your own material</a> ·
  <a href="CHANGELOG.md">v1.0.0</a> ·
  <a href="README.md">简体中文</a>
</p>

![Today's highlights, evidence categories, project actions and past issues in the fictional demo](docs/images/today.png)

## Quick start

The interface is in Simplified Chinese. On a Mac with Git and [uv](https://docs.astral.sh/uv/getting-started/installation/), run the commands below. The first install needs internet access. uv can install Python 3.12 for you. The daily demo runs without Node.js, a model account or API keys.

```sh
git clone https://github.com/zhiqin177/shizhi.git
cd shizhi
uv sync --directory backend --locked --python 3.12
backend/.venv/bin/python scripts/demo_organizer.py --port 0
```

Your browser opens 今日 (Today). The server selects a free loopback port. If needed, open the local URL printed in the terminal. Keep the terminal open and press `Ctrl+C` to stop. Run all subsequent commands from the repository root.

## Follow a claim

**Does a first-word latency of 220 ms tell you how well transcription works on a train?** Open the first highlight, choose 查看出处 (source), then 本期日报原件 (original issue). The benchmark covered just 12 recordings in a quiet room. A rider reporting missed names is a separate piece of feedback. Shizhi keeps both observations with their respective evidence labels.

| Preview the next three runs on Mondays, Wednesdays and Fridays | See what was collected, merged or left unanswered |
| :---: | :---: |
| ![Per-source schedule preview](docs/images/frequency.png) | ![How the demo organizes local excerpts](docs/images/process.png) |

- **Try a schedule.** Go to 个人设置 → 数据来源 → 体验首次授权. Follow the simulation, select a source and open its schedule. Choose manual collection, an hourly interval or specific weekdays and times. Click 应用频率, then confirm the simulated permissions.
- **Try a conversation.** Open 整理过程 → 试一段对话 to compare a research exchange with a progress update or a command. Filter the daily feed by benchmarks, announcements, methods, personal feedback or leads.

The demo uses a fixed fictional day. Simulated permissions live in browser storage for that origin. A different port starts a separate set of choices. The demo does not inspect your computer, start real collection or contact models. The backend can persist individual schedules. The everyday desktop UI currently offers manual collection and default schedules. See the [guide in Chinese](docs/guide.md).

## Use your own material

The desktop also requires [Node.js 26](https://nodejs.org/en/download) and npm. After installing the Python dependencies above, build the desktop and read-only viewer, then start the local service.

```sh
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/launch.py --auto-port
```

A one-time sign-in opens an empty personal library. For the populated screenshot below, run `backend/.venv/bin/python scripts/demo_today.py` instead. It uses a temporary fictional library that is removed on normal shutdown.

![Desktop demo with a pending project change, noon briefing and new research](docs/images/desktop.png)

1. Go to 资料来源 → 添加来源. Select 报告收件箱 and choose a dedicated folder with one Markdown or plain-text document. Leave automatic sync off and click 授权手动同步.
2. Click the new source name to expand it, then choose 立即同步. Once complete, search for a phrase in 知识库 and open 预览 to check the text and its origin. Supported conversation exports and local daily reports are additional sources.
3. In 项目跟进, record the next step and due date, then review proposed changes individually. The noon and 6 p.m. issues (Shanghai time) preserve separate snapshots.

<details>
<summary>Library and project review</summary>

![Library filters and document previews](docs/images/library.png)

Run `backend/.venv/bin/python scripts/demo_workspace.py` and choose 虚构演练 → 下一步变更 or 记录冲突 to explore a changed plan or conflicting evidence. This separate demo uses a synthetic catalog. Following a project and accepting its fields require separate choices.

![Project evidence and a changed next step in the fictional review](docs/images/project.png)

</details>

## Read in context

Run `backend/.venv/bin/python scripts/demo_reading.py --port 0`. Open the first article in the local phone layout, choose a paragraph and tap 示例问答. Look up a passage locally and save a quotation for later. These screenshots show a narrow browser window. Remote phone access requires separate setup.

| Highlights | Article | Local lookup |
| :---: | :---: | :---: |
| ![Narrow daily feed](docs/images/mobile.png) | ![Fictional article](docs/images/reader.png) | ![A local answer with a link to the paragraph](docs/images/answer.png) |

## Data and privacy

- Services listen on `127.0.0.1`. Personal data lives in `data/shizhi.sqlite3`. The local sign-in code and optional model settings live in `backend/.env`. Demos use separate stores. The application does not encrypt these files. Protect your OS account, project directory and backups.
- App discovery, content access and model submission are separate permissions. Discovery and import may reveal sensitive app names, conversations and files. Pausing collection retains existing copies. Choose a dedicated private folder.
- Search and excerpts work locally. The desktop model panel uses built-in fictional samples. Checking an account can contact a provider through an installed client. Confirmed requests send selected material to that service and may consume quota. Metered access is disabled by default. See the [configuration example](backend/.env.example).
- This is a single-user macOS source release. Scheduling requires a running service. Hosting, installers and a preconfigured relay are outside the release. Live inference quality, external client compatibility and remote phone pairing were not verified for this release.

## Development and tests

FastAPI and SQLite power the local service. The desktop uses Next.js and React. Vite builds a separate reader. After installation and the build, run these fixture-based checks.

```sh
(cd backend && .venv/bin/ruff check app alembic reading_trial workspace_trial tests && .venv/bin/python -m pytest -q)
(cd frontend && npm run typecheck && npm run lint && npm test)
```

[Release notes](CHANGELOG.md) · [Guide in Chinese](docs/guide.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Original work released by [zhiqin177](https://github.com/zhiqin177) under the [MIT License](LICENSE).
