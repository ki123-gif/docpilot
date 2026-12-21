"""Extract documents in a time-limited child, preserving PDF page and text section boundaries."""

import io
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from threading import BoundedSemaphore

MAX_PAGES = 300
MAX_CHARACTERS = 2_000_000
CHUNK_SIZE = 800
OVERLAP = 100
PARSER_SLOTS = BoundedSemaphore(2)


class PdfError(Exception):
    """A safe explanation for a document that could not be processed."""


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f\u200b\ufeff\ud800-\udfff]", "", text)
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _extract(data: bytes) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise PdfError("Password-protected PDFs are not supported.")
    if len(reader.pages) > MAX_PAGES:
        raise PdfError(f"PDF exceeds the {MAX_PAGES}-page limit.")

    pages = []
    scans = []
    total = 0
    for page in reader.pages:
        content = clean_text(page.extract_text() or "")
        total += len(content)
        if total > MAX_CHARACTERS:
            raise PdfError("PDF exceeds the extracted text limit.")
        pages.append(content)
        if not content and len(page.images):
            scans.append(len(pages))
    return {"pages": pages, "scans": scans}


def _word_text(data: bytes) -> str:
    """Read the main WordprocessingML part only. Never extract files or resolve links."""
    from xml.parsers import expat
    from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

    limit = 16 * 1024 * 1024
    with ZipFile(io.BytesIO(data)) as archive:
        parts = archive.namelist()
        if len(parts) > 4096 or parts.count("word/document.xml") != 1 or "[Content_Types].xml" not in parts:
            raise PdfError("Invalid Word document.")
        info = archive.getinfo("word/document.xml")
        if info.file_size > limit or info.flag_bits & 1 or info.compress_type not in (ZIP_DEFLATED, ZIP_STORED):
            raise PdfError("Word document is encrypted or too large.")
        with archive.open(info) as part:
            xml = part.read(limit + 1)
        if len(xml) > limit:
            raise PdfError("Word document is too large.")

    namespaces = {
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
    }
    stack = []
    out = io.StringIO()

    def start(tag, attrs):
        ns, _, name = tag.rpartition(" ")
        name = name if ns in namespaces else ""
        if not stack and name != "document":
            raise PdfError("Invalid Word document.")
        if len(stack) >= 128:
            raise PdfError("Word document is too complex.")
        stack.append(name)
        if name in ("br", "cr", "tab") and "body" in stack:
            out.write("\t" if name == "tab" else "\n")

    def end(tag):
        name = stack.pop()
        if name == "p":
            out.write(" " if "tc" in stack else "\n")
        if name == "tc":
            out.write(" | ")
        if name == "tr":
            out.write("\n")

    def chars(text):
        if stack and stack[-1] == "t" and "body" in stack and "del" not in stack:
            out.write(text)
            if out.tell() > MAX_CHARACTERS:
                raise PdfError("Document exceeds the extracted text limit.")

    def reject(*args):
        raise PdfError("Unsupported declaration in Word document.")

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.StartDoctypeDeclHandler = parser.ExternalEntityRefHandler = reject
    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, chars
    parser.Parse(xml, True)
    return out.getvalue()


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("gb18030")


def _sections(data: bytes, kind: str) -> list[str]:
    raw = _word_text(data) if kind == "docx" else _decode(data)
    if len(raw) > MAX_CHARACTERS:
        raise PdfError("Document exceeds the extracted text limit.")
    if re.search(r"[\x00-\x08\x0e-\x1f\x7f]", raw):
        raise PdfError("Expected a text document.")
    text = clean_text(raw.replace("\f", "\n"))
    if not text:
        raise PdfError("No readable text found.")
    # One non-overlapping section per chunk. Its stable number is used in citations.
    sections = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            lower = end - CHUNK_SIZE // 3
            boundary = text.rfind("\n", lower, end)
            if boundary == -1:
                boundary = max(text.rfind(mark, lower, end) for mark in "。！？.!? ")
            if boundary >= lower:
                end = boundary + 1
        section = text[start:end].strip()
        if section:
            sections.append(section)
        start = end
    return sections


