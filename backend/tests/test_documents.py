"""Document validation, byte bounds and offline text extraction."""

import io
import zipfile
from pathlib import Path
from subprocess import TimeoutExpired

import pytest
from docx import Document
from library_support import call, upload
from pypdf import PdfWriter

from app.tools import documents
from app.tools.documents import MAX_BYTES, MAX_TEXT, ReadIssue, extract, read_bytes, safe_filename


def pdf_data():
    # A small valid PDF, generated here so the suite needs no documents from the user.
    stream = b"BT /F1 12 Tf 40 160 Td (Sample research report) Tj ET\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 5 0 R >> >> /MediaBox [0 0 300 300] /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(buf))
        buf.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(buf)
    buf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        buf.extend(f"{offset:010} 00000 n \n".encode())
    buf.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(buf)


def docx_data():
    document = Document()
    document.add_paragraph("语音模型调研报告")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "样本"
    table.cell(0, 1).text = "15 条"
    data = io.BytesIO()
    document.save(data)
    return data.getvalue()


@pytest.mark.parametrize(
    ("name", "body", "contains"),
    [
        ("样例.md", "# 小结\n没有联网", "没有联网"),
        ("表格.csv", '栏目,结果\n延迟,"120, 180"', "延迟 | 120, 180"),
        ("说明.txt", "\ufeff项目调研记录", "项目调研记录"),
        (
            "网页.HTML",
            '<html><head>忽略</head><p>结果 &amp; 来源</p><script>忽略</script><img src="https://example.invalid"></html>',
            "结果 & 来源",
        ),
        ("调研.Markdown", "# 语音调研\n重点", "重点"),
        ("报告.htm", "<p>一</p><style>忽略</style><p>二</p>", "一\n二"),
    ],
)
def test_report_formats(user, name, body, contains):
    report = upload(user, name, body)
    text = report["entry"]["body"]
    assert contains in text and "忽略" not in text and "example.invalid" not in text


def test_real_pdf_docx_text_and_table_extraction(user):
    pdf = upload(user, "report.pdf", pdf_data())["entry"]
    assert "Sample research report" in pdf["body"]
    docx = upload(user, "访谈.docx", docx_data())["entry"]
    assert "语音模型调研报告" in docx["body"] and "样本 | 15 条" in docx["body"]
    assert docx["category"] == "investigation"


@pytest.mark.parametrize("encrypted", [True, False])
def test_no_ocr_no_password_prompts(user, encrypted):
    pdf = PdfWriter()
    pdf.add_blank_page(200, 200)
    if encrypted:
        pdf.encrypt("fictional")
    stream = io.BytesIO()
    pdf.write(stream)
    result = upload(user, "no_text.pdf", stream.getvalue(), status=422)
    assert result["error"]["code"] == ("unsafe_file" if encrypted else "empty")


@pytest.mark.parametrize(
    "name",
    [
        "../report.md",
        "file/xx.md",
        "/root.txt",
        "a\\b.md",
        ".a.txt",
        "~doc.md",
        "x.sh.txt",
        "report.env.md",
        "report.js.txt",
        "report.command.pdf",
        "a.bat.txt",
        "b%2F.md",
        "c\r.md",
        "evil\u202efile.txt",
        "sub:dir.md",
        "a?" + "x.pdf",
        "不支持.xls",
        "a" * 241 + ".md",
    ],
)
def test_reject_unsafe_filenames(name):
    with pytest.raises(ReadIssue):
        safe_filename(name)


