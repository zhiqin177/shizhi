#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/backend"
export PATH="$HOME/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v node >/dev/null || ! node -e 'process.exit(Number(process.versions.node.split(".")[0])>=26?0:1)' >/dev/null 2>&1; then
  echo '需要 Node.js 26 或更新版本，请查看拾知使用说明。'
  exit 127
fi
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import fastapi, pypdf, docx, defusedxml, httpx2, segno, cryptography, zstandard' >/dev/null 2>&1; then
  if ! command -v uv >/dev/null; then
    echo '首次使用需要 uv 和 Python 3.12，请查看拾知使用说明。'
    exit 127
  fi
  uv sync --frozen --python 3.12 --no-dev || exit 71
fi
exec .venv/bin/python ../scripts/launch.py
