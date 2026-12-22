import os
from io import BytesIO
from uuid import UUID

import pytest
from pypdf import PdfWriter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.models import Document, DocumentChunk
from app.services.document_service import MAX_FILE_BYTES
from app.services.pdf_processing import CHUNK_SIZE, OVERLAP, clean_text, page_chunks


BASE = "/api/v1/knowledge-bases"


def make_pdf(*pages):
    buffer = BytesIO()
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdf = Canvas(buffer)
    for text in pages:
        pdf.setFont("STSong-Light", 12)
        for line, part in enumerate(text.splitlines()):
            pdf.drawString(40, 760 - line * 16, part)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def upload(client, path, headers, data, name="资料.pdf", mime="application/pdf"):
    return client.post(path, headers=headers, files={"file": (name, data, mime)})


@pytest.fixture
def library(client, owner):
    _, headers = owner
    response = client.post(BASE, headers=headers, json={"name": "Research"})
    assert response.status_code == 201
    return f"{BASE}/{response.json()['id']}/documents", headers


def test_pdf_upload_clean_text_page_numbers_pagination_and_delete(client, library, tmp_path, connection):
    path, headers = library
    long_text = "\n".join("知识库文档检索与文本切片。" * 3 for _ in range(32))
    data = make_pdf(long_text, "", "第三页   验收内容")
    uploaded = upload(client, path, headers, data)
    assert uploaded.status_code == 201, uploaded.text
    doc = uploaded.json()
    assert doc["status"] == "ready" and doc["error_message"] is None
    assert doc["filename"] == "资料.pdf" and doc["size_bytes"] == len(data)
    assert doc["page_count"] == 3 and doc["chunk_count"] >= 3
    assert "storage_path" not in doc
    saved = tmp_path / f"{doc['id']}.pdf"
    assert saved.read_bytes() == data
    if os.name == "posix":
        assert saved.stat().st_mode & 0o077 == 0
    url = f"{path}/{doc['id']}"
    assert client.get(url, headers=headers).json() == doc
    assert client.get(path, headers=headers).json() == [doc]
    chunks = client.get(url + "/chunks", headers=headers).json()
    assert [chunk["chunk_index"] for chunk in chunks] == list(range(doc["chunk_count"]))
    assert {chunk["page_number"] for chunk in chunks} == {1, 3}
    assert all(0 < len(chunk["content"]) <= CHUNK_SIZE for chunk in chunks)
    assert "知识库文档检索" in chunks[0]["content"]
    assert chunks[-1]["content"] == "第三页 验收内容"
    page = client.get(url + "/chunks?offset=1&limit=1", headers=headers)
    assert page.json() == chunks[1:2]
    assert client.delete(url, headers=headers).status_code == 204
    assert not saved.exists()
    assert client.get(url, headers=headers).status_code == 404
    assert client.get(url + "/chunks", headers=headers).status_code == 404
    assert client.delete(url, headers=headers).status_code == 404
    assert connection.scalar(select(func.count()).select_from(DocumentChunk)) == 0


@pytest.mark.parametrize("name, kind, mime", [
    ("图.PNG", "png", "image/png"), ("photo.jpg", "jpg", "image/jpeg"), ("photo.jpeg", "jpeg", "image/jpeg"),
])
def test_image_ocr_original_and_access(client, library, other, monkeypatch, tmp_path, name, kind, mime):
    from PIL import Image

    path, headers = library
    output = BytesIO()
    Image.new("RGB", (60, 80), "white").save(output, "PNG" if kind == "png" else "JPEG")
    data = output.getvalue()
    calls = []

    def recognize(raw, fmt, pages):
        calls.append((raw, fmt, pages))
        return ["借阅期限为二十八天。" * 120]

    monkeypatch.setattr("app.services.pdf_processing.recognize", recognize)
    result = upload(client, path, headers, data, name, mime)
    assert result.status_code == 201, result.text
    assert calls == [(data, kind, [1])]
    doc = result.json()
    assert doc["ocr_pages"] == [1] and doc["page_count"] == doc["chunk_count"] > 1
    url = f"{path}/{doc['id']}"
    original = client.get(url + "/image", headers=headers)
    assert original.content == data and original.headers["content-type"] == mime
    assert "no-store" in original.headers["cache-control"]
    assert original.headers["x-content-type-options"] == "nosniff"
    assert client.get(url + "/pdf", headers=headers).status_code == 404
    assert client.get(url + "/image", headers=other[1]).status_code == 404
    assert client.get(url + "/image").status_code == 401
    (tmp_path / f"{doc['id']}.{kind}").write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    assert client.get(url + "/image", headers=headers).status_code == 503
    assert client.delete(url, headers=headers).status_code == 204
    assert not list(tmp_path.iterdir())


