from fastapi import FastAPI

from app.routers import auth, documents, health, users

app = FastAPI(title="DocAI")
for module in (health, auth, users, documents):
    app.include_router(module.router)
