from collections.abc import Sequence
from hashlib import sha256
from pathlib import PureWindowsPath
from uuid import UUID, uuid4

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk, KnowledgeBase
from app.schemas.document import DocumentResponse
from app.services.document_storage import MAX_FILE_BYTES, read_original, remove_documents, store_document
from app.services.pdf_processing import PdfError, extract_pages, page_chunks


def _require_base(db: Session, owner_id: UUID, base_id: UUID, *, lock: bool = False):
    statement = select(KnowledgeBase.id).where(
        KnowledgeBase.id == base_id, KnowledgeBase.owner_id == owner_id
    )
    if lock:
        statement = statement.with_for_update()
    if db.scalar(statement) is None:
        raise HTTPException(404, "Knowledge base not found")


def get_document(
    db: Session, owner_id: UUID, base_id: UUID, document_id: UUID, *, lock: bool = False
) -> Document:
    statement = (
        select(Document)
        .join(KnowledgeBase)
        .where(
            KnowledgeBase.owner_id == owner_id,
            Document.knowledge_base_id == base_id,
            Document.id == document_id,
        )
    )
    if lock:
        statement = statement.with_for_update(of=Document)
    document = db.scalar(statement)
    if document is None:
        raise HTTPException(404, "Document not found")
    return document


IMAGE_TYPES = {
    "png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    "jpg": ("image/jpeg", b"\xff\xd8\xff"),
    "jpeg": ("image/jpeg", b"\xff\xd8\xff"),
}


_MIME = {
    "pdf": {"application/pdf"},
    **{kind: {mime} for kind, (mime, _) in IMAGE_TYPES.items()},
    "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/zip"},
    "txt": {"text/plain"},
    "md": {"text/plain", "text/markdown", "text/x-markdown"},
    "markdown": {"text/plain", "text/markdown", "text/x-markdown"},
}


def _read_document(upload: UploadFile) -> tuple[str, str, bytes]:
    name = (upload.filename or "").strip()
    if not name or len(name) > 255 or PureWindowsPath(name).name != name or not name.isprintable():
        raise HTTPException(422, "Invalid filename")
    kind = PureWindowsPath(name).suffix.lower().lstrip(".")
    mime = (upload.content_type or "").split(";", 1)[0].strip().lower()
    if kind not in _MIME or mime not in _MIME[kind] | {"application/octet-stream", ""}:
        raise HTTPException(415, "Expected PDF, DOCX, TXT, Markdown, PNG or JPEG")
    if upload.size is not None and upload.size > MAX_FILE_BYTES:
        raise HTTPException(413, "Document exceeds the 10 MiB limit")
    try:
        data = upload.file.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise HTTPException(503, "Could not read uploaded document") from None
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "Document exceeds the 10 MiB limit")
    if not data:
        raise HTTPException(422, "Empty document")
    if kind == "pdf":
        if not data.startswith(b"%PDF-"):
            raise HTTPException(415, "Missing PDF signature")
        if b"%%EOF" not in data[-1024:]:
            raise HTTPException(422, "Incomplete PDF")
    elif kind in IMAGE_TYPES:
        if not data.startswith(IMAGE_TYPES[kind][1]):
            raise HTTPException(415, "Invalid image signature")
    elif kind == "docx":
        if not data.startswith(b"PK\x03\x04"):
            raise HTTPException(415, "Expected a DOCX package")
    elif data.startswith((b"%PDF-", b"PK\x03\x04", b"\xd0\xcf\x11\xe0",
                          IMAGE_TYPES["png"][1], IMAGE_TYPES["jpg"][1])) or (
        b"\x00" in data and not data.startswith((b"\xff\xfe", b"\xfe\xff"))
    ):
        raise HTTPException(415, "Expected a text file")
    return name, kind, data


def prepare_chunks(document_id: UUID, data: bytes, kind: str):
    pages, ocr_pages = extract_pages(data, kind)
    chunks = [
        {"document_id": document_id, "chunk_index": index, "page_number": page, "content": text}
        for index, (page, text) in enumerate(page_chunks(pages))
    ]
    if not chunks:
        raise PdfError("No readable text.")
    return len(pages), chunks, ocr_pages


