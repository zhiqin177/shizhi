<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/showcase/wordmark-dark.png">
    <img src="docs/showcase/wordmark.png" width="272" alt="Shizhi · 拾知">
  </picture>
</h1>

<p align="center">
  <strong>Find the sentence behind a claim, even weeks later.</strong><br>
  A Mac workspace for product managers. Read stories, save quotes and follow projects locally.
</p>

<p align="center">
  <a href="#quick-start"><img src="docs/showcase/mac.png" width="90" alt="Local on macOS"></a>
  <a href="CHANGELOG.md"><img src="docs/showcase/source-version.svg" width="92" alt="RC12 source"></a>
  <a href="LICENSE"><img src="docs/showcase/mit.png" width="84" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#quick-start"><strong>Try on Mac</strong></a> ·
  <a href="#read-on-a-phone">Phone</a> ·
  <a href="docs/guide.md">Guide</a> ·
  <a href="https://github.com/zhiqin177/shizhi/archive/refs/heads/main.zip">ZIP</a><br>
  <sub><a href="README.md">简体中文</a> · <strong>English</strong></sub>
</p>

<p align="center">
  <a href="docs/showcase/read.webp">
    <picture>
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/showcase/today.png">
      <img src="docs/showcase/read.webp" width="100%" alt="Open a fictional review, check twelve recordings made in a quiet room and return to item two in the full bulletin.">
    </picture>
  </a><br>
  <sub>Demo stills　<a href="docs/showcase/today.png">① Today</a>　<a href="docs/showcase/story.png">② Article</a>　<a href="docs/showcase/report.png">③ Full bulletin</a></sub>
</p>

## Would 220 ms hold up on the subway?

A fictional review of a transcription app reports a median delay of **220 ms** before the first character appears. In the same bulletin, a commuter says the app missed a name on the subway. What can you safely put in a product brief?

1. **Read the article.** Today separates the bulletin into individual stories. The review used twelve recordings on the same phone in a quiet room. The reviewers never tested a noisy environment.
2. **Open the full bulletin.** Follow the link to item two. The review measured speed. The commuter reported a missed word. Each tells you something different.
3. **Keep a quote.** In your own library, select the sentence and add a note to test subway conditions. Open the quote from Notes to check the original wording later.

Search or choose a category and move between stories within that selection. Shizhi labels excerpts, missing originals and research questions that still need an answer.

## Quick start

Try the Chinese interface on a Mac with **no model key or personal files**. Install Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js 26 or later](https://nodejs.org/en/download) with npm. Initial setup needs internet access. uv can provide Python 3.12.

```sh
git clone --depth 1 --branch main https://github.com/zhiqin177/shizhi.git shizhi
cd shizhi
uv sync --directory backend --locked --python 3.12
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/demo_today.py
```

In 今日阅读 (Today), open **弦音 2.0 · 转写延迟**. Scroll down to 原文与出处 for the full bulletin. Leave the terminal running. Press Enter to reopen the page and `Ctrl+C` to quit. The demo limits writes and external calls. A normal exit removes the temporary library.

<details>
<summary><strong>Using a ZIP file or an older release?</strong></summary>

Extract the [main branch ZIP](https://github.com/zhiqin177/shizhi/archive/refs/heads/main.zip) into an empty directory. Open a terminal in the folder containing `frontend`, `backend` and `scripts`, then begin at the `uv sync` line. This page shows the RC12 source. The [v2.0.0 release](https://github.com/zhiqin177/shizhi/releases/tag/v2.0.0) retains the earlier interface.

</details>

## Follow a project

Open 语音笔记 (Voice Notes) in 在研项目 (Projects). A small pilot is under way. Someone needs to review speaker labels on twelve recordings. The list shows both the deadline and the last update.

![Three sample projects with their current stage, next step, deadline, pending reviews and update time](docs/images/projects.png)

In your own library, open the project timeline and check the evidence behind each suggestion. You can accept a new deadline and leave the stage and next step unchanged.

## Read on a phone

In 设置 → 手机与设备 (Settings → Phones and devices), choose what each phone can read. A newly paired phone starts with public headlines, excerpts and available source details. Approve full articles, research summaries and project progress separately.

<p align="center">
  <a href="docs/showcase/phone.png"><img src="docs/showcase/phone.png" width="680" alt="The read-only phone interface shows an approved article, project history, next steps, a separately approved deadline and update times."></a><br>
  <sub>Fictional data over a simulated connection. A physical device needs a secure reader endpoint and pairing.</sub>
</p>

未提供 (not provided) means the phone did not receive that field. A deadline may still exist on the Mac. You can withdraw an item or revoke a device. [Access and withdrawal guide in Chinese](docs/guide.md#手机授权)

## From a quote to a project

Select public items in Today and review the excerpts before requesting a digest. In the reader, select a passage to check the evidence locally. You can then review the exact question, quotations and service before requesting a model explanation.

Use project discovery to grant access to a project folder or a workspace. Shizhi checks source file names, types and sizes locally. Choose which candidates to follow. A PRD is optional. To hand off a Skill, review a draft, choose an authorized local receiver and review each returned item.

## Use your own library

**[Back up existing data and check the upgrade steps](docs/guide.md#升级与回退) first.** Startup may migrate the database. After setup, quit the demo and run this command from the project root.

```sh
backend/.venv/bin/python scripts/launch.py --auto-port
```

When you first open an empty personal library, Today asks whether to look for AI apps on your Mac. Choose apps, import a file, or skip setup. The first import runs once. To keep a source up to date, set its own schedule in Settings → Sources. [First steps in Chinese](docs/guide.md#第一次打开个人资料库)

- **Collect.** Choose a file or dedicated folder in Settings → Sources. Protect your system account, backups, local data in `data/` and configuration in `backend/.env`.
- **Read.** Find reports and research questions with excerpts from the original answers. Missing answers are labeled. Continue from saved items or history. Local reading, search and Skill templates work without a model key.
- **Ask by voice.** Record up to 20 seconds, review the transcript and decide whether to ask. The desktop supports local speech and optional Qwen transcription and read-aloud. [Voice setup in Chinese](docs/guide.md#电脑语音)
- **Review access.** Approve reading, sending and metered usage separately. Saving a quote or note does not send it to a model. [Settings explained in Chinese](docs/guide.md#权限页能改什么)

<details>
<summary><strong>Development and verification</strong></summary>

The desktop uses Next.js and React. Vite builds the separate phone reader. FastAPI manages local requests and permissions. SQLite stores your library. Run these offline checks after setup.

```sh
(cd backend && .venv/bin/python -B -m pytest -q)
(cd frontend && npm run typecheck && npm run lint)
backend/.venv/bin/python -IB scripts/check_device_integration_api.py
backend/.venv/bin/python -IB scripts/check_voice_settings_api.py
node --test scripts/test_qwen_voice.mjs
```

These checks use temporary databases and fictional content. Live providers, audio input and pairing a physical phone across networks require separate verification. [Full checks and scope](docs/guide.md#开发验证)

</details>

[Guide in Chinese](docs/guide.md) · [Changelog](CHANGELOG.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [MIT license](LICENSE)
