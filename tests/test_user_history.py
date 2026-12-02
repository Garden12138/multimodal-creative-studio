from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from studio.app_factory import create_app
from tests.helpers import TASK_ID, make_settings, png_bytes, route_transport, signed_image_path


PASSWORD = "correct-horse-1"
ORIGIN = {"Origin": "http://testserver"}
OTHER_ID = "b" * 32
MUSIC_ID = "c" * 32
VIDEO_ID = "d" * 32


class UserHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.artifact = self.root / "inference-output.bin"
        self.artifact.write_bytes(b"inference-bytes-must-stay")
        self.digest = hashlib.sha256(self.artifact.read_bytes()).hexdigest()
        self.calls = []
        self.transport = route_transport(self._routes())
        self.settings = make_settings(
            self.root,
            registration_enabled=True,
            cookie_secure=False,
            session_ttl_seconds=604800,
            auth_rate_limit=30,
            auth_rate_window_seconds=600,
        )
        self.app = create_app(self.settings, self.transport)
        self.original_client = self.app.state.client
        self.app.state.client = _Spy(self.original_client, self.calls)

    def test_histories_are_isolated_and_new_tasks_belong_to_the_session_user(self):
        with TestClient(self.app) as alice, TestClient(self.app) as bob:
            alice_csrf = _register(alice, "alice")
            bob_csrf = _register(bob, "bob")
            image = _send(alice, alice_csrf, "POST", "/api/generate/image", json={"prompt": "lake sunrise", "size": "1024x1024"})
            video = _send(
                alice,
                alice_csrf,
                "POST",
                "/api/generate/video",
                data={"mode": "t2v", "prompt": "a cinematic cat walking"},
            )
            music = _send(
                alice,
                alice_csrf,
                "POST",
                "/api/generate/music",
                json={"caption": "city pop", "lyrics": "[Verse]\nNeon", "max_duration": 15, "seed": "7"},
            )
            bob_video = _send(bob, bob_csrf, "POST", "/api/generate/video", data={"mode": "t2v", "prompt": "bob clip"})
            self.assertEqual(image.status_code, 202, image.text)
            self.assertEqual(video.status_code, 200, video.text)
            self.assertEqual(music.status_code, 202, music.text)
            self.assertEqual(bob_video.status_code, 200, bob_video.text)

            alice_image = alice.get("/api/history?media_type=image")
            alice_video = alice.get("/api/history?media_type=video")
            alice_music = alice.get("/api/history?media_type=music")
            bob_image = bob.get("/api/history?media_type=image")
            bob_video = bob.get("/api/history?media_type=video")
            self.assertEqual([item["task_id"] for item in alice_image.json()["items"]], [TASK_ID])
            self.assertEqual([item["task_id"] for item in alice_video.json()["items"]], [VIDEO_ID])
            self.assertEqual(alice_music.json()["items"][0]["params"]["lyrics"], "[Verse]\nNeon")
            self.assertEqual(alice_music.json()["items"][0]["params"]["seed"], "7")
            self.assertEqual(bob_image.json()["items"], [])
            self.assertEqual([item["task_id"] for item in bob_video.json()["items"]], [OTHER_ID])

            hidden = alice.get(f"/api/tasks/video/{OTHER_ID}")
            hidden_file = alice.get(f"/api/tasks/video/{OTHER_ID}/file")
            self.assertEqual(hidden.status_code, 404)
            self.assertEqual(hidden_file.status_code, 404)
            self.assertNotIn("delete", hidden.json()["error"]["code"].lower())
            owned = alice.get(f"/api/tasks/image/{TASK_ID}")
            self.assertEqual(owned.status_code, 200, owned.text)
            self.assertEqual(owned.json()["task_id"], TASK_ID)

    def test_delete_removes_only_the_current_users_studio_rows(self):
        with TestClient(self.app) as alice, TestClient(self.app) as bob:
            alice_csrf = _register(alice, "alice")
            bob_csrf = _register(bob, "bob")
            _send(alice, alice_csrf, "POST", "/api/generate/image", json={"prompt": "lake", "size": "1024x1024"})
            _send(alice, alice_csrf, "POST", "/api/generate/video", data={"mode": "t2v", "prompt": "cat"})
            _send(alice, alice_csrf, "POST", "/api/generate/music", json={"caption": "pop", "lyrics": "", "max_duration": 15})
            _send(bob, bob_csrf, "POST", "/api/generate/video", data={"mode": "t2v", "prompt": "bob"})
            def assert_delete_stayed_local():
                self.assertEqual(self.calls, [])
                self.assertEqual(len(self.transport.calls), started)
                self.assertFalse(any(call["method"] == "DELETE" for call in self.transport.calls))
                self.assertEqual(hashlib.sha256(self.artifact.read_bytes()).hexdigest(), self.digest)
                self.assertTrue(self.artifact.is_file())

            self.calls.clear()
            started = len(self.transport.calls)
            missing = _send(alice, alice_csrf, "DELETE", f"/api/history/video/{OTHER_ID}")
            removed = _send(alice, alice_csrf, "DELETE", f"/api/history/video/{VIDEO_ID}")
            self.assertEqual(missing.status_code, 404, missing.text)
            self.assertEqual(removed.status_code, 204, removed.text)
            assert_delete_stayed_local()
            self.assertEqual(alice.get(f"/api/tasks/video/{VIDEO_ID}").status_code, 404)
            self.assertEqual(alice.get("/api/history?media_type=image").json()["items"][0]["task_id"], TASK_ID)
            self.assertEqual(bob.get(f"/api/tasks/video/{OTHER_ID}").status_code, 200)

            self.calls.clear()
            started = len(self.transport.calls)
            cleared = _send(alice, alice_csrf, "DELETE", "/api/history?media_type=music")
            self.assertEqual(cleared.status_code, 200, cleared.text)
            self.assertGreaterEqual(cleared.json()["deleted"], 1)
            assert_delete_stayed_local()
            self.assertEqual(alice.get("/api/history?media_type=music").json()["items"], [])
            self.assertEqual(alice.get("/api/history?media_type=image").json()["items"][0]["task_id"], TASK_ID)

            self.calls.clear()
            started = len(self.transport.calls)
            wiped = _send(alice, alice_csrf, "DELETE", "/api/history")
            self.assertEqual(wiped.status_code, 200, wiped.text)
            assert_delete_stayed_local()
            self.assertEqual(alice.get("/api/history?media_type=image").json()["items"], [])
            self.assertEqual(bob.get("/api/history?media_type=video").json()["items"][0]["task_id"], OTHER_ID)

    def test_history_save_failure_does_not_delete_the_upstream_task(self):
        with TestClient(self.app) as alice:
            csrf = _register(alice, "alice")

            def fail(*_args, **_kwargs):
                raise self.app.state.accounts.HistorySaveError("disk")

            self.app.state.accounts.record_generated = fail
            response = _send(alice, csrf, "POST", "/api/generate/image", json={"prompt": "lake", "size": "1024x1024"})
            self.assertEqual(response.status_code, 500, response.text)
            self.assertEqual(response.json()["error"]["code"], "HISTORY_SAVE_FAILED")
            self.assertEqual(response.json()["error"]["task_id"], TASK_ID)
            self.assertIn("历史保存失败", response.json()["error"]["message"])
            self.assertEqual([call["method"] for call in self.transport.calls], ["POST"])
            self.assertNotIn(PASSWORD, response.text)

    def test_pagination_stays_inside_one_user_and_import_is_explicit(self):
        with TestClient(self.app) as alice, TestClient(self.app) as bob:
            _register(alice, "alice")
            _register(bob, "bob")
            alice_state = alice.get("/api/auth/me").json()
            bob_state = bob.get("/api/auth/me").json()
            alice_csrf = alice_state["csrf_token"]
            bob_csrf = bob_state["csrf_token"]
            for index in range(3):
                self.app.state.accounts.record_generated(
                    alice_state["user"]["id"],
                    task_id=f"{index}" + "a" * 31,
                    media_type="image",
                    mode="t2i",
                    prompt=f"prompt {index}",
                    params={"size": "1024x1024"},
                    created_at=f"2026-12-02T00:00:0{index}Z",
                )
            self.app.state.accounts.record_generated(
                bob_state["user"]["id"],
                task_id=OTHER_ID,
                media_type="image",
                mode="t2i",
                prompt="bob only",
                params={"size": "1024x1024"},
                created_at="2026-12-02T00:00:09Z",
            )
            page = alice.get("/api/history?media_type=image&limit=2&offset=0")
            self.assertEqual(page.status_code, 200, page.text)
            self.assertEqual(page.json()["limit"], 2)
            self.assertTrue(page.json()["has_more"])
            self.assertEqual(len(page.json()["items"]), 2)
            rest = alice.get("/api/history?media_type=image&limit=2&offset=2")
            self.assertEqual(len(rest.json()["items"]), 1)
            self.assertFalse(rest.json()["has_more"])
            combined = [item["prompt"] for item in page.json()["items"] + rest.json()["items"]]
            self.assertNotIn("bob only", combined)

            browser = "11111111-1111-4111-8111-111111111111"
            payload = {
                "browser_id": browser,
                "items": [
                    {
                        "task_id": "e" * 32,
                        "media_type": "image",
                        "mode": "t2i",
                        "prompt": "old lake",
                        "size": "1024x1024",
                        "created_at": "2026-11-16T10:00:00Z",
                    }
                ],
            }
            stranger = TestClient(self.app)
            self.assertEqual(stranger.post("/api/history/import", json=payload, headers=ORIGIN).status_code, 401)
            bad = _send(alice, alice_csrf, "POST", "/api/history/import", json={"browser_id": browser, "items": [{"task_id": "nope"}]})
            self.assertEqual(bad.status_code, 422, bad.text)
            imported = _send(alice, alice_csrf, "POST", "/api/history/import", json=payload)
            self.assertEqual(imported.status_code, 200, imported.text)
            self.assertEqual(imported.json()["imported"], 1)
            again = _send(alice, alice_csrf, "POST", "/api/history/import", json=payload)
            self.assertEqual(again.status_code, 200, again.text)
            self.assertEqual(again.json()["imported"], 0)
            self.assertEqual(again.json()["skipped"], 1)
            conflict = _send(bob, bob_csrf, "POST", "/api/history/import", json=payload)
            self.assertEqual(conflict.status_code, 409, conflict.text)
            self.assertEqual(conflict.json()["error"]["code"], "BROWSER_CLAIMED")

    def test_delete_source_does_not_touch_inference_or_files(self):
        source = Path(__file__).resolve().parents[1].joinpath("studio", "accounts.py").read_text(encoding="utf-8")
        self.assertIn("DELETE FROM studio_task_history", source)
        self.assertIn("user_id = ?", source)
        for banned in ("InferenceClient", "unlink", "rmtree", "remove(", "8189", "8190", "comfyui"):
            self.assertNotIn(banned, source.lower() if banned == "comfyui" else source)

    def _routes(self):
        png = png_bytes()

        def image_create(_call):
            return (202, {"task_id": TASK_ID, "status": "queued", "size": "1024x1024"})

        def video_create(call):
            prompt = call["json"]["content"][0]["text"]
            task_id = OTHER_ID if prompt == "bob clip" or prompt == "bob" else VIDEO_ID
            return (200, {"task_id": task_id})

        def music_create(_call):
            return (
                202,
                {
                    "task_id": MUSIC_ID,
                    "model": "MiniMax-Music3",
                    "status": "queued",
                    "max_duration": 15,
                    "seed": 7,
                },
            )

        def image_query(_call):
            return (
                200,
                {
                    "task_id": TASK_ID,
                    "model": "MiniMax-H3-Image",
                    "status": "succeeded",
                    "size": "1024x1024",
                    "assets": [
                        {
                            "asset_id": "f" * 32,
                            "mime_type": "image/png",
                            "url": signed_image_path("f" * 32),
                            "sha256": "d" * 64,
                            "size_bytes": len(png),
                        }
                    ],
                },
            )

        def video_query(call):
            task_id = call["url"].rstrip("/").split("/")[-1]
            return (
                200,
                {
                    "task": {
                        "id": task_id,
                        "model": "MiniMax-H3",
                        "status": "queued",
                        "content": {},
                        "resolution": "768P",
                        "duration": 5,
                        "ratio": "16:9",
                    }
                },
            )

        return {
            ("POST", "/v1/images/generations"): image_create,
            ("GET", f"/v1/images/generations/{TASK_ID}"): image_query,
            ("GET", f"/v1/files/{'f' * 32}"): (200, png, {"content-type": "image/png"}),
            ("POST", "/v2/video_generation"): video_create,
            ("GET", f"/v2/query/video_generation/{VIDEO_ID}"): video_query,
            ("GET", f"/v2/query/video_generation/{OTHER_ID}"): video_query,
            ("POST", "/v1/music/generations"): music_create,
        }


class _Spy:
    def __init__(self, inner, calls):
        self._inner = inner
        self._calls = calls

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr

        def wrapped(*args, **kwargs):
            self._calls.append(name)
            return attr(*args, **kwargs)

        return wrapped


def _register(client, username):
    response = client.post(
        "/api/auth/register",
        json={"username": username, "password": PASSWORD, "display_name": username},
        headers=ORIGIN,
    )
    if response.status_code != 201:
        raise AssertionError(response.text)
    me = client.get("/api/auth/me")
    if me.status_code != 200:
        raise AssertionError(me.text)
    return me.json()["csrf_token"]


def _send(client, csrf, method, url, **kwargs):
    headers = dict(kwargs.pop("headers", {}) or {})
    headers["X-CSRF-Token"] = csrf
    kwargs["headers"] = headers
    return client.request(method, url, **kwargs)


def _user_id(client) -> str:
    return client.get("/api/auth/me").json()["user"]["id"]


if __name__ == "__main__":
    unittest.main()
