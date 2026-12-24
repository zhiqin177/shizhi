"""Single-file parser with resource limits, generic failure codes and no user-facing stderr."""

import io
import json
import os
import resource
import sys
import threading
import time

from app.tools.documents import MAX_BYTES, MAX_TEXT, ReadIssue, check_docx, clean_text


def parse(suffix, data):
    if suffix == ".pdf":
        from pypdf import PdfReader

        if b"%%EOF" not in data[-1024:] or any(
            key in data for key in (b"/JavaScript", b"/Launch", b"/EmbeddedFile")
        ):
            raise ReadIssue("unsafe_file")
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ReadIssue("unsafe_file")
        if len(reader.pages) > 150:
            raise ReadIssue("too_large")
        parts = []
        for page in reader.pages:
            parts.append(page.extract_text() or "")
            if sum(map(len, parts)) > MAX_TEXT:
                raise ReadIssue("too_large")
    elif suffix == ".docx":
        from docx import Document

        check_docx(data)
        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        parts.extend(" | ".join(c.text for c in row.cells) for t in doc.tables for row in t.rows)
    else:
        raise ReadIssue("unsupported")
    return clean_text("\n".join(parts))


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (6, 7))
    sys.dont_write_bytecode = True
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
    cap = min(hard, 512 * 1024**2) if hard != resource.RLIM_INFINITY else 512 * 1024**2
    if sys.platform == "darwin":
        # macOS rejects lowering RLIMIT_DATA even when getrlimit returns infinity.
        def guard_memory():
            while True:
                if resource.getrusage(resource.RUSAGE_SELF).ru_maxrss > cap:
                    os._exit(72)
                time.sleep(0.025)

        threading.Thread(target=guard_memory, daemon=True).start()
    else:
        resource.setrlimit(resource.RLIMIT_DATA, (cap, hard))
    try:
        text = parse(sys.argv[1], sys.stdin.buffer.read(MAX_BYTES + 1))
        result = {"text": text}
    except ReadIssue as error:
        result = {"error": error.code}
    except Exception:
        result = {"error": "unsafe_file"}
    print(json.dumps(result, ensure_ascii=False))
