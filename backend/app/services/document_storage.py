import logging
import os
import stat
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.core.config import get_settings


logger = logging.getLogger(__name__)


MAX_FILE_BYTES = 10 * 1024 * 1024
FORMATS = {"pdf", "docx", "txt", "md", "markdown", "png", "jpg", "jpeg"}


def document_path(document_id: UUID, kind: str) -> Path:
    if kind not in FORMATS:
        raise ValueError("Unsupported document extension")
    return get_settings().document_storage_dir / f"{document_id}.{kind}"


class OriginalMismatch(OSError):
    """The stored original does not agree with the document record."""


def read_original(document_id: UUID, kind: str, *, size: int, digest: str | None) -> bytes:
    """Read only a regular file from the managed store. Legacy rows may lack a digest."""
    path = document_path(document_id, kind)
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or not 0 < size <= MAX_FILE_BYTES or before.st_size != size:
        raise OriginalMismatch()
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise OriginalMismatch()
        data = stream.read(size + 1)
    if len(data) != size or (digest is not None and sha256(data).hexdigest() != digest):
        raise OriginalMismatch()
    return data


def pdf_path(document_id: UUID) -> Path:
    return document_path(document_id, "pdf")


@contextmanager
def store_document(document_id: UUID, kind: str, data: bytes) -> Iterator[None]:
    path = document_path(document_id, kind)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        file = open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600))
    except OSError as exc:
        raise HTTPException(503, "Document storage is unavailable") from exc
    try:
        with file:
            file.write(data)
        yield
    except BaseException as exc:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.error("Could not purge an uncommitted document")
        if isinstance(exc, OSError):
            raise HTTPException(503, "Could not store the document") from exc
        raise


@contextmanager
def remove_documents(documents: Iterable[tuple[UUID, str]]) -> Iterator[None]:
    # Stage only the files selected by the ownership-checked database operation.
    staged = []
    try:
        for document_id, filename in documents:
            path = document_path(document_id, filename.rsplit(".", 1)[-1].lower())
            pending = path.with_suffix(f".{uuid4().hex}.deleting")
            try:
                path.rename(pending)
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise HTTPException(503, "Could not remove the document") from exc
            staged.append((path, pending))
        yield
    except BaseException:
        # A single storage error must not skip all other originals in this library.
        failed = 0
        for path, pending in reversed(staged):
            try:
                pending.rename(path)
            except OSError:
                failed += 1
        if failed:
            logger.error("Failed to restore %d staged documents", failed)
            raise HTTPException(503, "Document storage recovery required") from None
        raise
    for _, pending in staged:
        try:
            pending.unlink(missing_ok=True)
        except OSError:
            logger.error("Could not purge a staged document")
