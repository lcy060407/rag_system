from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from backend.core.user_context import get_current_user
from backend.schemas import AuthResponse, AuthUser, LoginRequest, RegisterRequest
from backend.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(payload: RegisterRequest) -> AuthResponse:
    return auth_service.register(
        username=payload.username,
        password=payload.password,
        display_name=payload.display_name.strip(),
        invite_code=payload.invite_code,
    )


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest) -> AuthResponse:
    return auth_service.login(username=payload.username, password=payload.password)


@router.get("/me", response_model=AuthUser)
async def me() -> AuthUser:
    user = get_current_user()
    if user is None:
        raise HTTPException(401, "请先登录。")
    return AuthUser(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
    )


@router.post("/logout")
async def logout(request: Request) -> dict[str, bool]:
    token_hash = getattr(request.state, "auth_token_hash", "")
    if token_hash:
        auth_service.logout(token_hash)
    return {"ok": True}
