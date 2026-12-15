"""Durable, idempotent chat jobs, independent of browser connections."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from backend.core.ids import chat_task_key
from backend.core.user_context import UserIdentity, get_current_user, use_user
from backend.schemas import ChatJobCreate, ChatRequest
from backend.services.answer_service import generate_answer
from backend.services.conversation_service import append_message, ensure_conversation_for_chat, read_conversation
from backend.services.retrieval_service import normalize_chat_document_ids, refresh_memory_candidates
from backend.storage.sqlite import metadata_connection

logger = logging.getLogger("api_server")
_tasks: dict[str, asyncio.Task] = {}
TERMINAL = {"completed", "failed"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_job(request_id: str) -> dict[str, Any]:
    with metadata_connection() as db:
        row = db.execute("SELECT * FROM chat_requests WHERE id = ?", (request_id,)).fetchone()
    if not row:
        raise HTTPException(404, "请求不存在。")
    job = dict(row)
    read_conversation(job["conversation_id"])
    return job


def public_job(job: dict[str, Any]) -> dict[str, Any]:
    result = {key: job[key] for key in (
        "id", "conversation_id", "user_message_id", "assistant_message_id",
        "status", "stage", "answer", "error", "error_status", "revision", "created_at", "updated_at",
    )}
    result["sources"] = json.loads(job["sources_json"])
    result["related_images"] = json.loads(job["images_json"])
    result["result"] = json.loads(job["response_json"]) if job["response_json"] else None
    return result


def list_jobs(conversation_id: str) -> list[dict[str, Any]]:
    read_conversation(conversation_id)
    with metadata_connection() as db:
        rows = db.execute("SELECT * FROM chat_requests WHERE conversation_id = ? ORDER BY created_at", (conversation_id,)).fetchall()
    return [public_job(dict(row)) for row in rows]


def submit(payload: ChatJobCreate) -> dict[str, Any]:
    # No await between checking, reserving and scheduling: one ASGI worker owns jobs.
    request = ChatRequest(**payload.model_dump(exclude={"request_id"}))
    if not request.question.strip():
        raise HTTPException(400, "问题不能为空。")
    request.client_user_message_id = request.client_user_message_id or f"user_{payload.request_id}"
    if len(request.client_user_message_id) > 120 or not all(c.isalnum() or c in "-_" for c in request.client_user_message_id):
        raise HTTPException(400, "消息 ID 无效。")
    encoded = json.dumps(request.model_dump(), ensure_ascii=False, sort_keys=True)
    with metadata_connection() as db:
        existing = db.execute("SELECT * FROM chat_requests WHERE id = ? OR (conversation_id = ? AND user_message_id = ?)", (payload.request_id, request.conversation_id, request.client_user_message_id)).fetchone()
    if existing:
        if existing["payload_json"] != encoded:
            raise HTTPException(409, "请求 ID 已用于其他问题。")
        return public_job(get_job(existing["id"]))
    documents = normalize_chat_document_ids(request)
    if not 1 <= len(documents) <= 3:
        raise HTTPException(400, "请选择 1 至 3 个文档。")
    ensure_conversation_for_chat(conversation_id=request.conversation_id, question=request.question, document_ids=documents, level=request.level, mode=request.mode, chat_mode="fast_text" if request.vlm_enhanced is False else "multimodal")
    append_message(conversation_id=request.conversation_id, role="user", content=request.question, document_ids=documents, message_id=request.client_user_message_id, level=request.level, mode=request.mode, chat_mode="fast_text" if request.vlm_enhanced is False else "multimodal")
    timestamp = now()
    with metadata_connection() as db:
        db.execute("INSERT INTO chat_requests (id,conversation_id,user_message_id,assistant_message_id,payload_json,status,stage,created_at,updated_at) VALUES (?,?,?,?,?,'running','reading',?,?)", (payload.request_id, request.conversation_id, request.client_user_message_id, f"assistant_{payload.request_id}", encoded, timestamp, timestamp))
    user = get_current_user()
    task_key = chat_task_key(user.id if user else None, payload.request_id)
    task = asyncio.create_task(run_job(payload.request_id, request, user=user))
    _tasks[task_key] = task
    task.add_done_callback(lambda _: _tasks.pop(task_key, None))
    return public_job(get_job(payload.request_id))


def update_job(request_id: str, **updates: Any) -> None:
    updates["updated_at"] = now()
    with metadata_connection() as db:
        db.execute(f"UPDATE chat_requests SET {', '.join(key+' = ?' for key in updates)}, revision = revision + 1 WHERE id = ? AND status NOT IN ('completed','failed')", (*updates.values(), request_id))


async def run_job(
    request_id: str, request: ChatRequest, user: UserIdentity | None = None
) -> None:
    # asyncio tasks normally copy context, but binding explicitly also protects
    # against future refactors that schedule work after the request has returned.
    with use_user(user):
        await _run_job(request_id, request)


async def _run_job(request_id: str, request: ChatRequest) -> None:
    answer = ""
    last_flush = 0.0

    async def progress(*, stage=None, delta=None, evidence=None, sources=None, images=None):
        nonlocal answer, last_flush
        changes = {}
        if delta:
            answer += delta
        if stage:
            changes["stage"] = stage
        if evidence is not None:
            changes["evidence_json"] = json.dumps(evidence, ensure_ascii=False)
            changes["sources_json"] = json.dumps([s.model_dump() for s in sources], ensure_ascii=False)
            changes["images_json"] = json.dumps([i.model_dump() for i in images], ensure_ascii=False)
        if changes or time.monotonic() - last_flush >= 0.1:
            changes["answer"] = answer
            update_job(request_id, **changes)
            last_flush = time.monotonic()

    try:
        response = await generate_answer(request, progress)
        job = get_job(request_id)
        response.conversation_id = request.conversation_id
        response.user_message_id = job["user_message_id"]
        response.assistant_message_id = job["assistant_message_id"]
        message = append_message(
            conversation_id=request.conversation_id, role="assistant", content=response.answer,
            document_ids=normalize_chat_document_ids(request), message_id=job["assistant_message_id"],
            level=request.level, mode=request.mode,
            chat_mode="fast_text" if request.vlm_enhanced is False else "multimodal",
            sources=response.sources, related_images=response.related_images, inline_image_refs=response.inline_image_refs,
        )
        update_job(request_id, status="completed", stage="completed", answer=message.content,
                   response_json=response.model_dump_json(), sources_json=json.dumps([s.model_dump() for s in response.sources]), images_json=json.dumps([i.model_dump() for i in response.related_images]))
        refresh_memory_candidates(request.conversation_id)
    except asyncio.CancelledError:
        update_job(request_id, status="failed", stage="failed", answer=answer, error="服务已停止，生成中断；已保留部分答案。")
        raise
    except Exception as exc:
        logger.exception("Chat request failed id=%s", request_id)
        detail = getattr(exc, "detail", str(exc))
        message = detail.get("message", str(detail)) if isinstance(detail, dict) else str(detail)
        update_job(request_id, status="failed", stage="failed", answer=answer, error=message, error_status=getattr(exc, "status_code", 502))


def recover_interrupted_jobs() -> None:
    from backend.services import auth_service
    from backend.storage import sqlite

    if auth_service.AUTH_DB_PATH.exists():
        for user in auth_service.list_users():
            try:
                with use_user(user):
                    _recover_interrupted_jobs_current()
            except Exception:
                logger.exception("Failed to recover chat jobs for user_id=%s", user.id)
    if sqlite.METADATA_DB_PATH.exists():
        _recover_interrupted_jobs_current()


def _recover_interrupted_jobs_current() -> None:
    # Never rerun a possibly completed inference after a process restart.
    with metadata_connection() as db:
        # If the answer committed before a crash, recover that commit instead of failing it.
        rows = db.execute("SELECT r.*, m.content AS saved_answer, m.sources_json AS saved_sources, m.related_images_json AS saved_images, m.inline_image_refs_json AS saved_refs FROM chat_requests r LEFT JOIN conversation_messages m ON m.id = r.assistant_message_id WHERE r.status = 'running'").fetchall()
        for row in rows:
            if row["saved_answer"]:
                response = {"answer": row["saved_answer"], "sources": json.loads(row["saved_sources"]), "related_images": json.loads(row["saved_images"]), "inline_image_refs": json.loads(row["saved_refs"]), "conversation_id": row["conversation_id"], "user_message_id": row["user_message_id"], "assistant_message_id": row["assistant_message_id"]}
                db.execute("UPDATE chat_requests SET status='completed',stage='completed',answer=?,response_json=?,revision=revision+1,updated_at=? WHERE id=?", (row["saved_answer"], json.dumps(response), now(), row["id"]))
            else:
                db.execute("UPDATE chat_requests SET status='failed',stage='failed',error=?,revision=revision+1,updated_at=? WHERE id=?", ("服务重启，生成中断；已保留部分答案。", now(), row["id"]))


async def shutdown_jobs() -> None:
    tasks = list(_tasks.values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def cancel_conversation_jobs(conversation_id: str) -> None:
    user = get_current_user()
    tasks = []
    for job in list_jobs(conversation_id):
        task_key = chat_task_key(user.id if user else None, job["id"])
        if task_key in _tasks:
            tasks.append(_tasks[task_key])
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    with metadata_connection() as db:
        db.execute("DELETE FROM chat_requests WHERE conversation_id = ?", (conversation_id,))
