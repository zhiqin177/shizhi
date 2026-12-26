"""Single-file parser with resource limits, generic failure codes and no user-facing stderr."""

import io
import json
import os
import resource
import sys
import threading
import time

from app.tools.documents import (
    MAX_BYTES,
    MAX_TABLE_DEPTH,
    MAX_TEXT,
    ReadIssue,
    StructuredText,
    TableCell,
    check_docx,
    checked_text,
    clean_text,
    table_cell,
    table_row,
)


def _word_rows(table, legacy, nested, depth=1):
    from docx.text.paragraph import Paragraph

    if depth > MAX_TABLE_DEPTH:
        raise ReadIssue("incomplete")
    size = 0
    for row in table.rows:
        cells, flat = [], []
        middle = 0
        for cell in row.cells:
            # Interior columns cannot be stripped by clean_text. Stop a large
            # merged value before accumulating a copy for every covered column.
            if len(cells) > 1:
                middle += len(cells[-1]) + 3
                if middle > MAX_TEXT:
                    raise ReadIssue("too_large")
            value = cell.text
            if depth == 1:
                flat.append(value)
            else:
                nested.append(value)
            if not cell.tables:
                cells.append(table_cell(value))
                continue
            content = TableCell()
            for block in cell.iter_inner_content():
                if isinstance(block, Paragraph):
                    if content.text:
                        content.append("\n")
                    content.append(block.text)
                else:
                    content.add_table(_word_rows(block, legacy, nested, depth + 1))
            cells.append(content.render())
        if depth == 1:
            legacy.append(" | ".join(flat))
        rendered = table_row(cells)
        size += len(rendered.strip())
        if size > MAX_TEXT:
            raise ReadIssue("too_large")
        yield rendered


def parse(suffix, data, *, nested=None):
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
        from docx.text.paragraph import Paragraph

        check_docx(data)
        doc = Document(io.BytesIO(data))
        if nested is None:
            nested = []
        parts, paragraphs, rows = [], [], []
        has_table = bool(doc.tables)
        for block in doc.iter_inner_content():
            if isinstance(block, Paragraph):
                text = block.text
                # In a mixed report, a paragraph can look exactly like a rendered row.
                parts.append("〔正文〕" + text if has_table and " | " in text else text)
                paragraphs.append(text)
            else:
                parts.extend(_word_rows(block, rows, nested))
        legacy = "\n".join(paragraphs + rows)
        if nested:
            raw = "\n".join(nested)
            if raw.strip():
                clean_text(raw)
                # A table-only document could have had no importable v1 text.
                if not legacy.strip():
                    legacy = None
        return checked_text("\n".join(parts), legacy)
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
        nested = []
        text = parse(sys.argv[1], sys.stdin.buffer.read(MAX_BYTES + 1), nested=nested)
        result = {"text": text}
        raw = "\n".join(nested)
        if raw.strip():
            result["nested_text"] = raw
        if isinstance(text, StructuredText):
            result["legacy_text"] = text.legacy_text
    except ReadIssue as error:
        result = {"error": error.code}
    except Exception:
        result = {"error": "unsafe_file"}
    print(json.dumps(result, ensure_ascii=False))
