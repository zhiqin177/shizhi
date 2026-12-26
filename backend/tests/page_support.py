"""Pass only synthetic, public API bodies to the page tests for this run."""

import json
import os
from pathlib import Path


def save_case(name, payload):
    path = Path(os.environ["SHIZHI_CASE_DIR"]) / f"{name}.json"
    with path.open("x", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, allow_nan=False)
