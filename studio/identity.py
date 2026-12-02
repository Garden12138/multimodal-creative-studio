from __future__ import annotations

import re

from fastapi import Request
from fastapi.responses import Response

from studio.errors import StudioError

COOKIE_NAME = "studio_session"
USERNAME = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
AUTH_FAILED = "用户名或密码不正确。"


def assert_same_origin(request: Request) -> None:
    expected = f"{request.url.scheme}://{request.url.netloc}"
    origin = request.headers.get("origin")
    if origin:
        if origin.rstrip("/") != expected:
            raise StudioError("ORIGIN_REJECTED", "请求来源不被接受。", 403)
        return
    referer = request.headers.get("referer")
    if referer and (referer.rstrip("/") == expected or referer.startswith(expected + "/")):
        return
    raise StudioError("ORIGIN_REJECTED", "请求来源不被接受。", 403)


def client_host(request: Request) -> str:
    if request.client is None or not request.client.host:
        return "unknown"
    return request.client.host


async def read_json_object(request: Request, allowed: set[str]) -> dict:
    if "application/json" not in request.headers.get("content-type", "").lower():
        raise StudioError("UNSUPPORTED_MEDIA", "请求必须是 JSON。", 415)
    try:
        body = await request.json()
    except Exception as exc:
        raise StudioError("BAD_JSON", "请求 JSON 无法解析。", 400) from exc
    if not isinstance(body, dict):
        raise StudioError("BAD_JSON", "请求 JSON 必须是对象。", 400)
    unknown = set(body) - allowed
    if unknown:
        raise StudioError("INPUT_INVALID", "请求包含不支持的字段。", 422)
    return body


def clean_username(value: object) -> str:
    if not isinstance(value, str) or USERNAME.fullmatch(value) is None:
        raise StudioError("INPUT_INVALID", "用户名需要 3 到 32 位字母、数字、点、下划线或连字符。", 422)
    return value


def clean_password(value: object) -> str:
    if not isinstance(value, str) or not 12 <= len(value) <= 128:
        raise StudioError("INPUT_INVALID", "密码长度需要在 12 到 128 个字符之间。", 422)
    return value


def clean_display_name(value: object, username: str) -> str:
    if value is None:
        return username
    if not isinstance(value, str):
        raise StudioError("INPUT_INVALID", "显示名称无效。", 422)
    text = value.strip()
    if not text:
        return username
    if len(text) > 64 or any(ord(char) < 32 for char in text):
        raise StudioError("INPUT_INVALID", "显示名称长度需要在 1 到 64 个字符之间。", 422)
    return text


def require_user(request: Request):
    token = request.cookies.get(COOKIE_NAME, "")
    user = request.app.state.accounts.authenticate(token) if token else None
    if user is None:
        raise StudioError("AUTH_REQUIRED", "请先登录。", 401)
    return user


def require_csrf(request: Request, user) -> None:
    supplied = request.headers.get("x-csrf-token", "")
    if not supplied or not request.app.state.accounts.csrf_matches(user.session_id, supplied):
        raise StudioError("CSRF_INVALID", "页面已过期，请刷新后重试。", 403)


def public_user(user) -> dict:
    return {"id": user.id, "username": user.username, "display_name": user.display_name}


def attach_session(response: Response, token: str, settings) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session(response: Response, settings) -> None:
    response.set_cookie(
        COOKIE_NAME,
        "",
        max_age=0,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
