from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from raganything import RAGAnything

from backend.core.ids import document_cache_key, safe_document_id
from backend.core.user_context import current_user_id

logger = logging.getLogger("api_server")

_rag_instances: dict[str, Any] = {}


_rag_lock: asyncio.Lock = asyncio.Lock()


_global_process_lock: asyncio.Lock = asyncio.Lock()


_document_locks: dict[str, asyncio.Lock] = {}


_document_locks_guard: asyncio.Lock = asyncio.Lock()


_documents_processing: set[str] = set()


def runtime_cache_key(document_id: str) -> str:
    user_id = current_user_id()
    document_key = document_cache_key(document_id)
    return f"{user_id}:{document_key}" if user_id else document_key


def _current_runtime_prefix() -> str:
    user_id = current_user_id()
    return f"{user_id}:" if user_id else ""


def is_document_processing(document_id: str) -> bool:
    return runtime_cache_key(document_id) in _documents_processing


async def document_lock(document_id: str) -> asyncio.Lock:
    cache_key = runtime_cache_key(document_id)
    async with _document_locks_guard:
        lock = _document_locks.get(cache_key)
        if lock is None:
            lock = asyncio.Lock()
            _document_locks[cache_key] = lock
        return lock


async def mark_document_processing(document_id: str) -> bool:
    cache_key = runtime_cache_key(document_id)
    async with _document_locks_guard:
        if cache_key in _documents_processing:
            return False
        _documents_processing.add(cache_key)
        if cache_key not in _document_locks:
            _document_locks[cache_key] = asyncio.Lock()
        return True


async def unmark_document_processing(document_id: str) -> None:
    cache_key = runtime_cache_key(document_id)
    async with _document_locks_guard:
        _documents_processing.discard(cache_key)


async def evict_rag_instance(document_id: str) -> None:
    cache_key = runtime_cache_key(document_id)
    async with _rag_lock:
        evicted = _rag_instances.pop(cache_key, None)
    if evicted is not None:
        try:
            await evicted.finalize_storages()
        except Exception as exc:
            logger.warning(
                "Failed to finalize evicted RAG instance document_id=%s safe_document_key=%s error=%s",
                safe_document_id(document_id),
                cache_key,
                exc,
            )
        logger.info(
            "Evicted document RAG instance document_id=%s safe_document_key=%s",
            safe_document_id(document_id),
            cache_key,
        )


async def evict_current_user_rag_instances() -> None:
    prefix = _current_runtime_prefix()
    async with _rag_lock:
        keys = [
            key
            for key in _rag_instances
            if (key.startswith(prefix) if prefix else ":" not in key)
        ]
        evicted_instances = [_rag_instances.pop(key) for key in keys]
    for evicted in evicted_instances:
        try:
            await evicted.finalize_storages()
        except Exception as exc:
            logger.warning("Failed to finalize user RAG instance: %s", exc)


async def clear_current_user_document_runtime() -> None:
    prefix = _current_runtime_prefix()
    async with _document_locks_guard:
        if prefix:
            _documents_processing.difference_update(
                [key for key in _documents_processing if key.startswith(prefix)]
            )
            for key in list(_document_locks):
                if key.startswith(prefix):
                    _document_locks.pop(key, None)
        else:
            _documents_processing.clear()
            _document_locks.clear()
