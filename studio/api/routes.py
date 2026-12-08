from __future__ import annotations

import logging
import re
from pathlib import Path

from fastapi import File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response

from studio.accounts import HistorySaveError
from studio.errors import StudioError
from studio.history_items import page_window, parse_import
from studio.identity import (
    AUTH_FAILED,
    COOKIE_NAME,
    assert_same_origin,
    attach_session,
    clean_display_name,
    clean_password,
    clean_username,
    clear_session,
    client_host,
    public_user,
    read_json_object,
    require_csrf,
    require_user,
)
from studio.validation import derived_duration, parse_image_request, parse_music_request, parse_video_request

_MUSIC_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$", re.IGNORECASE)

INDEX_PATH = Path(__file__).resolve().parents[2] / "index.html"
HISTORY_STORE_PATH = Path(__file__).resolve().parents[1] / "history_store.js"


def register_routes(app) -> None:
    @app.get("/", response_class=HTMLResponse)
    def index():
        return INDEX_PATH.read_text(encoding="utf-8")

    @app.get("/assets/history-store.js")
    def history_store_script():
        return Response(
            HISTORY_STORE_PATH.read_text(encoding="utf-8"),
            media_type="application/javascript",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/health")
    def health(request: Request):
        report = request.app.state.client.health()
        return {"web": "ok", **report}

    @app.post("/api/auth/register", status_code=201)
    async def register(request: Request):
        assert_same_origin(request)
        _consume_register_attempt(request)
        if not request.app.state.settings.registration_enabled:
            raise StudioError("REGISTRATION_DISABLED", "当前未开放注册。", 403)
        body = await read_json_object(request, {"username", "password", "display_name"})
        username = clean_username(body.get("username"))
        password = clean_password(body.get("password"))
        display_name = clean_display_name(body.get("display_name"), username) if "display_name" in body else username
        user, token, csrf = request.app.state.accounts.register(username, password, display_name)
        response = JSONResponse(status_code=201, content={"user": public_user(user), "csrf_token": csrf})
        attach_session(response, token, request.app.state.settings)
        return response

    @app.post("/api/auth/login")
    async def login(request: Request):
        assert_same_origin(request)
        body = await read_json_object(request, {"username", "password"})
        username = clean_username(body.get("username"))
        password = clean_password(body.get("password"))
        key = f"login:{client_host(request)}:{username.casefold()}"
        if request.app.state.limiter.too_many(key):
            raise StudioError("RATE_LIMITED", "尝试次数过多，请稍后再试。", 429)
        opened = request.app.state.accounts.login(username, password)
        if opened is None:
            request.app.state.limiter.record(key)
            raise StudioError("AUTH_FAILED", AUTH_FAILED, 401)
        request.app.state.limiter.clear(key)
        user, token, csrf = opened
        response = JSONResponse({"user": public_user(user), "csrf_token": csrf})
        attach_session(response, token, request.app.state.settings)
        return response

    @app.get("/api/auth/me")
    def me(request: Request):
        user = require_user(request)
        csrf = request.app.state.accounts.current_csrf(user.session_id)
        if not csrf:
            raise StudioError("AUTH_REQUIRED", "请先登录。", 401)
        return {"user": public_user(user), "csrf_token": csrf}

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request):
        user = require_user(request)
        require_csrf(request, user)
        request.app.state.accounts.revoke(request.cookies.get(COOKIE_NAME, ""))
        response = Response(status_code=204)
        clear_session(response, request.app.state.settings)
        return response

    @app.get("/api/history")
    def list_history(request: Request, media_type: str, limit: int = Query(30), offset: int = Query(0)):
        user = require_user(request)
        kind, bounded_limit, bounded_offset = page_window(media_type, limit, offset)
        return request.app.state.accounts.list_history(user.id, kind, bounded_limit, bounded_offset)

    @app.post("/api/history/import")
    async def import_history(request: Request):
        user = require_user(request)
        require_csrf(request, user)
        body = await read_json_object(request, {"browser_id", "items"})
        browser_id, items = parse_import(body)
        try:
            return request.app.state.accounts.import_items(user.id, browser_id, items)
        except HistorySaveError:
            _log_history_failure(user.id, "-")
            raise StudioError("HISTORY_SAVE_FAILED", "历史保存失败。", 500)

    @app.delete("/api/history/{media_type}/{task_id}", status_code=204)
    def delete_history_item(media_type: str, task_id: str, request: Request):
        user = require_user(request)
        require_csrf(request, user)
        _known_media(media_type)
        if not request.app.state.accounts.delete_one(user.id, media_type, task_id):
            raise StudioError("NOT_FOUND", "任务不存在。", 404)
        return Response(status_code=204)

    @app.delete("/api/history")
    def delete_history(request: Request, media_type: str | None = Query(None)):
        user = require_user(request)
        require_csrf(request, user)
        if media_type is None:
            deleted = request.app.state.accounts.delete_all(user.id)
        else:
            kind, _limit, _offset = page_window(media_type, 1, 0)
            deleted = request.app.state.accounts.delete_media(user.id, kind)
        return {"deleted": deleted}

    @app.post("/api/generate/image", status_code=202)
    async def generate_image(request: Request):
        user = require_user(request)
        require_csrf(request, user)
        if "application/json" not in request.headers.get("content-type", "").lower():
            raise StudioError("UNSUPPORTED_MEDIA", "图片请求必须是 JSON。", 415)
        try:
            body = await request.json()
        except Exception as exc:
            raise StudioError("BAD_JSON", "请求 JSON 无法解析。", 400) from exc
        prompt, size = parse_image_request(body)
        created = request.app.state.client.create_image(prompt, size)
        _save_history(
            request,
            user,
            created["task_id"],
            media_type="image",
            mode="t2i",
            prompt=prompt,
            params={"size": size},
        )
        return {
            "task_id": created["task_id"],
            "media_type": "image",
            "mode": "t2i",
            "status": created["status"],
            "size": size,
        }

    @app.post("/api/generate/video")
    async def generate_video(
        request: Request,
        prompt: str = Form(""),
        mode: str = Form(""),
        first_frame: UploadFile | None = File(None),
        last_frame: UploadFile | None = File(None),
    ):
        user = require_user(request)
        require_csrf(request, user)
        settings = request.app.state.settings
        parsed_mode, text, first, last = parse_video_request(
            mode,
            prompt,
            await _read_upload(first_frame, settings.max_upload_bytes),
            await _read_upload(last_frame, settings.max_upload_bytes),
            settings.max_upload_bytes,
        )
        created = request.app.state.client.create_video(parsed_mode, text, first, last)
        _save_history(
            request,
            user,
            created["task_id"],
            media_type="video",
            mode=parsed_mode,
            prompt=text,
            params={"duration": 5},
        )
        return {
            "task_id": created["task_id"],
            "media_type": "video",
            "mode": parsed_mode,
            "status": created["status"],
            "duration": 5,
        }

    @app.post("/api/generate/music", status_code=202)
    async def generate_music(request: Request):
        user = require_user(request)
        require_csrf(request, user)
        if "application/json" not in request.headers.get("content-type", "").lower():
            raise StudioError("UNSUPPORTED_MEDIA", "音乐请求必须是 JSON。", 415)
        try:
            body = await request.json()
        except Exception as exc:
            raise StudioError("BAD_JSON", "请求 JSON 无法解析。", 400) from exc
        parsed = parse_music_request(body)
        created = request.app.state.client.create_music(
            parsed["caption"],
            parsed["lyrics"],
            parsed["max_duration"],
            parsed.get("seed"),
            duration_mode=parsed.get("duration_mode"),
            target_duration_seconds=parsed.get("target_duration_seconds"),
        )
        mode = created.get("duration_mode")
        target = created.get("target_duration_seconds")
        if mode is None:
            mode, target = derived_duration(created["max_duration"])
        music_params = {"lyrics": parsed["lyrics"], "max_duration": created["max_duration"]}
        if mode is not None and target is not None:
            music_params["duration_mode"] = mode
            music_params["target_duration_seconds"] = target
        if created.get("seed") is not None:
            music_params["seed"] = created["seed"]
        _save_history(
            request,
            user,
            created["task_id"],
            media_type="music",
            mode="t2m",
            prompt=parsed["caption"],
            params=music_params,
        )
        return {
            "task_id": created["task_id"],
            "media_type": "music",
            "mode": "t2m",
            "status": created["status"],
            "max_duration": created["max_duration"],
            "duration_mode": mode,
            "target_duration_seconds": target,
            "seed": created["seed"],
        }

    @app.get("/api/tasks/{media_type}/{task_id}")
    def get_task(media_type: str, task_id: str, request: Request):
        user = require_user(request)
        _known_media(media_type)
        _require_owner(request, user.id, media_type, task_id)
        return JSONResponse(
            request.app.state.client.get_task(media_type, task_id).public(),
            headers={"Cache-Control": "private, no-store"},
        )

    @app.get("/api/tasks/{media_type}/{task_id}/file")
    def task_file(media_type: str, task_id: str, request: Request, download: str | None = Query(None)):
        user = require_user(request)
        _known_media(media_type)
        _require_owner(request, user.id, media_type, task_id)
        mime, content, filename = request.app.state.client.read_file(media_type, task_id)
        disposition = "attachment" if download == "1" else "inline"
        headers = {
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        }
        if media_type != "music":
            return Response(content=content, media_type=mime, headers=headers)
        headers["Accept-Ranges"] = "bytes"
        range_header = request.headers.get("range")
        if not range_header:
            return Response(content=content, media_type=mime, headers=headers)
        sliced = _music_byte_range(content, range_header)
        if sliced is None:
            headers["Content-Range"] = f"bytes */{len(content)}"
            return Response(content=b"", status_code=416, media_type=mime, headers=headers)
        start, end, chunk = sliced
        headers["Content-Range"] = f"bytes {start}-{end}/{len(content)}"
        return Response(content=chunk, status_code=206, media_type=mime, headers=headers)


