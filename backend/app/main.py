from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.api.v1.auth import router as auth_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.documents import router as documents_router
from app.api.v1.knowledge_bases import router as knowledge_bases_router
from app.api.v1.notebook import router as notebook_router
from app.api.v1.overview import router as overview_router
from app.api.v1.rag import router as rag_router

from .services.document_worker import lifespan
from .core.request_logging import RequestLogging
from .db.session import get_engine

app = FastAPI(
    lifespan=lifespan,
    title="DocPilot API",
    description="AI Knowledge Base Platform",
    version="0.1.0",
)
app.add_middleware(RequestLogging)
app.include_router(auth_router, prefix="/api/v1")
app.include_router(notebook_router, prefix="/api/v1")
app.include_router(overview_router, prefix="/api/v1")
app.include_router(knowledge_bases_router, prefix="/api/v1")
app.include_router(documents_router, prefix="/api/v1")
app.include_router(rag_router, prefix="/api/v1")
app.include_router(conversations_router, prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    # Default errors may include raw credentials, document text or a model's entire input.
    messages = {
        "missing": "Field required",
        "extra_forbidden": "Unexpected field",
        "string_too_short": "Value too short",
        "string_too_long": "Value too long",
        "uuid_parsing": "Invalid identifier",
        "json_invalid": "Invalid JSON",
    }
    details = []
    for error in exc.errors():
        kind = error["type"]
        loc = error["loc"]
        if kind == "extra_forbidden":
            loc = loc[:-1]  # Unknown field names are user input too.
        details.append({"loc": loc, "type": kind, "msg": messages.get(kind, "Invalid value")})
    return JSONResponse({"detail": details}, status_code=422)


@app.exception_handler(SQLAlchemyError)
async def database_error(request: Request, exc: SQLAlchemyError):
    # Keep a diagnostic category on the correlated access event, never the SQL or its values.
    request.state.database_error = type(exc).__name__
    return JSONResponse({"detail": "Database operation failed"}, status_code=503)


@app.get("/")
async def root():
    return {
        "message": "Welcome to DocPilot API"
    }


@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "docpilot-api"
    }


@app.get("/health/db")
def database_health_check():
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, ValidationError):
        raise HTTPException(status_code=503, detail="Database unavailable") from None

    return {"status": "ok", "database": "postgresql", "connection": "connected"}
