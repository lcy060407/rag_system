from __future__ import annotations

from fastapi import APIRouter

from backend.api.permissions import require_admin
from backend.schemas import CacheResponse
from backend.services.cache_service import clear_runtime_cache as clear_runtime_cache_service

router = APIRouter()


@router.delete("/api/cache", response_model=CacheResponse)
async def clear_runtime_cache() -> CacheResponse:
    # Clearing the cache wipes the shared document indexes and parser output,
    # so it is restricted to administrators.
    require_admin("清空缓存")
    return await clear_runtime_cache_service()