def test_original_integrity_and_legacy_fallback(client, library, other, connection, tmp_path):
    path, headers = library
    data = make_pdf("Verify the original")
    doc = upload(client, path, headers, data).json()
    original = tmp_path / f"{doc['id']}.pdf"
    url = f"{path}/{doc['id']}/pdf"
    assert client.get(url, headers=headers).content == data
    changed = bytearray(data)
    changed[len(data) // 2] ^= 1
    original.write_bytes(changed)
    assert client.get(url, headers=other[1]).status_code == 404
    mismatch = client.get(url, headers=headers)
    assert mismatch.status_code == 503
    assert mismatch.json() == {"detail": "Document storage is unavailable"}
    assert str(tmp_path) not in mismatch.text
    original.write_bytes(data)
    connection.execute(update(Document).values(content_sha256=None))
    connection.commit()
    assert client.get(url, headers=headers).content == data
    original.write_bytes(b"?" + data[1:])
    assert client.get(url, headers=headers).status_code == 503
    original.write_bytes(data[:-1])
    assert client.get(url, headers=headers).status_code == 503
    original.unlink()
    assert client.get(url, headers=headers).status_code == 404


def test_ocr_keeps_physical_pages_and_skips_native_text(client, library, monkeypatch):
    from PIL import Image

    path, headers = library
    buffer = BytesIO()
    pdf = Canvas(buffer)
    image = Image.new("RGB", (100, 100), "white")
    pdf.drawString(20, 700, "Native")
    pdf.drawInlineImage(image, 10, 100)
    pdf.showPage()
    pdf.showPage()
    for _ in range(2):
        pdf.drawInlineImage(image, 10, 100)
        pdf.showPage()
    pdf.save()

    def recognize(raw, fmt, pages):
        assert raw == buffer.getvalue() and fmt == "pdf" and pages == [3, 4]
        return ["扫描" * 600, ""]

    monkeypatch.setattr("app.services.pdf_processing.recognize", recognize)
    result = upload(client, path, headers, buffer.getvalue())
    assert result.status_code == 201, result.text
    doc = result.json()
    assert doc["page_count"] == 4 and doc["ocr_pages"] == [3]
    url = f"{path}/{doc['id']}"
    assert client.get(url + "/image", headers=headers).status_code == 404
    chunks = client.get(url + "/chunks?page_number=3", headers=headers).json()
    assert len(chunks) == 2 and all(row["page_number"] == 3 for row in chunks)
    assert client.get(url + "/chunks?page_number=3&offset=1&limit=1", headers=headers).json() == chunks[1:]
    assert client.get(url + "/chunks?page_number=2", headers=headers).json() == []
    assert client.get(url + "/chunks?page_number=0", headers=headers).status_code == 422


def test_ocr_caps_and_empty_text(monkeypatch):
    from app.services.pdf_processing import PdfError, extract_pages, recognize

    with pytest.raises(PdfError, match="20 scanned pages"):
        recognize(b"", "pdf", list(range(1, 22)))
    monkeypatch.setattr("app.services.pdf_processing.recognize", lambda *_: [""])
    with pytest.raises(PdfError, match="no readable text"):
        extract_pages(b"", "png")


def test_poll_only_requested_documents_in_current_library(client, library, other):
    path, headers = library
    first, second, third = [
        upload(client, path, headers, name.encode(), name + ".txt", "text/plain").json()["id"]
        for name in ("one", "two", "three")
    ]
    foreign = client.post(BASE, headers=headers, json={"name": "Other"}).json()["id"]
    foreign_path = f"{BASE}/{foreign}/documents"
    outside = upload(client, foreign_path, headers, b"four", "four.txt", "text/plain").json()["id"]
    ids = [first, third, outside]
    result = client.get(path, headers=headers, params={"ids": ids}).json()
    assert [row["id"] for row in result] == [third, first]
    assert client.get(path, headers=headers, params={"ids": ids, "offset": 1}).json() == result[1:]
    assert client.get(path, headers=headers, params={"ids": [second] * 51}).status_code == 422
    assert client.get(path, headers=other[1], params={"ids": ids}).status_code == 404


def test_clean_and_split_without_losing_text():
    assert clean_text("  A\x00  \tB\r\n\n\nC\u200b  ") == "A B\n\nC"
    text = "".join(chr(0x4E00 + i) for i in range(1900))
    parts = [part for _, part in page_chunks([text])]
    assert len(parts) == 3
    assert parts[0][-OVERLAP:] == parts[1][:OVERLAP]
    assert parts[0] + "".join(part[OVERLAP:] for part in parts[1:]) == text


def test_invalid_files_are_rejected_before_storage(client, library, tmp_path):
    path, headers = library
    valid = make_pdf("Valid")
    for data, name, mime, expected in (
        (valid, "bad.txt", "application/pdf", 415),
        (b"\xff\xd8\xffimage", "photo.md", "text/markdown", 415),
        (b"\x89PNG\r\n\x1a\nimage", "photo.txt", "text/plain", 415),
        (valid, "bad.png", "image/png", 415),
        (b"\xff\xd8\xff", "wrong.png", "image/png", 415),
        (b"\xff\xd8\xff", "wrong.jpg", "image/png", 415),
        (b"\x89PNG\r\n\x1a\n", "wrong.jpeg", "image/jpeg", 415),
        (valid, "bad.pdf", "text/plain", 415),
        (valid, "../escape.pdf", "application/pdf", 422),
        (b"", "empty.pdf", "application/pdf", 422),
        (b"not a PDF", "fake.pdf", "application/pdf", 415),
        (b"%PDF-1.7\ntruncated", "broken.pdf", "application/pdf", 422),
        (b"x" * (MAX_FILE_BYTES + 1), "big.pdf", "application/pdf", 413),
        (b"x" * (MAX_FILE_BYTES + 100_000), "too-big.pdf", "application/pdf", 413),
    ):
        response = upload(client, path, headers, data, name, mime)
        assert response.status_code == expected, (name, response.text)
    assert client.get(path, headers=headers).json() == []
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("case", ["scanned", "encrypted", "corrupt", "too_many_pages"])
def test_failed_processing_has_no_partial_chunks(client, library, tmp_path, case):
    path, headers = library
    if case == "scanned":
        buffer = BytesIO()
        canvas = Canvas(buffer)
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (320, 120), "white")
        ImageDraw.Draw(image).text((10, 20), "Scanned text without a text layer", fill="black")
        canvas.drawInlineImage(image, 40, 500)
        canvas.save()
        data = buffer.getvalue()
    elif case == "corrupt":
        data = b"%PDF-1.7\ninvalid content\n%%EOF"
    else:
        pdf = PdfWriter()
        for _ in range(301 if case == "too_many_pages" else 1):
            pdf.add_blank_page(width=100, height=100)
        if case == "encrypted":
            pdf.encrypt("test-password")
        buffer = BytesIO()
        pdf.write(buffer)
        data = buffer.getvalue()
    response = upload(client, path, headers, data)
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    url = f"{path}/{detail['document_id']}"
    doc = client.get(url, headers=headers).json()
    assert doc["status"] == "failed" and doc["chunk_count"] == 0
    assert doc["error_message"] == detail["error"]
    if case == "scanned":
        assert "OCR" in doc["error_message"]
    if case == "too_many_pages":
        assert "300" in doc["error_message"]
    assert client.get(url + "/chunks", headers=headers).json() == []
    assert client.delete(url, headers=headers).status_code == 204
    assert not list(tmp_path.iterdir())


