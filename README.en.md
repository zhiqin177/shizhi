<h1 align="center">
  <img src="frontend/components/daily-reading/art/brand.svg" width="52" alt=""><br>
  Shizhi · 拾知
</h1>

<p align="center"><strong>A local reading and research workspace for product managers</strong></p>
<p align="center">Read the news one item at a time, check a claim against its source and decide what changes in your project.</p>
<p align="center">
  <a href="#quick-start"><strong>Try the demo</strong></a> ·
  <a href="docs/guide.md">Guide in Chinese</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="README.md">中文</a>
</p>

![The desktop feed shows individual stories with sources, test conditions and a reading companion](docs/images/daily-reading.png)

**A review reports a first-character latency of 220 ms. Would that hold on a train?** The fictional review above covers twelve recordings made in a quiet room. Shizhi keeps those conditions alongside the result and lets you trace the item back to the full bulletin.

| Task | Where to look |
| --- | --- |
| Catch up | **Today** presents each item separately. Filter by topic, search and move between articles in the same set. Missing originals and summaries are labeled. |
| Check a claim | **Library** keeps the report, source and surrounding text. A research question can remain useful even when its answer is missing. |
| Save evidence | **Notes** keeps a quote with your own comment. Jump back to the passage, or resume from saved items and history. |
| Review a project | **Projects** shows stage, next step, deadline and last update. Review the evidence behind a suggestion before accepting it. |
| Read on a phone | **Devices** controls access per device. New devices start with public headlines, excerpts and available source details. Full news text, research summaries, project progress and deadlines require additional approval. |

<details>
<summary><strong>See the project list</strong></summary>

![Three fictional projects showing stages, next steps, dates and pending reviews](docs/images/projects.png)

All stories, projects and measurements shown here are fictional.

</details>

## Quick start

The `main` branch contains the **RC10 source**. The interface is in Chinese. Use a single-user Mac with Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js 26 or later](https://nodejs.org/en/download) with npm. Initial dependency setup needs an internet connection. The demo requires no model key.

```sh
git clone --depth 1 --branch main https://github.com/zhiqin177/shizhi.git shizhi
cd shizhi
uv sync --directory backend --locked --python 3.12
(cd frontend && npm ci --no-audit --no-fund && NEXT_TELEMETRY_DISABLED=1 npm run build)
backend/.venv/bin/python scripts/demo_today.py
```

Alternatively, [download the current branch](https://github.com/zhiqin177/shizhi/archive/refs/heads/main.zip), extract it to an empty folder and start with `uv sync`. The [v2.0.0 release](https://github.com/zhiqin177/shizhi/releases/tag/v2.0.0) still contains the older interface.

Look for **弦音 2.0 · 转写延迟** in the feed and check the last line for the limits of the test. Open **在研项目** to see the next step for **语音笔记**. Keep the terminal open. Press Enter to reopen the desktop or Ctrl+C to stop. The fictional library is temporary. Some writes and external services are disabled.

## Use your own library

**Upgrading an existing installation?** Stop the old instance and back up the entire library, configuration and matching program together before opening it. A new version may migrate the database. Restore a compatible backup for rollback and keep phone access disabled while checking for revoked permissions or sessions. See the [upgrade guide](docs/guide.md#升级与回退).

Start a personal workspace from the repository root with `backend/.venv/bin/python scripts/launch.py --auto-port`.

- The default locations are `data/` and `backend/.env`. Protect your OS account and backups. Never commit private content or credentials.
- Reading a local source and sending text to a provider require separate decisions. Skill drafting supports a local template. Optional model requests may incur charges.
- A real phone needs a secure reader endpoint and pairing. On supported browsers, an available on-device model can answer questions about an approved item or transcribe a selected short recording. Check the transcript before submitting it. Text search remains available without a model.

## Development and verification

The desktop uses Next.js and React. Vite builds the separate phone reader. FastAPI and SQLite handle local data and permissions. Run these checks after setup.

```sh
(cd backend && .venv/bin/python -B -m pytest -q)
(cd frontend && npm run typecheck && npm run lint)
backend/.venv/bin/python -IB scripts/check_device_integration_api.py
```

The offline checks use temporary data and substitutes for external services. They do not establish live provider or physical device compatibility.

[Third-party notices](THIRD_PARTY_NOTICES.md) · [MIT license](LICENSE)
