import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.core.config import get_settings


logger = logging.getLogger(__name__)


FORMATS = {"pdf", "docx", "txt", "md", "markdown", "png", "jpg", "jpeg"}


def document_path(document_id: UUID, kind: str) -> Path:
    if kind not in FORMATS:
        raise ValueError("Unsupported document extension")
    return get_settings().document_storage_dir / f"{document_id}.{kind}"


def pdf_path(document_id: UUID) -> Path:
    return document_path(document_id, "pdf")


@contextmanager
def store_document(document_id: UUID, kind: str, data: bytes) -> Iterator[None]:
    path = document_path(document_id, kind)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        file = path.open("xb")
    except OSError as exc:
        raise HTTPException(503, "Document storage is unavailable") from exc
    try:
        with file:
            file.write(data)
        yield
    except BaseException as exc:
        path.unlink(missing_ok=True)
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
        for path, pending in reversed(staged):
            pending.rename(path)
        raise
    for _, pending in staged:
        try:
            pending.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not purge staged document %s", pending.name)
