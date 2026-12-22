import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import settings
from app.ranking import embedder, reranker
from app.routers import ask, auth, documents, health, search, users
from app.storage import StorageDown

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Load the models before taking requests, so the first question is not a slow one."""
    embedder()
    if settings.rerank:
        reranker()
    yield


app = FastAPI(title="DocAI", lifespan=lifespan)
for module in (health, auth, users, documents, search, ask):
    app.include_router(module.router)


@app.exception_handler(StorageDown)
def storage_down(_: Request, error: StorageDown) -> JSONResponse:
    log.error("file storage: %s", error)
    return JSONResponse({"detail": "File storage is not responding. Please try again."}, 503)