def test_document_permissions_and_wrong_parent(client, library, other, tmp_path):
    path, headers = library
    _, outsider = other
    data = make_pdf("Owner only")
    doc = upload(client, path, headers, data).json()
    url = f"{path}/{doc['id']}"
    for credentials, status in (({}, 401), (outsider, 404)):
        assert upload(client, path, credentials, data).status_code == status
        assert client.get(path, headers=credentials).status_code == status
        assert client.get(url, headers=credentials).status_code == status
        assert client.get(url + "/chunks", headers=credentials).status_code == status
        assert client.delete(url, headers=credentials).status_code == status
    for credentials in (headers, outsider):
        second = client.post(BASE, headers=credentials, json={"name": "Second"}).json()
        wrong = f"{BASE}/{second['id']}/documents/{doc['id']}"
        assert client.get(wrong, headers=credentials).status_code == 404
        assert client.get(wrong + "/chunks", headers=credentials).status_code == 404
        assert client.delete(wrong, headers=credentials).status_code == 404
    assert client.get(url, headers=headers).json() == doc
    assert len(list(tmp_path.glob("*.pdf"))) == 1


def test_same_filenames_and_deleting_library(client, library, tmp_path, connection):
    path, headers = library
    first = upload(client, path, headers, make_pdf("First")).json()
    second = upload(client, path, headers, make_pdf("Second")).json()
    assert first["id"] != second["id"]
    assert len(list(tmp_path.glob("*.pdf"))) == 2
    assert client.get(path + "?limit=1", headers=headers).json() == [second]
    assert client.get(path + "?offset=1", headers=headers).json() == [first]
    assert client.delete(path.removesuffix("/documents"), headers=headers).status_code == 204
    assert not list(tmp_path.iterdir())
    for table in (Document, DocumentChunk):
        assert connection.scalar(select(func.count()).select_from(table)) == 0