def install_exception_handlers(app) -> None:
    from fastapi import HTTPException
    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(StudioError)
    async def studio_error(_request: Request, exc: StudioError):
        return JSONResponse(
            status_code=exc.http_status,
            content={"error": {"code": exc.code, "message": exc.message, "task_id": exc.task_id}},
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, _exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "INPUT_INVALID", "message": "请求参数无效", "task_id": None}},
        )

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else "请求无法处理。"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": "HTTP_ERROR", "message": detail, "task_id": None}},
        )

    @app.exception_handler(Exception)
    async def unhandled(_request: Request, exc: Exception):
        if isinstance(exc, (HTTPException, RequestValidationError, StudioError)):
            raise exc
        _log(exc)
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "INTERNAL_ERROR", "message": "服务内部错误。", "task_id": None}},
        )


async def _read_upload(upload: UploadFile | None, limit: int) -> tuple[str, bytes] | None:
    if upload is None:
        return None
    data = await upload.read(limit + 1)
    if not data and not (upload.filename or "").strip():
        return None
    return upload.content_type or "", data


def _known_media(media_type: str) -> None:
    if media_type not in {"image", "video", "music"}:
        raise StudioError("NOT_FOUND", "任务不存在。", 404)


def _require_owner(request: Request, user_id: str, media_type: str, task_id: str) -> None:
    if not request.app.state.accounts.owns(user_id, media_type, task_id):
        raise StudioError("NOT_FOUND", "任务不存在。", 404)


