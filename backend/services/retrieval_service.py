"""Shared retrieval limits and document readiness checks for the evidence pipeline."""
from __future__ import annotations

import logging
import os
from typing import Any

from fastapi.responses import JSONResponse

from backend.config import as_bool, as_int
from backend.core.ids import safe_document_id
from backend.core.models import DocumentChatContext
from backend.core.paths import document_path, document_storage_dir
from backend.core.runtime import is_document_processing
from backend.rag.readiness import document_storage_readiness
from backend.schemas import ChatRequest, MemoryExtractRequest
from backend.services.document_service import document_status
from backend.services.memory_service import extract_memories

logger = logging.getLogger("api_server")


def broad_query_kwargs(for_synthesis: bool) -> dict[str, int]:
    if for_synthesis:
        default_top_k = 80
        default_chunk_top_k = 28
        default_max_total_tokens = 32000
    else:
        default_top_k = 70
        default_chunk_top_k = 24
        default_max_total_tokens = 28000
    return {
        "top_k": as_int(os.getenv("CHAT_RETRIEVAL_TOP_K"), default_top_k),
        "chunk_top_k": as_int(
            os.getenv("CHAT_RETRIEVAL_CHUNK_TOP_K"),
            default_chunk_top_k,
        ),
        "max_entity_tokens": as_int(
            os.getenv("CHAT_RETRIEVAL_MAX_ENTITY_TOKENS"),
            9000,
        ),
        "max_relation_tokens": as_int(
            os.getenv("CHAT_RETRIEVAL_MAX_RELATION_TOKENS"),
            9000,
        ),
        "max_total_tokens": as_int(
            os.getenv("CHAT_RETRIEVAL_MAX_TOTAL_TOKENS"),
            default_max_total_tokens,
        ),
    }


def fast_text_query_kwargs(for_synthesis: bool) -> dict[str, int]:
    if for_synthesis:
        default_top_k = 36
        default_chunk_top_k = 12
        default_max_total_tokens = 16000
    else:
        default_top_k = 28
        default_chunk_top_k = 8
        default_max_total_tokens = 12000
    return {
        "top_k": as_int(os.getenv("CHAT_FAST_TEXT_RETRIEVAL_TOP_K"), default_top_k),
        "chunk_top_k": as_int(
            os.getenv("CHAT_FAST_TEXT_RETRIEVAL_CHUNK_TOP_K"),
            default_chunk_top_k,
        ),
        "max_entity_tokens": as_int(
            os.getenv("CHAT_FAST_TEXT_RETRIEVAL_MAX_ENTITY_TOKENS"),
            5000,
        ),
        "max_relation_tokens": as_int(
            os.getenv("CHAT_FAST_TEXT_RETRIEVAL_MAX_RELATION_TOKENS"),
            5000,
        ),
        "max_total_tokens": as_int(
            os.getenv("CHAT_FAST_TEXT_RETRIEVAL_MAX_TOTAL_TOKENS"),
            default_max_total_tokens,
        ),
    }


def query_kwargs_for_chat(request: ChatRequest, for_synthesis: bool) -> dict[str, int]:
    if request.vlm_enhanced is False:
        return fast_text_query_kwargs(for_synthesis)
    return broad_query_kwargs(for_synthesis)


def is_fast_text_request(request: ChatRequest) -> bool:
    return request.vlm_enhanced is False


def effective_query_mode_for_chat(request: ChatRequest) -> str:
    if is_fast_text_request(request):
        return (os.getenv("CHAT_FAST_TEXT_QUERY_MODE") or "naive").strip() or "naive"
    return request.mode


def fast_text_rerank_enabled() -> bool:
    return as_bool(os.getenv("CHAT_FAST_TEXT_ENABLE_RERANK"), False)


def effective_rerank_for_chat(request: ChatRequest, rerank_available: bool) -> bool:
    if is_fast_text_request(request):
        return rerank_available and fast_text_rerank_enabled()
    return rerank_available


def normalize_chat_document_ids(request: ChatRequest) -> list[str]:
    raw_document_ids = request.document_ids or []
    has_document_ids = any(str(document_id).strip() for document_id in raw_document_ids)
    if not has_document_ids:
        raw_document_ids = [request.document_id] if request.document_id else []

    document_ids: list[str] = []
    seen: set[str] = set()
    for raw_document_id in raw_document_ids:
        if not raw_document_id:
            continue
        document_id = safe_document_id(raw_document_id)
        if not document_id or document_id in seen:
            continue
        seen.add(document_id)
        document_ids.append(document_id)
    return document_ids


def refresh_memory_candidates(conversation_id: str | None) -> None:
    if not conversation_id:
        return
    try:
        extract_memories(MemoryExtractRequest(conversation_id=conversation_id, limit=5))
    except Exception as exc:
        logger.warning("Memory candidate extraction failed: %s", exc)


def validate_chat_document_contexts(
    document_ids: list[str],
) -> list[DocumentChatContext] | JSONResponse:
    not_ready_documents: list[dict[str, Any]] = []
    contexts: list[DocumentChatContext] = []

    for document_id in document_ids:
        pdf_path = document_path(document_id)
        status = document_status(pdf_path)
        storage_dir = document_storage_dir(document_id)
        readiness = document_storage_readiness(document_id)
        logger.info(
            "Chat document validation document_id=%s storage_dir=%s document_status=%s ready_for_chat=%s",
            document_id,
            storage_dir,
            status,
            readiness.ready,
        )
        context = DocumentChatContext(
            document_id=document_id,
            name=pdf_path.name,
            status=status,
            storage_dir=storage_dir,
            readiness=readiness,
        )
        contexts.append(context)
        if is_document_processing(document_id):
            not_ready_documents.append(
                {
                    "document_id": document_id,
                    "name": pdf_path.name,
                    "status": "indexing",
                    "readiness_warnings": ["document is processing"],
                    "storage_dir": str(storage_dir),
                }
            )
            continue
        if status != "ready_for_chat" or not readiness.ready:
            not_ready_documents.append(
                {
                    "document_id": document_id,
                    "name": pdf_path.name,
                    "status": status if status != "ready_for_chat" else readiness.status,
                    "readiness_warnings": readiness.warnings,
                    "storage_dir": str(storage_dir),
                }
            )

    if not_ready_documents:
        names = "、".join(str(item["name"]) for item in not_ready_documents)
        return JSONResponse(
            status_code=409,
            content={
                "error": "knowledge_base_not_ready",
                "message": f"以下文档未就绪：{names}",
                "not_ready_documents": not_ready_documents,
            },
        )

    return contexts