def duplicate(db: Session, base_id: UUID, digest: str, data: bytes):
    match = db.scalar(select(Document).where(Document.knowledge_base_id == base_id,
                                             Document.content_sha256 == digest))
    if match:
        return match
    # Files from before this migration have no hash. Only inspect equal-sized
    # originals in this library. No bulk rewrite of pre-existing duplicates.
    legacy = db.scalars(select(Document).where(Document.knowledge_base_id == base_id,
                       Document.content_sha256.is_(None), Document.size_bytes == len(data)))
    for doc in legacy:
        try:
            kind = doc.filename.rsplit(".", 1)[-1].lower()
            if read_original(doc.id, kind, size=doc.size_bytes, digest=None) == data:
                return doc
        except FileNotFoundError:
            continue
        except OSError:
            raise HTTPException(503, "Could not verify stored document") from None
    return None


def upload_document(
    db: Session, owner_id: UUID, base_id: UUID, upload: UploadFile, *, background: bool = False
) -> DocumentResponse:
    _require_base(db, owner_id, base_id)
    name, kind, data = _read_document(upload)
    digest = sha256(data).hexdigest()
    # Serialize the short check-and-store step across concurrent uploads to one library.
    _require_base(db, owner_id, base_id, lock=True)
    existing = duplicate(db, base_id, digest, data)
    if existing:
        raise HTTPException(409, {"code": "duplicate", "document_id": str(existing.id), "filename": existing.filename})
    document_id = uuid4()
    document = Document(
        id=document_id, knowledge_base_id=base_id, filename=name, size_bytes=len(data),
        content_sha256=digest, task="queued" if background else None,
        task_due=func.now() if background else None,
    )
    # Publish processing status before parsing, releasing the database connection.
    with store_document(document_id, kind, data):
        db.add(document)
        db.flush()
        result = DocumentResponse.model_validate(document)
        db.commit()
    if background:
        return result

    try:
        page_count, chunks, ocr_pages = prepare_chunks(document_id, data, kind)
    except PdfError as exc:
        document = get_document(db, owner_id, base_id, document_id, lock=True)
        document.status = "failed"
        document.error_message = str(exc)
        db.commit()
        raise HTTPException(422, {"document_id": str(document_id), "error": str(exc)}) from exc

    try:
        # A concurrent delete may have removed the document while the worker ran.
        document = get_document(db, owner_id, base_id, document_id, lock=True)
        db.execute(insert(DocumentChunk), chunks)
        document.page_count = page_count
        document.ocr_pages = ocr_pages
        document.chunk_count = len(chunks)
        document.status = "ready"
        db.flush()
        result = DocumentResponse.model_validate(document)
        db.commit()
        return result
    except SQLAlchemyError:
        db.rollback()
        db.execute(
            update(Document)
            .where(Document.id == document_id, Document.status == "processing")
            .values(status="failed", error_message="Could not save extracted text.")
        )
        db.commit()
        raise HTTPException(503, "Could not save extracted text") from None


def list_documents(
    db: Session, owner_id: UUID, base_id: UUID, offset: int, limit: int,
    ids: list[UUID] | None = None,
) -> Sequence[Document]:
    _require_base(db, owner_id, base_id)
    query = select(Document).where(Document.knowledge_base_id == base_id)
    if ids is not None:
        query = query.where(Document.id.in_(ids))
    return db.scalars(
        query.order_by(Document.created_at.desc(), Document.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()


def list_chunks(
    db: Session, owner_id: UUID, base_id: UUID, document_id: UUID, offset: int, limit: int,
    page_number: int | None = None,
) -> Sequence[DocumentChunk]:
    get_document(db, owner_id, base_id, document_id)
    query = select(DocumentChunk).where(DocumentChunk.document_id == document_id)
    if page_number is not None:
        query = query.where(DocumentChunk.page_number == page_number)
    return db.scalars(query.order_by(DocumentChunk.chunk_index).offset(offset).limit(limit)).all()


def delete_document(db: Session, owner_id: UUID, base_id: UUID, document_id: UUID) -> None:
    document = get_document(db, owner_id, base_id, document_id, lock=True)
    with remove_documents([(document.id, document.filename)]):
        db.delete(document)
        db.commit()
