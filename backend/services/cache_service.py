from __future__ import annotations

import logging
import shutil

from backend.core.paths import lightrag_workspace_from_storage_key
from backend.core.runtime import (
    clear_current_user_document_runtime,
    evict_current_user_rag_instances,
)
from backend.core.user_context import current_output_dir, current_rag_storage_dir
from backend.rag.storage import clear_lightrag_shared_workspace
from backend.schemas import CacheResponse

logger = logging.getLogger("api_server")


async def clear_runtime_cache() -> CacheResponse:
    # A user-scoped cache clear must never evict or delete another user's data.
    await evict_current_user_rag_instances()
    await clear_current_user_document_runtime()
    rag_storage_dir = current_rag_storage_dir()
    documents_root = rag_storage_dir / "documents"
    if documents_root.exists():
        for storage_dir in documents_root.iterdir():
            if storage_dir.is_dir():
                clear_lightrag_shared_workspace(
                    lightrag_workspace_from_storage_key(storage_dir.name)
                )
    for path in (rag_storage_dir, current_output_dir()):
        if path.exists():
            shutil.rmtree(path)
    return CacheResponse(ok=True)