def _save_history(request: Request, user, task_id: str, **fields) -> None:
    try:
        request.app.state.accounts.record_generated(user.id, task_id=task_id, **fields)
    except HistorySaveError:
        _log_history_failure(user.id, task_id)
        raise StudioError("HISTORY_SAVE_FAILED", "任务可能已提交，但历史保存失败。请勿自动重试。", 500, task_id)


def _consume_register_attempt(request: Request) -> None:
    key = f"register:{client_host(request)}"
    if request.app.state.limiter.too_many(key):
        raise StudioError("RATE_LIMITED", "尝试次数过多，请稍后再试。", 429)
    request.app.state.limiter.record(key)


def _log_history_failure(user_id: str, task_id: str) -> None:
    logging.getLogger("studio").error("history save failed user_id=%s task_id=%s", user_id, task_id)


def _music_byte_range(content: bytes, header: str) -> tuple[int, int, bytes] | None:
    total = len(content)
    if "," in header or total <= 0:
        return None
    match = _MUSIC_RANGE.fullmatch(header.strip())
    if match is None:
        return None
    start_text, end_text = match.group(1), match.group(2)
    if start_text == "" and end_text == "":
        return None
    if start_text == "":
        suffix = int(end_text)
        if suffix <= 0:
            return None
        if suffix >= total:
            start, end = 0, total - 1
        else:
            start, end = total - suffix, total - 1
    else:
        start = int(start_text)
        end = total - 1 if end_text == "" else int(end_text)
        if start >= total:
            return None
        if end >= total:
            end = total - 1
        if start > end:
            return None
    return start, end, content[start : end + 1]


def _log(exc: Exception) -> None:
    import logging

    logging.getLogger("studio").exception("unhandled error: %s", exc.__class__.__name__)
