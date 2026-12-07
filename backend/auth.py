from __future__ import annotations

import secrets
from typing import Any

from fastapi import HTTPException, Request, Response

from backend.config import LOGIN_PASS, LOGIN_USER, READONLY_PASS, READONLY_USER, SESSION_COOKIE
from backend.db import row_to_dict, session

_sessions: dict[str, dict[str, Any]] = {}

ROLE_WRITER = "writer"
ROLE_READONLY = "readonly"


def ensure_seed_user() -> None:
    with session() as conn:
        row = conn.execute("SELECT id FROM users WHERE username=?", (LOGIN_USER,)).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO users(username,password,display_name,role) VALUES(?,?,?,?)",
                (LOGIN_USER, LOGIN_PASS, "络筒一线", ROLE_WRITER),
            )
        ro = conn.execute("SELECT id FROM users WHERE username=?", (READONLY_USER,)).fetchone()
        if not ro:
            conn.execute(
                "INSERT INTO users(username,password,display_name,role) VALUES(?,?,?,?)",
                (READONLY_USER, READONLY_PASS, "只读账台", ROLE_READONLY),
            )


def _verify(username: str, password: str) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute(
            "SELECT username, display_name, role FROM users "
            "WHERE username=? AND password=?",
            (username, password),
        ).fetchone()
    return row_to_dict(row)


def login(username: str, password: str, response: Response) -> dict[str, Any]:
    user = _verify(username, password)
    if not user:
        raise HTTPException(status_code=401, detail="账号或口令不符")
    token = secrets.token_urlsafe(24)
    _sessions[token] = {
        "username": user["username"],
        "display_name": user["display_name"],
        "role": user.get("role", ROLE_WRITER),
    }
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax")
    return {"ok": True, "display_name": user["display_name"], "role": user.get("role", ROLE_WRITER)}


def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


def current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or token not in _sessions:
        raise HTTPException(status_code=401, detail="请先登录")
    return _sessions[token]


def require_user(request: Request) -> dict[str, Any]:
    return current_user(request)


def require_writer(request: Request) -> dict[str, Any]:
    """写操作硬闸：只读账号不得补米数/改账/放行。"""
    user = current_user(request)
    if user.get("role") == ROLE_READONLY:
        raise HTTPException(status_code=403, detail="只读账号禁止写入操作")
    return user
