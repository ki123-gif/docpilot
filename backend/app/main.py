from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.api.v1.auth import router as auth_router

from .db.session import get_engine

app = FastAPI(
    title="DocPilot API",
    description="AI Knowledge Base Platform",
    version="0.1.0",
    
)
app.include_router(
    auth_router,
    prefix="/api/v1"
)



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

    return {"status": "ok", "database": "postgresql"}
