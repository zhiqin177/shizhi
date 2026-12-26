<h1 align="center">
  <img src="frontend/public/icon.svg" width="60" alt=""><br>
  Shizhi · 拾知
</h1>

<p align="center">
  <strong>A local research workspace for product managers</strong><br>
  Read a report, trace a claim to the sentence behind it, and decide what changes in your project.
</p>

<p align="center">
  <a href="#quick-start"><strong>Install &amp; try</strong></a> ·
  <a href="#preview-the-phone-reader">Phone preview</a> ·
  <a href="docs/guide.md">Guide in Chinese</a> ·
  <a href="https://github.com/zhiqin177/shizhi/releases/tag/v2.0.0">V2.0 release</a> ·
  <a href="README.md">中文</a>
</p>

![The desktop shows today's deadlines, proposed changes, a noon briefing and a reading list](docs/images/desktop.png)

**V2.0** connects continuous reading, evidence lookup and project review. The Mac keeps the originals and edit history. Each paired phone gets a read-only view of what you approve for that device. The interface and sample materials are in Chinese. All screenshots use fictional data.

## Quick start

For one user on macOS. Install Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js 26](https://nodejs.org/en/download) with npm. uv can install Python 3.12. The first dependency install requires internet access. No model account or API key is needed for the demos.

```sh
git clone --branch v2.0.0 --depth 1 https://github.com/zhiqin177/shizhi.git shizhi-2.0.0
cd shizhi-2.0.0
uv sync --directory backend --locked --python 3.12
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/demo_today.py
```

For the [V2.0 source ZIP](https://github.com/zhiqin177/shizhi/archive/refs/tags/v2.0.0.zip), unzip it, open a terminal in the extracted directory and start at `uv sync`. Keep the terminal open. Press Enter to reopen the desktop or `Ctrl+C` to stop. A normal exit removes the temporary demo library.

**Prefer a lighter trial?** After `uv sync`, run `backend/.venv/bin/python scripts/demo_organizer.py --port 0`. This standalone briefing shows source excerpts and simulated collection schedules without Node.js.

## Check a claim against its source

Does a 220 ms latency figure tell us how well a speech model works on a subway? Open **连续阅读** (Reading), enter `首字延迟` under **跨资料查证** (Search sources), and choose **查找原句**. Open the independent test of 弦音 2.0. The figure comes from twelve recordings in a quiet room. A report of missed names on the subway is a separate observation.

In a personal workspace, highlight a sentence to bookmark it, add a note or ask a question about the passage. Follow-up questions and saved citations lead back to the source. You can paste a reviewed transcript. This page does not open the microphone.

![Highlighted source sentence with saved notes and a follow-up question in the reading panel](docs/images/reading.png)

## Review a deadline on its own

In **今日** (Today), open **复核 12 段录音的说话人标签** and select **核对进度与历史**. Compare the current deadline of December 25 with the proposed date of December 27. **采纳期限** accepts the deadline and keeps the existing next step. **稍后处理** leaves the decision open.

![Project status and a proposal to move a deadline from December 25 to December 27](docs/images/plan.png)

## Preview the phone reader

Stop the previous demo and run `backend/.venv/bin/python scripts/demo_journal.py`. Open **手机访问** (Phone access), generate a pairing QR code, and choose **打开手机预览**. Enter the six digits shown in the second window on the desktop and confirm pairing. Both windows run locally.

| Continuous reading | Approved projects | Evening briefing |
| :---: | :---: | :---: |
| ![Read by category on a phone](docs/images/phone-feed.png) | ![Project updates with separately approved due dates](docs/images/phone-projects.png) | ![Evening edition with links to past issues](docs/images/phone-brief.png) |

New devices start with public news only. **项目进度** (Projects) starts empty. To share research or project updates, enable the category under **可见内容** for that device, then review each summary. Due dates need separate approval. Phone search covers loaded items. Load earlier items to expand the search.

## Use your own library

```sh
backend/.venv/bin/python scripts/launch.py --auto-port
```

A fresh installation opens an empty library. In **知识库** (Library), choose **导入报告** to import a Markdown test document. Search for a phrase and open the cited passage. Under **资料来源** (Sources), classifying an app, granting read access and enabling collection are separate decisions.

<details>
<summary>Sources and library screenshots</summary>

![Source controls for app classification, locations and scanning](docs/images/sources.png)

![Filter the local library by query, source and category](docs/images/library.png)

</details>

- Protect `data/` and `backend/.env`. They contain local data, the invitation and optional model settings, stored as ordinary files. **Upgrading from V1?** Stop V1, back up both paths and try V2 in a separate checkout. Copy your backups into the matching paths before the first personal launch. Keep the originals offline. Never share a used working directory.
- Reading and local source lookup work without a paid model. External account checks and sending approved material may contact a provider and incur charges. Review the destination and contents first.
- This is a source release. Remote phone access requires a trusted HTTPS reader endpoint. Keep the management service on loopback. The release checks used local browsers. A physical phone on a separate network was outside their scope.

## Development and tests

The desktop uses FastAPI, SQLite, Next.js and React. Vite builds the independent phone reader. Run from the repository root after installation and build.

```sh
(cd backend && .venv/bin/ruff check app alembic reading_trial workspace_trial tests && .venv/bin/python -m pytest -q)
(cd frontend && npm run typecheck && npm run lint)
backend/.venv/bin/python -B scripts/check_page_contracts.py --full
```

[Full test procedure in Chinese](docs/guide.md#开发验证) · [Changelog](CHANGELOG.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [MIT license](LICENSE)
