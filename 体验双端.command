#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/backend"
export PATH="$HOME/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import fastapi, pypdf, docx, defusedxml, httpx2, segno, cryptography, zstandard' >/dev/null 2>&1; then
  uv sync --frozen --python 3.12 --no-dev
fi
exec .venv/bin/python ../scripts/demo_journal.py
