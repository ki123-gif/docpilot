"""PostgreSQL-backed document work. No transaction is held during parsing or embedding."""
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
import logging
from threading import Event, Thread
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from app.db.session import get_db, get_engine
from app.models import Document, DocumentChunk
from app.schemas.document import DocumentResponse
from app.services import model_client
from app.services.document_service import MAX_FILE_BYTES, get_document, prepare_chunks
from app.services.document_storage import document_path
from app.services.pdf_processing import PdfError
from app.services.rag_service import BATCH_SIZE

log = logging.getLogger(__name__)
LEASE = timedelta(seconds=100)
DELAYS = (5, 20)


@dataclass(frozen=True)
class Work:
    id: UUID
    token: UUID
    kind: str
    digest: str | None
    indexing: bool
    position: int
    space: str | None


def control(db: Session, owner: UUID, base: UUID, document: UUID, action: str):
    doc = get_document(db, owner, base, document, lock=True)
    if action == "cancel" and doc.task and doc.status == "processing":
        doc.task, doc.status, doc.task_due = "cancelled", "failed", None
    elif action == "retry" and doc.status == "failed":
        doc.task, doc.status, doc.task_due = "queued", "processing", func.now()
        doc.retry_count = 0
    else:
        raise HTTPException(409, "Task state changed")
    doc.task_token = None
    doc.error_message = None
    db.flush()
    result = DocumentResponse.model_validate(doc)
    db.commit()
    return result


def claim(db: Session) -> Work | None:
    doc = db.scalar(select(Document).where(
        Document.status == "processing", Document.task_due <= func.now()
    ).order_by(Document.task_due, Document.id).limit(1).with_for_update(skip_locked=True))
    if not doc:
        db.rollback()
        return None
    if doc.task_token:
        # A worker exited without releasing the lease. Bound crash loops too.
        if doc.retry_count >= len(DELAYS):
            doc.task, doc.status = "failed", "failed"
            doc.task_due = doc.task_token = None
            doc.error_message = "Processing interrupted repeatedly."
            db.commit()
            return None
        doc.retry_count += 1
    token = uuid4()
    doc.task = "indexing" if doc.chunk_count else "parsing"
    doc.task_token = token
    doc.task_due = func.now() + LEASE
    doc.error_message = None
    work = Work(doc.id, token, doc.filename.rsplit(".", 1)[-1].lower(), doc.content_sha256,
                bool(doc.chunk_count), doc.indexed_chunks, doc.task_space)
    db.commit()
    return work


def current(db: Session, work: Work):
    # Cancellation, deletion and reclaiming a lease all invalidate old results.
    return db.scalar(select(Document).where(
        Document.id == work.id, Document.status == "processing", Document.task_token == work.token
    ).with_for_update().execution_options(populate_existing=True))


def release(db, doc):
    doc.retry_count = 0
    doc.task_token = None
    if doc.indexed_chunks == doc.chunk_count:
        doc.status, doc.task, doc.task_due = "ready", "completed", None
    else:
        doc.task, doc.task_due = "indexing", func.now()
    db.commit()


def parse(db: Session, work: Work):
    with document_path(work.id, work.kind).open("rb") as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES or (work.digest and sha256(data).hexdigest() != work.digest):
        raise PdfError("Stored file does not match the uploaded document.")
    pages, chunks, ocr_pages = prepare_chunks(work.id, data, work.kind)
    doc = current(db, work)
    if doc:
        db.execute(insert(DocumentChunk), chunks)
        doc.page_count, doc.chunk_count = pages, len(chunks)
        doc.ocr_pages = ocr_pages
        release(db, doc)


def embed_batch(db: Session, work: Work):
    space = model_client.embedding_space()
    offset = work.position if work.space == space else 0
    rows = db.execute(select(DocumentChunk.id, DocumentChunk.content)
                      .where(DocumentChunk.document_id == work.id, DocumentChunk.chunk_index >= offset)
                      .order_by(DocumentChunk.chunk_index).limit(BATCH_SIZE)).all()
    db.commit()
    if not rows:
        raise RuntimeError("Missing document chunks")
    vectors = model_client.embed([r.content for r in rows])
    doc = current(db, work)
    if doc:
        for row, vector in zip(rows, vectors, strict=True):
            result = db.execute(update(DocumentChunk).where(DocumentChunk.id == row.id,
                                DocumentChunk.document_id == work.id)
                                .values(embedding=vector, embedding_space=space))
            if result.rowcount != 1:
                raise RuntimeError("Missing document chunk")
        doc.indexed_chunks, doc.task_space = offset + len(rows), space
        release(db, doc)


def fail(db: Session, work: Work, message: str, transient: bool):
    db.rollback()
    doc = current(db, work)
    if not doc:
        return
    doc.task_token = None
    doc.error_message = message
    if transient and doc.retry_count < len(DELAYS):
        doc.task = "retry_wait"
        doc.task_due = func.now() + timedelta(seconds=DELAYS[doc.retry_count])
        doc.retry_count += 1
    else:
        doc.task, doc.status, doc.task_due = "failed", "failed", None
    db.commit()


def run_one(db: Session) -> bool:
    work = claim(db)
    if not work:
        return False
    try:
        if work.indexing:
            embed_batch(db, work)
        else:
            parse(db, work)
    except PdfError as exc:
        fail(db, work, str(exc), "timed out" in str(exc) or str(exc) == "Local OCR unavailable.")
    except (HTTPException, OSError):
        fail(db, work, "Embedding unavailable." if work.indexing else "Original unavailable.", True)
    except Exception as exc:
        log.error("Document task error: %s", type(exc).__name__)
        fail(db, work, "Processing interrupted.", True)
    return True


def serve(stop: Event):
    while not stop.is_set():
        try:
            with Session(get_engine()) as db:
                if run_one(db):
                    continue
        except Exception as exc:
            log.error("Document queue unavailable: %s", type(exc).__name__)
        stop.wait(1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # TestClient uses isolated tables on a single connection and drives run_one explicitly.
    if get_db in app.dependency_overrides:
        yield
        return
    stop = Event()
    thread = Thread(target=serve, args=(stop,), daemon=True, name="document-worker")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)
