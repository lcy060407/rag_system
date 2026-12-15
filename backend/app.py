from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.auth_middleware import authenticate_request
from backend.config import cors_allowed_origins, load_runtime_config
from backend.rag.rerank import log_rerank_startup_status

if sys.platform.startswith("win"):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

load_runtime_config()
log_rerank_startup_status()

@asynccontextmanager
async def lifespan(app: FastAPI):
    from backend.services.auth_service import init_auth_db
    from backend.services.chat_job_service import recover_interrupted_jobs, shutdown_jobs

    init_auth_db()
    recover_interrupted_jobs()
    yield
    await shutdown_jobs()


app = FastAPI(title="RAG Teaching Assistant API", lifespan=lifespan)
app.middleware("http")(authenticate_request)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from backend.api import (  # noqa: E402
    auth,
    cache,
    chat,
    conversations,
    documents,
    file_manager,
    health,
    images,
    memory,
    profile,
    quizzes,
)

app.include_router(auth.router)
app.include_router(health.router)
app.include_router(documents.router)
app.include_router(images.router)
app.include_router(chat.router)
app.include_router(cache.router)
app.include_router(profile.router)
app.include_router(file_manager.router)
app.include_router(conversations.router)
app.include_router(memory.router)
app.include_router(quizzes.router)
