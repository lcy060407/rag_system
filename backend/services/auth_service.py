from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator
from uuid import uuid4

from fastapi import HTTPException

from backend.config import APP_DATA_DIR, as_int
from backend.core.user_context import UserIdentity, ensure_user_directories
from backend.schemas import AuthResponse, AuthUser

AUTH_DB_PATH = APP_DATA_DIR / "auth.sqlite3"
PASSWORD_ITERATIONS = 310_000
USERNAME_ALPHABET = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
)

AUTH_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    username_normalized TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',
    legacy_workspace INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at);
"""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_time(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat()


def normalize_username(username: str) -> str:
    return username.strip().casefold()


@contextmanager
def auth_connection() -> Iterator[sqlite3.Connection]:
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(AUTH_DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    try:
        connection.executescript(AUTH_SCHEMA_SQL)
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_auth_db() -> None:
    with auth_connection():
        pass


def _hash_password(password: str, *, salt: bytes | None = None) -> str:
    actual_salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), actual_salt, PASSWORD_ITERATIONS
    )
    return (
        f"pbkdf2_sha256${PASSWORD_ITERATIONS}$"
        f"{actual_salt.hex()}${digest.hex()}"
    )


def _verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_hex, expected_hex = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
        )
        return hmac.compare_digest(actual, bytes.fromhex(expected_hex))
    except (TypeError, ValueError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _identity_from_row(row: sqlite3.Row) -> UserIdentity:
    return UserIdentity(
        id=str(row["id"]),
        username=str(row["username"]),
        display_name=str(row["display_name"]),
        role=str(row["role"]),
        legacy_workspace=bool(row["legacy_workspace"]),
    )


def _public_user(user: UserIdentity) -> AuthUser:
    return AuthUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
    )


def get_user_by_id(user_id: str) -> UserIdentity | None:
    with auth_connection() as connection:
        row = connection.execute(
            "SELECT * FROM users WHERE id = ? AND is_active = 1", (user_id,)
        ).fetchone()
    return _identity_from_row(row) if row else None


def get_user_by_username(username: str) -> UserIdentity | None:
    with auth_connection() as connection:
        row = connection.execute(
            "SELECT * FROM users WHERE username_normalized = ? AND is_active = 1",
            (normalize_username(username),),
        ).fetchone()
    return _identity_from_row(row) if row else None


def list_users() -> list[UserIdentity]:
    with auth_connection() as connection:
        rows = connection.execute(
            "SELECT * FROM users WHERE is_active = 1 ORDER BY created_at"
        ).fetchall()
    return [_identity_from_row(row) for row in rows]


def create_user(
    *,
    username: str,
    password: str,
    display_name: str,
    role: str = "user",
    legacy_workspace: bool = False,
) -> UserIdentity:
    username = username.strip()
    display_name = display_name.strip()
    if not 3 <= len(username) <= 32 or any(
        character not in USERNAME_ALPHABET for character in username
    ):
        raise HTTPException(
            400, "用户名需为 3 至 32 位字母、数字、下划线或连字符。"
        )
    if not 8 <= len(password) <= 128:
        raise HTTPException(400, "密码长度需为 8 至 128 位。")
    if not 1 <= len(display_name) <= 50:
        raise HTTPException(400, "显示名称长度需为 1 至 50 个字符。")

    timestamp = iso_time()
    user_id = str(uuid4())
    try:
        with auth_connection() as connection:
            connection.execute(
                """
                INSERT INTO users (
                    id, username, username_normalized, display_name,
                    password_hash, role, legacy_workspace, is_active,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    user_id,
                    username,
                    normalize_username(username),
                    display_name,
                    _hash_password(password),
                    role,
                    int(legacy_workspace),
                    timestamp,
                    timestamp,
                ),
            )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "该用户名已被注册。") from exc
    ensure_user_directories(user_id)
    return UserIdentity(
        id=user_id,
        username=username,
        display_name=display_name,
        role=role,
        legacy_workspace=legacy_workspace,
    )


def create_initial_admin(
    *, username: str, password: str, display_name: str
) -> tuple[UserIdentity, bool]:
    existing = get_user_by_username(username)
    if existing:
        if existing.role != "admin":
            raise RuntimeError("The specified initial administrator is not an admin.")
        return existing, False
    if list_users():
        raise RuntimeError(
            "Users already exist; specify the existing initial administrator username."
        )
    return (
        create_user(
            username=username,
            password=password,
            display_name=display_name,
            role="admin",
            legacy_workspace=True,
        ),
        True,
    )


def _new_session(user_id: str) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    ttl_hours = min(max(as_int(os.getenv("AUTH_SESSION_TTL_HOURS"), 168), 1), 720)
    created_at = utc_now()
    expires_at = created_at + timedelta(hours=ttl_hours)
    with auth_connection() as connection:
        connection.execute(
            "DELETE FROM sessions WHERE expires_at <= ?", (iso_time(created_at),)
        )
        connection.execute(
            """
            INSERT INTO sessions (
                token_hash, user_id, created_at, expires_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                _token_hash(token),
                user_id,
                iso_time(created_at),
                iso_time(expires_at),
                iso_time(created_at),
            ),
        )
    return token, iso_time(expires_at)


def _auth_response(user: UserIdentity) -> AuthResponse:
    token, expires_at = _new_session(user.id)
    return AuthResponse(
        token=token,
        expires_at=expires_at,
        user=_public_user(user),
    )


def register(
    *, username: str, password: str, display_name: str, invite_code: str
) -> AuthResponse:
    configured_invite = os.getenv("AUTH_INVITE_CODE", "")
    if not configured_invite:
        raise HTTPException(503, "管理员尚未配置注册邀请码。")
    if not hmac.compare_digest(
        invite_code.encode("utf-8"), configured_invite.encode("utf-8")
    ):
        raise HTTPException(403, "邀请码无效。")
    user = create_user(
        username=username,
        password=password,
        display_name=display_name,
    )
    return _auth_response(user)


def login(*, username: str, password: str) -> AuthResponse:
    with auth_connection() as connection:
        row = connection.execute(
            "SELECT * FROM users WHERE username_normalized = ? AND is_active = 1",
            (normalize_username(username),),
        ).fetchone()
    if row is None or not _verify_password(password, str(row["password_hash"])):
        raise HTTPException(401, "用户名或密码错误。")
    return _auth_response(_identity_from_row(row))


def authenticate_token(token: str) -> tuple[UserIdentity, str] | None:
    if not token:
        return None
    token_hash = _token_hash(token)
    timestamp = iso_time()
    with auth_connection() as connection:
        row = connection.execute(
            """
            SELECT u.*, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ? AND u.is_active = 1
            """,
            (token_hash,),
        ).fetchone()
        if row is None:
            return None
        if str(row["expires_at"]) <= timestamp:
            connection.execute(
                "DELETE FROM sessions WHERE token_hash = ?", (token_hash,)
            )
            return None
        connection.execute(
            "UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?",
            (timestamp, token_hash),
        )
    return _identity_from_row(row), token_hash


def logout(token_hash: str) -> None:
    with auth_connection() as connection:
        connection.execute(
            "DELETE FROM sessions WHERE token_hash = ?", (token_hash,)
        )
