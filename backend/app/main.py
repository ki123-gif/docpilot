from fastapi import FastAPI

app = FastAPI(
    title="DocPilot API",
    description="AI Knowledge Base Platform",
    version="0.1.0",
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