@pytest.mark.parametrize(
    ("name", "data", "reason"),
    [
        ("bad.pdf", b"definitely not PDF", "unsafe_file"),
        ("bad.docx", b"%PDF-1.4", "unsafe_file"),
        ("bad.md", b"PK\x03\x04evil", "unsafe_file"),
        ("bad.txt", b"%PDF-1.4", "unsafe_file"),
        ("report.txt", b"--\x00--", "unsafe_file"),
        ("report.txt", b"\xff", "invalid_text"),
        ("report.txt", b"   \n", "empty"),
        ("report.csv", b"a,b\n1", "invalid_text"),
        ("report.csv", b"single column", "invalid_text"),
        ("report.html", b"no tags", "invalid_text"),
        ("report.md", b"<script>fake()</script>", "unsafe_file"),
        ("report.txt", b"SQLite format 3", "unsafe_file"),
        ("report.md", b"MZfake", "unsafe_file"),
        ("report.md", ("密钥：" + "假" * 8).encode(), "sensitive"),
        ("report.txt", b"x" * (MAX_TEXT + 1), "too_large"),
        ("report.txt", b"x" * (MAX_BYTES + 1), "too_large"),
    ],
)
def test_invalid_document_rejected(name, data, reason):
    with pytest.raises(ReadIssue) as issue:
        extract(name, data)
    assert issue.value.code == reason


@pytest.mark.parametrize(
    ("bad_name", "payload", "code"),
    [
        ("../escape.xml", b"<test/>", "unsafe_file"),
        ("word/activeX/code.xml", b"<test/>", "unsafe_file"),
        ("word/vbaProject.bin", b"junk", "unsafe_file"),
        ("word/padding.txt", b"x" * 200000, "too_large"),
        ("word/macro.xml", b'<x TargetMode="External"/>', "unsafe_file"),
        ("word/unsafe.xml", b'<!DOCTYPE demo [<!ENTITY x "a">]><test>&x;</test>', "unsafe_file"),
    ],
)
def test_unsafe_archive_members_rejected_before_open(bad_name, payload, code):
    buf = io.BytesIO(docx_data())
    with zipfile.ZipFile(buf, "a", compression=zipfile.ZIP_DEFLATED) as pkg:
        pkg.writestr(bad_name, payload)
    with pytest.raises(ReadIssue) as issue:
        extract("file.docx", buf.getvalue())
    assert issue.value.code == code


def test_document_worker_timeout_has_bounded_error(monkeypatch):
    def timeout(*args, **kwargs):
        assert kwargs["timeout"] <= 10
        assert all(k not in kwargs["env"] for k in ("HOME", "SSH_AUTH_SOCK", "OPENAI_API_KEY"))
        raise TimeoutExpired("parser", 10)

    monkeypatch.setattr(documents.subprocess, "run", timeout)
    with pytest.raises(ReadIssue, match="timeout"):
        extract("example.pdf", pdf_data())


def test_no_link_redirect_or_file_outside_authorization(tmp_path):
    safe = tmp_path / "safe"
    safe.mkdir()
    file = tmp_path / "doc.txt"
    file.write_text("不在选择范围")
    (safe / "link.txt").symlink_to(file)
    (safe / "hard.txt").hardlink_to(file)
    (safe / "sub").symlink_to(tmp_path, target_is_directory=True)
    for path in [
        safe / "link.txt",
        safe / "hard.txt",
        safe / "sub" / "doc.txt",
        safe / ".." / "doc.txt",
        Path("relative.txt"),
    ]:
        with pytest.raises(ReadIssue):
            read_bytes(path)


def test_actual_body_limits_and_exact_upload_path(user):
    assert len(upload(user, "large.txt", "资料" * 45000)["entry"]["body"]) == 90000
    assert upload(user, "excess.txt", "a" * (MAX_BYTES + 1), status=413)["error"]["code"] == "too_large"
    result = call(
        user, "library/import", "POST", 422, confirm=True, filename="x.txt", content="not.base64"
    )
    assert result["error"]["code"] == "invalid_text"
    for method, route in (
        ("POST", "library/import/"),
        ("POST", "sources"),
        ("PATCH", "projects/" + "a" * 32),
    ):
        assert (
            call(user, route, method, 413, content="X" * 9000)["error"]["code"] == "request_too_large"
        )
