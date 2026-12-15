from __future__ import annotations

import asyncio
import json
import os
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from backend.config import as_bool
from backend.core.user_context import get_current_user, use_user
from backend.schemas import ChatJobCreate, ChatRequest, ChatResponse
from backend.services import chat_job_service as jobs

router = APIRouter()


def force_multimodal(request):
    if as_bool(os.getenv("CHAT_FORCE_MULTIMODAL"), False):
        return request.model_copy(update={"vlm_enhanced": True})
    return request


@router.post("/api/chat/requests", status_code=202)
async def create_request(request: ChatJobCreate):
    return jobs.submit(force_multimodal(request))


@router.get("/api/chat/requests/{request_id}")
async def read_request(request_id: str):
    return jobs.public_job(jobs.get_job(request_id))


@router.get("/api/conversations/{conversation_id}/requests")
async def read_requests(conversation_id: str):
    return jobs.list_jobs(conversation_id)


@router.get("/api/chat/requests/{request_id}/events")
async def request_events(request_id: str):
    jobs.get_job(request_id)
    user = get_current_user()

    async def events():
        # Streaming can outlive the authentication middleware's request scope.
        with use_user(user):
            revision = -1
            idle = 0
            while True:
                job = jobs.public_job(jobs.get_job(request_id))
                if job["revision"] != revision:
                    revision = job["revision"]
                    yield f"id: {revision}\nevent: snapshot\ndata: {json.dumps(job, ensure_ascii=False)}\n\n"
                    idle = 0
                if job["status"] in jobs.TERMINAL:
                    return
                idle += 1
                if idle >= 60:
                    yield ": keepalive\n\n"
                    idle = 0
                await asyncio.sleep(0.15)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    # Compatibility endpoint shares the same durable job and evidence pipeline.
    request_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{request.conversation_id}:{request.client_user_message_id}").hex if request.client_user_message_id else uuid.uuid4().hex
    payload = ChatJobCreate(**request.model_dump(exclude={"conversation_id"}), conversation_id=request.conversation_id or f"conv_{uuid.uuid4().hex}", request_id=request_id)
    job = jobs.submit(force_multimodal(payload))
    while job["status"] not in jobs.TERMINAL:
        await asyncio.sleep(0.2)
        job = jobs.public_job(jobs.get_job(job["id"]))
    if job["status"] == "failed":
        raise HTTPException(job.get("error_status") or 502, job["error"])
    return ChatResponse(**job["result"])