def test_rollback_restores_file_when_database_rejects_delete(client, library, tmp_path, connection):
    path, headers = library
    data = make_pdf("Keep this PDF")
    doc = upload(client, path, headers, data).json()
    url = f"{path}/{doc['id']}"
    connection.exec_driver_sql("CREATE TEMP TABLE guard (id uuid REFERENCES pg_temp.documents(id))")
    connection.exec_driver_sql("INSERT INTO guard VALUES (%s)", (UUID(doc["id"]),))
    connection.commit()
    failed = client.delete(url, headers=headers)
    assert failed.status_code == 503
    assert failed.json() == {"detail": "Database operation failed"}
    assert "x-request-id" in failed.headers and "no-store" in failed.headers["cache-control"]
    assert client.get(url, headers=headers).json() == doc
    assert (tmp_path / f"{doc['id']}.pdf").read_bytes() == data
    assert not list(tmp_path.glob("*.deleting"))
    connection.exec_driver_sql("DELETE FROM pg_temp.guard")
    connection.commit()
    assert client.delete(url, headers=headers).status_code == 204


def test_storage_failure_does_not_create_a_record(client, library, tmp_path, monkeypatch):
    path, headers = library
    blocked = tmp_path / "not-a-directory"
    blocked.write_bytes(b"keep")
    monkeypatch.setattr(get_settings(), "document_storage_dir", blocked)
    response = upload(client, path, headers, make_pdf("Cannot store"))
    assert response.status_code == 503
    assert blocked.read_bytes() == b"keep"
    assert client.get(path, headers=headers).json() == []


def test_batch_rollback_keeps_restoring_after_one_storage_failure(tmp_path, monkeypatch, caplog):
    from pathlib import Path
    from uuid import uuid4
    from fastapi import HTTPException
    from app.services.document_storage import remove_documents

    monkeypatch.setattr(get_settings(), "document_storage_dir", tmp_path)
    ids = [uuid4() for _ in range(3)]
    paths = [tmp_path / f"{doc_id}.txt" for doc_id in ids]
    for path in paths:
        path.write_bytes(b"test")
    rename = Path.rename

    def restore(path, target):
        if path.suffix == ".deleting" and target == paths[1]:
            raise OSError("private-test-path")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", restore)
    with pytest.raises(HTTPException) as error:
        with remove_documents((doc_id, "test.txt") for doc_id in ids):
            raise RuntimeError("simulated rollback")
    assert error.value.status_code == 503
    assert paths[0].read_bytes() == paths[2].read_bytes() == b"test"
    pending, = tmp_path.glob("*.deleting")
    assert pending.read_bytes() == b"test" and not paths[1].exists()
    assert "private-test-path" not in caplog.text and str(ids[1]) not in caplog.text


def test_chunk_write_failure_rolls_back_partial_results(client, library, connection):
    path, headers = library
    connection.exec_driver_sql(
        "ALTER TABLE pg_temp.document_chunks ADD CONSTRAINT first_only CHECK (chunk_index = 0)"
    )
    connection.commit()
    response = upload(client, path, headers, make_pdf("First", "Second"))
    assert response.status_code == 503
    doc, = client.get(path, headers=headers).json()
    assert doc["status"] == "failed" and doc["chunk_count"] == 0
    assert connection.scalar(select(func.count()).select_from(DocumentChunk)) == 0
    connection.rollback()
    assert client.delete(f"{path}/{doc['id']}", headers=headers).status_code == 204


