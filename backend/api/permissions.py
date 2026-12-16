from __future__ import annotations

from fastapi import HTTPException

from backend.core.user_context import UserIdentity, get_current_user


def require_admin(action: str = "执行此操作") -> UserIdentity:
    """Restrict an operation to administrator accounts.

    Course documents and caches are shared platform-wide, so only the
    administrator account may publish documents, trigger parsing, or wipe
    shared caches. Personal data (profiles, conversations, quizzes) remains
    available to every authenticated user.
    """
    user = get_current_user()
    if user is None or user.role != "admin":
        raise HTTPException(403, f"仅管理员可{action}。")
    return user
