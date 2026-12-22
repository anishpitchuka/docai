from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import settings
from app.ranking import embedder, reranker
from app.routers import ask, auth, documents, health, search, users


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
