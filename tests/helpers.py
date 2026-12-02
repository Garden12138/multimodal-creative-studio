from __future__ import annotations

import io
import json
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from PIL import Image

from studio.config import Settings
from studio.http_client import HttpResponse

STUDIO_PASSWORD = "correct-horse-1"

ROOT = Path(__file__).resolve().parents[1]
TASK_ID = "a" * 32
ASSET_ID = "b" * 32
SIGNATURE = "c" * 64
EXPIRES = "1893456000"


def png_bytes(width: int = 320, height: int = 320, color=(20, 40, 60)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def signed_image_path(asset_id: str = ASSET_ID, signature: str = SIGNATURE) -> str:
    return f"/v1/files/{asset_id}?expires={EXPIRES}&signature={signature}"


def signed_video_url(base_host: str, task_id: str = TASK_ID, signature: str = SIGNATURE) -> str:
    return f"http://{base_host}/v2/files/{task_id}?expires={EXPIRES}&signature={signature}"


def make_settings(tmp: Path, **overrides) -> Settings:
    values = dict(
        host="127.0.0.1",
        port=8088,
        base_dir=tmp,
        inference_base_url="http://127.0.0.1:8090",
        inference_api_key="test-key",
        inference_timeout=5.0,
        file_timeout=5.0,
        max_upload_bytes=12 * 1024 * 1024,
    )
    values.update(overrides)
    return Settings(**values)


class FakeTransport:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def request(
        self,
        method,
        url,
        *,
        headers=None,
        json_body=None,
        data=None,
        files=None,
        timeout=None,
        allow_redirects=True,
    ):
        call = {
            "method": method,
            "url": url,
            "headers": headers or {},
            "json": json_body,
            "data": data,
            "files": files,
            "timeout": timeout,
            "allow_redirects": allow_redirects,
        }
        self.calls.append(call)
        result = self.handler(call)
        if isinstance(result, HttpResponse):
            return result
        extra = {}
        if len(result) == 3:
            status, payload, extra = result
        else:
            status, payload = result
        if isinstance(payload, bytes):
            body = payload
            content_type = extra.get("content-type", "application/octet-stream")
        else:
            body = json.dumps(payload).encode()
            content_type = extra.get("content-type", "application/json")
        response_headers = {"content-type": content_type}
        response_headers.update({str(key).lower(): value for key, value in extra.items()})
        return HttpResponse(status, response_headers, body)


class StudioClient(TestClient):
    """Logs in as one Studio user and sends the CSRF header on later mutations."""

    def __init__(self, app, username="alice", password=STUDIO_PASSWORD, authenticate=True, seed_tasks=True):
        super().__init__(app)
        self.username = username
        self.password = password
        self.authenticate = authenticate
        self.seed_tasks = seed_tasks
        self.csrf_token = ""
        self._ready = not authenticate

    def request(self, method, url, **kwargs):
        if not self._ready:
            self._ready = True
            self._bootstrap()
        headers = dict(kwargs.pop("headers", None) or {})
        path = str(url)
        if self.authenticate and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            if "/api/auth/register" not in path and "/api/auth/login" not in path:
                headers.setdefault("X-CSRF-Token", self.csrf_token)
        kwargs["headers"] = headers
        response = super().request(method, url, **kwargs)
        if "/api/auth/" in path and response.status_code < 400:
            try:
                body = response.json()
            except (ValueError, UnicodeError):
                body = None
            if isinstance(body, dict) and isinstance(body.get("csrf_token"), str):
                self.csrf_token = body["csrf_token"]
        return response

    def _bootstrap(self):
        created = super().request(
            "POST",
            "/api/auth/register",
            json={"username": self.username, "password": self.password, "display_name": self.username},
            headers={"Origin": "http://testserver"},
        )
        if created.status_code == 409:
            created = super().request(
                "POST",
                "/api/auth/login",
                json={"username": self.username, "password": self.password},
                headers={"Origin": "http://testserver"},
            )
        if created.status_code not in {200, 201}:
            raise AssertionError(created.text)
        self.csrf_token = created.json()["csrf_token"]
        if not self.seed_tasks:
            return
        me = self.get("/api/auth/me")
        if me.status_code != 200:
            raise AssertionError(me.text)
        user_id = me.json()["user"]["id"]
        accounts = self.app.state.accounts
        accounts.record_generated(
            user_id,
            task_id=TASK_ID,
            media_type="image",
            mode="t2i",
            prompt="owned",
            params={"size": "1024x1024"},
        )
        accounts.record_generated(
            user_id,
            task_id=TASK_ID,
            media_type="video",
            mode="t2v",
            prompt="owned",
            params={"duration": 5},
        )
        accounts.record_generated(
            user_id,
            task_id=TASK_ID,
            media_type="music",
            mode="t2m",
            prompt="owned",
            params={"lyrics": "", "max_duration": 15},
        )


def route_transport(routes):
    def handler(call):
        path = urlsplit(call["url"]).path
        key = (call["method"], path)
        if key not in routes:
            raise AssertionError(f"unexpected upstream call {call['method']} {call['url']}")
        result = routes[key]
        if callable(result):
            return result(call)
        return result

    return FakeTransport(handler)
