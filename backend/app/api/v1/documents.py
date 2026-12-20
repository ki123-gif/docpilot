from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.document import ChunkResponse, Digest, DocumentResponse, Synthesis
from app.services import document_worker, model_client, reading_service
from app.services.document_storage import pdf_path
from app.services import document_service as service


router = APIRouter(prefix="/knowledge-bases/{knowledge_base_id}/documents", tags=["Documents"])
CurrentUser = Annotated[User, Depends(get_current_user)]
Database = Annotated[Session, Depends(get_db)]
Offset = Annotated[int, Query(ge=0, le=2_147_483_647)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    responses={202: {"model": DocumentResponse, "description": "Stored and queued"}},
    max_body_size=service.MAX_FILE_BYTES + 64 * 1024,
    form_limits={"max_files": 1, "max_fields": 0},
)
def upload_document(
    knowledge_base_id: UUID,
    file: Annotated[UploadFile, File(description="Text PDF (up to 300 pages), DOCX, TXT or Markdown, up to 10 MiB")],
    user: CurrentUser,
    db: Database,
    response: Response,
    background: bool = False,
):
    """Use background=true for durable parsing and indexing. Duplicate content returns 409."""
    result = service.upload_document(db, user.id, knowledge_base_id, file, background=background)
    if background:
        response.status_code = status.HTTP_202_ACCEPTED
    return result


@router.post("/{document_id}/task", response_model=DocumentResponse)
def control_task(knowledge_base_id: UUID, document_id: UUID, action: Literal["cancel", "retry"],
                 user: CurrentUser, db: Database):
    """Cancel pending work or resume a failed/cancelled upload from the last committed batch."""
    return document_worker.control(db, user.id, knowledge_base_id, document_id, action)


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    knowledge_base_id: UUID, user: CurrentUser, db: Database, offset: Offset = 0, limit: Limit = 20
):
    return service.list_documents(db, user.id, knowledge_base_id, offset, limit)


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(knowledge_base_id: UUID, document_id: UUID, user: CurrentUser, db: Database):
    return service.get_document(db, user.id, knowledge_base_id, document_id)


@router.get("/{document_id}/chunks", response_model=list[ChunkResponse])
def list_chunks(
    knowledge_base_id: UUID,
    document_id: UUID,
    user: CurrentUser,
    db: Database,
    offset: Offset = 0,
    limit: Limit = 20,
):
    return service.list_chunks(db, user.id, knowledge_base_id, document_id, offset, limit)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(knowledge_base_id: UUID, document_id: UUID, user: CurrentUser, db: Database):
    service.delete_document(db, user.id, knowledge_base_id, document_id)


@router.get("/{document_id}/pdf", response_class=Response,
            responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}})
def read_pdf(knowledge_base_id: UUID, document_id: UUID, user: CurrentUser, db: Database):
    """Return the owner's original PDF for the embedded reader."""
    doc = service.get_document(db, user.id, knowledge_base_id, document_id)
    if not doc.filename.lower().endswith(".pdf"):
        raise HTTPException(404, "PDF not found")
    if doc.status != "ready":
        raise HTTPException(409, "Document is not ready")
    try:
        with pdf_path(document_id).open("rb") as file:
            data = file.read(service.MAX_FILE_BYTES + 1)
    except FileNotFoundError:
        raise HTTPException(404, "Document not found") from None
    except OSError:
        raise HTTPException(503, "Document storage is unavailable") from None
    if len(data) != doc.size_bytes or not data.startswith(b"%PDF-"):
        raise HTTPException(503, "Document storage is unavailable")
    return Response(data, media_type="application/pdf", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": 'attachment; filename="document.pdf"',
    })


@router.get("/{document_id}/overview", response_model=Digest)
def read_overview(knowledge_base_id: UUID, document_id: UUID, user: CurrentUser, db: Database):
    """Local, extractive summary and questions. Includes all readable pages in selection."""
    return reading_service.overview(db, user.id, knowledge_base_id, document_id)


@router.post("/{document_id}/synthesis", response_model=Synthesis)
def synthesize(knowledge_base_id: UUID, document_id: UUID, user: CurrentUser, db: Database,
               generation: str):
    """Explicit single generation using only the local overview's excerpts."""
    if generation != model_client.generation_id():
        raise HTTPException(409, "Generation model changed")
    owner = user.id
    digest = reading_service.overview(db, owner, knowledge_base_id, document_id)
    db.commit()
    result = model_client.synthesize([p.text for p in digest.points])
    service.get_document(db, owner, knowledge_base_id, document_id)
    result.questions = reading_service.supported_questions(result.questions, digest)
    return result