def test_max_page_pdf_preserves_source_pages_across_batches(client, library):
    path, headers = library
    # A blank page shifts all subsequent chunk indices relative to PDF page numbers.
    pages = [f"第{number}页借阅规则" if number != 100 else "" for number in range(1, 301)]
    pages[-1] = "\n".join(f"第300页第{i}条" + "借阅申请须经审核。" * 3 for i in range(32))
    response = upload(client, path, headers, make_pdf(*pages))
    assert response.status_code == 201, response.text
    doc = response.json()
    assert doc["status"] == "ready" and doc["page_count"] == 300
    url = f"{path}/{doc['id']}/chunks"
    chunks = []
    for offset in range(0, doc["chunk_count"], 100):
        batch = client.get(url, headers=headers, params={"limit": 100, "offset": offset})
        assert batch.status_code == 200
        assert len(batch.json()) == min(100, doc["chunk_count"] - offset)
        chunks.extend(batch.json())

    assert [c["chunk_index"] for c in chunks] == list(range(doc["chunk_count"]))
    assert [(c["page_number"], c["content"]) for c in chunks[:298]] == [
        (number, text) for number, text in enumerate(pages[:-1], start=1) if text
    ]
    last = chunks[298:]
    assert len(last) >= 2
    assert all(c["page_number"] == 300 and c["content"] in pages[-1] for c in last)
    assert last[0]["content"].startswith("第300页第0条")
    assert last[-1]["content"].endswith(pages[-1].splitlines()[-1])


def test_reader_pdf_and_local_digest_are_private_and_verbatim(client, library, other):
    path, headers = library
    pages = ["入馆时请出示员工证。", "", "试用期员工的借阅期限为 28 天。"]
    data = make_pdf(*pages)
    doc = upload(client, path, headers, data).json()
    url = f"{path}/{doc['id']}"
    for route in ("/pdf", "/overview"):
        assert client.get(url + route).status_code == 401
        assert client.get(url + route, headers=other[1]).status_code == 404
    pdf = client.get(url + "/pdf", headers=headers)
    assert pdf.headers["content-type"] == "application/pdf"
    assert "no-store" in pdf.headers["cache-control"] and pdf.content == data
    overview = client.get(url + "/overview", headers=headers).json()
    assert overview["readable_pages"] == 2
    assert len(set(overview["questions"])) >= 3
    assert "试用期员工的借阅期限是多久？" in overview["questions"]
    assert [p["page_number"] for p in overview["points"]] == [1, 3]
    assert all(p["text"] in pages[p["page_number"] - 1] for p in overview["points"])
    assert client.delete(url, headers=headers).status_code == 204
    for route in ("/pdf", "/overview"):
        assert client.get(url + route, headers=headers).status_code == 404


def test_overview_scans_full_document_and_bounds_output():
    from uuid import uuid4
    from app.services.reading_service import extract

    chunks = [DocumentChunk(id=uuid4(), chunk_index=i, page_number=i+1,
                            content=f"重复的页眉标题。第{i+1}页说明了第{i+1}项专项检查的注意事项。")
              for i in range(300)]
    result = extract(chunks)
    assert result.readable_pages == 300 and len(result.points) == 8
    assert len(result.questions) == 5
    assert result.points[0].page_number <= 38 and result.points[-1].page_number > 262
    for point in result.points:
        assert point.chunk_id == chunks[point.chunk_index].id
        assert point.text in chunks[point.chunk_index].content
        assert "重复的页眉" not in point.text


def test_synthesis_requires_selection_and_sends_only_excerpts(client, library, other, monkeypatch):
    from app.services import model_client
    from app.schemas.document import Synthesis

    path, headers = library
    doc = upload(client, path, headers, make_pdf("项目简介。", "项目包含三项内容。")).json()
    url = f"{path}/{doc['id']}"
    sent = []

    def generate(passages):
        sent.append(passages)
        return Synthesis(summary="项目分为三项。", questions=[])

    monkeypatch.setattr(model_client, "synthesize", generate)
    overview = client.get(url + "/overview", headers=headers).json()
    assert client.post(url + "/synthesis", headers=headers).status_code == 422
    assert client.post(url + "/synthesis?generation=deepseek-flash", headers=headers).status_code == 409
    target = url + "/synthesis?generation=local"
    assert client.post(target, headers=other[1]).status_code == 404
    assert not sent
    result = client.post(target, headers=headers).json()
    assert sent == [[p["text"] for p in overview["points"]]]
    assert result["summary"] and result["questions"] == overview["questions"]


