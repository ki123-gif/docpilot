"""PostgreSQL-backed document work. No transaction is held during parsing or embedding."""
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from hashlib import sha256
import logging
from threading import Event, Thread
from time import monotonic
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from app.db.session import get_db, get_engine
from app.models import Document, DocumentChunk
from app.schemas.document import DocumentResponse
from app.services import model_client
from app.services.chunk_indexing import MAX_BATCH_SIZE, bounded_batch, save_vectors
from app.services.document_service import MAX_FILE_BYTES, get_document, prepare_chunks
from app.services.document_storage import document_path
from app.services.pdf_processing import PdfError

log = logging.getLogger(__name__)
LEASE = timedelta(seconds=30)
RENEW_SECONDS = 10
# Allow a slow parser + OCR or embedding request, but never renew a hung task forever.
RENEW_WINDOW = 90
DELAYS = (5, 20)
IDLE_SECONDS = 5
_wake = Event()


def notify() -> None:
    """Wake this process only after the queued task has committed."""
    _wake.set()


@dataclass(frozen=True)
class Work:
    id: UUID
    token: UUID
    kind: str
    digest: str | None
    indexing: bool
    position: int
    space: str | None
    started: float = field(default_factory=monotonic)


@dataclass
class ActiveLease:
    # The worker publishes a single immutable snapshot. A stale read is harmless
    # because renewal must still match the live task token in PostgreSQL.
    work: Work | None = None


def renew(db: Session, work: Work) -> bool:
    if monotonic() - work.started >= RENEW_WINDOW:
        return False
    renewed = db.scalar(
        update(Document)
        .where(Document.id == work.id, Document.status == "processing",
               Document.task_token == work.token, Document.task_due > func.now())
        .values(task_due=func.now() + LEASE, updated_at=Document.updated_at)
        .returning(Document.id)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return renewed is not None


def heartbeat(stop: Event, active: ActiveLease):
    while not stop.wait(RENEW_SECONDS):
        work = active.work
        if work is None:
            continue
        try:
            with Session(get_engine()) as db:
                renew(db, work)
        except Exception as exc:
            log.error("Document lease renewal failed: %s", type(exc).__name__)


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
    if action == "retry":
        notify()
    return result


def claim(db: Session) -> Work | None:
    while True:
        doc = db.scalar(select(Document).where(
            Document.status == "processing", Document.task_due <= func.now()
        ).order_by(Document.task_due, Document.id).limit(1).with_for_update(skip_locked=True))
        if not doc:
            db.rollback()
            return None
        if not doc.task_token:
            break
        # A worker exited without releasing the lease. Bound crash loops too.
        if doc.retry_count < len(DELAYS):
            doc.retry_count += 1
            break
        doc.task, doc.status = "failed", "failed"
        doc.task_due = doc.task_token = None
        doc.error_message = "Processing interrupted repeatedly."
        db.commit()
        # Keep draining other due jobs without waiting for the next idle poll.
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
                      .order_by(DocumentChunk.chunk_index).limit(MAX_BATCH_SIZE)).all()
    db.commit()
    if not rows:
        raise RuntimeError("Missing document chunks")
    rows = bounded_batch(rows)
    vectors = model_client.embed([r.content for r in rows])
    doc = current(db, work)
    if doc:
        if save_vectors(db, rows, vectors, space, DocumentChunk.document_id == work.id) != len(rows):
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


def run_one(db: Session, active: ActiveLease | None = None) -> bool:
    work = claim(db)
    if not work:
        return False
    if active is not None:
        active.work = work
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
    finally:
        if active is not None:
            active.work = None
    return True


def serve(stop: Event, active: ActiveLease):
    while not stop.is_set():
        # Clear before querying so a concurrent upload cannot lose its wake-up.
        _wake.clear()
        if stop.is_set():
            break
        try:
            with Session(get_engine()) as db:
                if run_one(db, active):
                    continue
        except Exception as exc:
            log.error("Document queue unavailable: %s", type(exc).__name__)
        # Poll for delayed retries, expired leases and other processes' uploads.
        _wake.wait(IDLE_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # TestClient uses isolated tables on a single connection and drives run_one explicitly.
    if get_db in app.dependency_overrides:
        yield
        return
    stop = Event()
    active = ActiveLease()
    watcher = Thread(target=heartbeat, args=(stop, active), daemon=True, name="document-heartbeat")
    thread = Thread(target=serve, args=(stop, active), daemon=True, name="document-worker")
    watcher.start()
    thread.start()
    try:
        yield
    finally:
        stop.set()
        notify()
        watcher.join(timeout=2)
        thread.join(timeout=2)
