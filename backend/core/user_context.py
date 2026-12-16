from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator
from uuid import UUID

from backend.config import (
    APP_DATA_DIR,
    OUTPUT_DIR,
    RAG_STORAGE_DIR,
    UPLOAD_DIR,
)


@dataclass(frozen=True)
class UserIdentity:
    id: str
    username: str
    display_name: str
    role: str
    legacy_workspace: bool = False


_current_user: ContextVar[UserIdentity | None] = ContextVar(
    "current_user", default=None
)
_USERS_ROOT_NAME = "users"


def set_current_user(user: UserIdentity):
    return _current_user.set(user)


def reset_current_user(token) -> None:
    _current_user.reset(token)


def get_current_user() -> UserIdentity | None:
    return _current_user.get()


def require_current_user() -> UserIdentity:
    user = get_current_user()
    if user is None:
        raise RuntimeError("An authenticated user is required for this operation.")
    return user


def current_user_id() -> str | None:
    user = get_current_user()
    return user.id if user else None


@contextmanager
def use_user(user: UserIdentity | None) -> Iterator[None]:
    token = set_current_user(user)
    try:
        yield
    finally:
        reset_current_user(token)


def _validated_user_id(user_id: str) -> str:
    normalized = str(UUID(user_id))
    if normalized != user_id.lower():
        raise ValueError("Invalid user id.")
    return normalized


def users_root() -> Path:
    return APP_DATA_DIR.parent / _USERS_ROOT_NAME


def user_data_dir(user_id: str | None = None) -> Path:
    resolved_user_id = user_id or require_current_user().id
    return users_root() / _validated_user_id(resolved_user_id)


def ensure_user_directories(user_id: str | None = None) -> Path:
    root = user_data_dir(user_id)
    for name in ("uploads", "output", "rag_storage", "app_data"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def current_upload_dir() -> Path:
    user = get_current_user()
    return user_data_dir(user.id) / "uploads" if user else UPLOAD_DIR


def current_output_dir() -> Path:
    user = get_current_user()
    return user_data_dir(user.id) / "output" if user else OUTPUT_DIR


def current_rag_storage_dir() -> Path:
    user = get_current_user()
    return user_data_dir(user.id) / "rag_storage" if user else RAG_STORAGE_DIR


def current_app_data_dir() -> Path:
    user = get_current_user()
    return user_data_dir(user.id) / "app_data" if user else APP_DATA_DIR


def current_metadata_db_path() -> Path:
    return current_app_data_dir() / "metadata.sqlite3"


def current_workspace_key(base_workspace: str) -> str:
    user = get_current_user()
    if user is None or user.legacy_workspace:
        return base_workspace
    return f"u{user.id.replace('-', '')}__{base_workspace}"


# ---------------------------------------------------------------------------
# Shared course document library
#
# The physical document layer (uploads, parser output, LightRAG indexes) is
# shared by every account: one administrator uploads and parses the course
# PDFs once, and all users read/search the same library. Only personal data
# (profiles, conversations, memories, quizzes, managed library records) stays
# per-user inside each user's own metadata database and directories.
#
# The shared library physically lives in the data directory of the legacy
# administrator (the account created by the multi-user migration with
# legacy_workspace=True, which keeps the pre-migration indexes untouched).
# When no such account exists (fresh install or tests), the global BASE_DIR
# locations from backend.config are used as a fallback.
# ---------------------------------------------------------------------------

_shared_dirs_cache: tuple[Path, Path, Path] | None = None


def reset_shared_dirs_cache() -> None:
    global _shared_dirs_cache
    _shared_dirs_cache = None


def _load_legacy_owner_id() -> str | None:
    auth_db_path = APP_DATA_DIR / "auth.sqlite3"
    if not auth_db_path.exists():
        return None
    try:
        with sqlite3.connect(str(auth_db_path), timeout=5) as connection:
            row = connection.execute(
                "SELECT id FROM users WHERE legacy_workspace = 1 AND is_active = 1"
                " ORDER BY created_at LIMIT 1"
            ).fetchone()
    except sqlite3.Error:
        return None
    return str(row[0]) if row else None


def _resolve_shared_dirs() -> tuple[Path, Path, Path]:
    owner_id = _load_legacy_owner_id()
    if owner_id:
        try:
            owner_root = user_data_dir(owner_id)
        except ValueError:
            owner_root = None
        if owner_root is not None:
            for name in ("uploads", "output", "rag_storage"):
                (owner_root / name).mkdir(parents=True, exist_ok=True)
            return (
                owner_root / "uploads",
                owner_root / "output",
                owner_root / "rag_storage",
            )
    return UPLOAD_DIR, OUTPUT_DIR, RAG_STORAGE_DIR


def _shared_dirs() -> tuple[Path, Path, Path]:
    global _shared_dirs_cache
    if _shared_dirs_cache is None:
        _shared_dirs_cache = _resolve_shared_dirs()
    return _shared_dirs_cache


def shared_upload_dir() -> Path:
    return _shared_dirs()[0]


def shared_output_dir() -> Path:
    return _shared_dirs()[1]


def shared_rag_storage_dir() -> Path:
    return _shared_dirs()[2]