def recognize(data: bytes, kind: str, pages: list[int]) -> list[str]:
    """Send only to the private Compose service, never to a model provider."""
    import httpx2

    if len(pages) > 20:
        raise PdfError("OCR supports up to 20 scanned pages per file.")
    if os.environ.get("DOCPILOT_CONTAINER") != "1":
        raise PdfError("Local OCR unavailable. Use the Docker deployment.")
    try:
        response = httpx2.post(
            f"http://ocr:8080/recognize/{kind}", content=data,
            headers={"X-Pages": ",".join(map(str, pages))}, timeout=62,
            trust_env=False, follow_redirects=False,
        )
        if response.status_code == 413:
            raise PdfError("OCR image dimensions exceed the limit.")
        if response.status_code == 504:
            raise PdfError("OCR timed out.")
        if response.status_code in (400, 422):
            raise PdfError("OCR could not read the image.")
        response.raise_for_status()
        texts = response.json()["pages"]
        if (not isinstance(texts, list) or len(texts) != len(pages)
                or any(not isinstance(t, str) for t in texts)):
            raise ValueError
        return [clean_text(t) if any(c.isalnum() for c in t) else "" for t in texts]
    except httpx2.TimeoutException as exc:
        raise PdfError("OCR timed out.") from exc
    except (httpx2.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise PdfError("Local OCR unavailable.") from exc


def extract_pages(data: bytes, kind: str = "pdf") -> tuple[list[str], list[int]]:
    if kind in {"jpg", "jpeg", "png"}:
        text = recognize(data, kind, [1])[0]
        if not text:
            raise PdfError("OCR found no readable text.")
        return _sections(text.encode("utf-8"), "txt"), [1]
    try:
        with PARSER_SLOTS:
            worker = subprocess.run(
                [sys.executable, "-I", "-B", str(Path(__file__).resolve()), kind],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=30,
                check=True,
            )
        result = json.loads(worker.stdout)
    except subprocess.TimeoutExpired as exc:
        raise PdfError("Document processing timed out.") from exc
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        raise PdfError("Could not extract text from this document.") from exc
    if "error" in result:
        raise PdfError(result["error"])
    pages = result["pages"]
    scans = result.get("scans", [])
    if scans:
        texts = recognize(data, "pdf", scans)
        for page, text in zip(scans, texts, strict=True):
            pages[page - 1] = text
    if sum(map(len, pages)) > MAX_CHARACTERS:
        raise PdfError("Document exceeds the extracted text limit.")
    if not any(pages):
        raise PdfError("OCR found no readable text." if scans else "No readable text found.")
    return pages, [number for number in scans if pages[number - 1]]


def page_chunks(pages: list[str]) -> Iterator[tuple[int, str]]:
    for page_number, text in enumerate(pages, start=1):
        start = 0
        while start < len(text):
            end = min(start + CHUNK_SIZE, len(text))
            if end < len(text):
                # Prefer a nearby sentence or line boundary, keeping the slice verbatim.
                lower = end - CHUNK_SIZE // 4
                boundary = max(text.rfind(mark, lower, end) for mark in "\n。！？.!? ")
                if boundary >= lower:
                    end = boundary + 1
            chunk = text[start:end].strip()
            if chunk:
                yield page_number, chunk
            if end == len(text):
                break
            start = end - OVERLAP


if __name__ == "__main__":
    try:
        kind = sys.argv[1]
        data = sys.stdin.buffer.read()
        output = _extract(data) if kind == "pdf" else {"pages": _sections(data, kind)}
    except PdfError as exc:
        output = {"error": str(exc)}
    sys.stdout.buffer.write(json.dumps(output, ensure_ascii=False).encode("utf-8"))
