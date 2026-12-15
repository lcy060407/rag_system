from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from backend.core.user_context import (
    ensure_user_directories,
    reset_current_user,
    set_current_user,
)
from backend.services.auth_service import authenticate_token

PUBLIC_PATHS = {
    "/api/health",
    "/api/ready",
    "/api/auth/login",
    "/api/auth/register",
}


def _unauthorized(message: str = "请先登录。") -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"detail": message},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def authenticate_request(request: Request, call_next):
    path = request.url.path.rstrip("/") or "/"
    if (
        request.method == "OPTIONS"
        or not path.startswith("/api/")
        or path in PUBLIC_PATHS
    ):
        return await call_next(request)

    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return _unauthorized()

    authenticated = authenticate_token(token.strip())
    if authenticated is None:
        return _unauthorized("登录已过期，请重新登录。")

    user, token_hash = authenticated
    ensure_user_directories(user.id)
    request.state.user = user
    request.state.auth_token_hash = token_hash
    context_token = set_current_user(user)
    try:
        return await call_next(request)
    finally:
        reset_current_user(context_token)