def test_outline_skips_repeated_titles_preserving_pdf_page_numbers():
    from uuid import uuid4
    from app.services.reading_service import extract

    titles = ["第一章 目的", "第一章 目的", "第二章 申请流程", "结论"]
    chunks = [DocumentChunk(id=uuid4(), chunk_index=i, page_number=i + 2,
                            content=title + "\n请向管理员提交借阅申请。")
              for i, title in enumerate(titles)]
    result = extract(chunks)
    assert [(s.page_number, s.title) for s in result.outline] == [
        (2, titles[0]), (4, titles[2]), (5, titles[3])
    ]
    assert "请向管理员提交借阅申请" in result.overview


def _word_package(body, declaration=""):
    from zipfile import ZipFile, ZIP_DEFLATED
    package = BytesIO()
    with ZipFile(package, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", declaration +
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body>' + body + '</w:body></w:document>')
    return package.getvalue()


@pytest.mark.parametrize("name,mime,encoding", [
    ("制度.TXT", "text/plain", "gb18030"),
    ("制度.md", "text/markdown", "utf-8-sig"),
    ("制度.markdown", "application/octet-stream", "utf-16"),
])
def test_text_formats_sections_and_storage(client, library, other, tmp_path, name, mime, encoding):
    path, headers = library
    text = "# 章节标题\n" + "借阅期限为 28 天。\n" * 100 + "最后一段。"
    raw = text.encode(encoding)
    res = upload(client, path, headers, raw, name, mime)
    assert res.status_code == 201, res.text
    doc = res.json()
    stored = tmp_path / (doc["id"] + "." + name.split(".")[-1].lower())
    assert stored.read_bytes() == raw
    url = path + "/" + doc["id"]
    assert client.get(url + "/pdf", headers=headers).status_code == 404
    assert client.get(url + "/chunks", headers=other[1]).status_code == 404
    chunks = client.get(url + "/chunks", headers=headers).json()
    assert len(chunks) == doc["chunk_count"] == doc["page_count"] >= 2
    assert [s["page_number"] for s in chunks] == list(range(1, len(chunks) + 1))
    assert "".join(s["content"] for s in chunks).replace("\n", "") == text.replace("\n", "")
    assert client.get(url + "/overview", headers=headers).json()["outline"][0]["title"] == "# 章节标题"
    assert client.delete(url, headers=headers).status_code == 204
    assert not stored.exists()


def test_word_runs_table_and_mixed_library_delete(client, library, tmp_path):
    path, headers = library
    data = _word_package(
        "<w:p><w:r><w:t>借阅</w:t></w:r><w:r><w:t>规则</w:t></w:r></w:p>"
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>期限</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>30 天</w:t></w:r></w:p></w:tc></w:tr></w:tbl>")
    response = upload(client, path, headers, data, "条款.docx",
                      "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert response.status_code == 201, response.text
    doc = response.json()
    url = path + "/" + doc["id"]
    assert (tmp_path / (doc["id"] + ".docx")).read_bytes() == data
    chunk = client.get(url + "/chunks", headers=headers).json()[0]
    assert "借阅规则" in chunk["content"] and "期限 | 30 天" in chunk["content"]
    assert upload(client, path, headers, make_pdf("First")).status_code == 201
    assert client.delete(path.removesuffix("/documents"), headers=headers).status_code == 204
    assert not list(tmp_path.iterdir())


def test_reject_invalid_text_and_word(client, library):
    path, headers = library
    for name, data, status in [
        ("fake.txt", b"%PDF-invalid", 415), ("binary.md", b"abc\x00xyz", 415),
        ("blank.txt", b"  \n ", 422), ("old.doc", b"not docx", 415),
        ("invalid.docx", b"PK\x03\x04abc", 422),
        ("decl.docx", _word_package("<w:p><w:r><w:t>Body</w:t></w:r></w:p>",
                                    "<!DOCTYPE document>"), 422),
    ]:
        response = upload(client, path, headers, data, name, "application/octet-stream")
        assert response.status_code == status, name
    assert all(d["status"] == "failed" for d in client.get(path, headers=headers).json())
