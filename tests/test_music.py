from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from studio.app_factory import create_app
from studio.errors import StudioError
from studio.http_client import HttpResponse
from studio.inference_client import InferenceClient, resolve_signed_url
from studio.validation import parse_music_request
from tests.helpers import (
    ASSET_ID,
    EXPIRES,
    SIGNATURE,
    TASK_ID,
    FakeTransport,
    make_settings,
    png_bytes,
    route_transport,
    signed_image_path,
    signed_video_url,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "music_contract.json").read_text(encoding="utf-8"))
AUDIO = bytes.fromhex(FIXTURE["synthetic_audio_bytes_hex"])
AUDIO_SHA = hashlib.sha256(AUDIO).hexdigest()
UINT64_MAX = "18446744073709551615"
JS_UNSAFE = "9007199254740993"
MUSIC_LIMIT = 100 * 1024 * 1024


def music_asset(asset_id=ASSET_ID, url=None, mime="audio/mpeg", sha=None, size=None):
    return {
        "asset_id": asset_id,
        "filename": "synthetic.mp3",
        "mime_type": mime,
        "url": url if url is not None else FIXTURE["upstream_query_succeeded"]["assets"][0]["url"],
        "sha256": AUDIO_SHA if sha is None else sha,
        "size_bytes": len(AUDIO) if size is None else size,
    }


def music_body(status="succeeded", assets=None, seed=int(UINT64_MAX), task_id=TASK_ID, **extra):
    body = {
        "task_id": task_id,
        "model": "MiniMax-Music3",
        "status": status,
        "max_duration": 15.0,
        "seed": seed,
        "assets": [] if assets is None else assets,
    }
    if status == "failed":
        body["error"] = {"code": "PROVIDER_TIMEOUT", "message": "Synthetic failure"}
    if status == "needs_review":
        body["attention_required"] = True
        body["error"] = {"code": "SUBMISSION_UNCERTAIN", "message": "Synthetic uncertain outcome"}
    body.update(extra)
    return body


class MusicValidationTests(unittest.TestCase):
    def test_accepts_bounds_and_preserves_lyrics(self):
        for duration in (0.04, 15, 15.04, 60, 360):
            parsed = parse_music_request(
                {
                    "caption": "  city pop  ",
                    "lyrics": "[Verse]\nNeon lights",
                    "max_duration": duration,
                    "seed": "00015",
                }
            )
            self.assertEqual(parsed["caption"], "city pop")
            self.assertEqual(parsed["lyrics"], "[Verse]\nNeon lights")
            self.assertEqual(parsed["max_duration"], float(duration))
            self.assertEqual(parsed["seed"], "15")

    def test_rejects_duration_seed_and_shape_without_coercing_numbers(self):
        rejected = [
            {"caption": "   ", "lyrics": "", "max_duration": 15},
            {"caption": "pop", "lyrics": 12, "max_duration": 15},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "style": "city"},
            {"caption": "x" * 4001, "lyrics": "", "max_duration": 15},
            {"caption": "pop", "lyrics": "y" * 20001, "max_duration": 15},
            {"caption": "pop", "lyrics": "", "max_duration": 0},
            {"caption": "pop", "lyrics": "", "max_duration": 0.039},
            {"caption": "pop", "lyrics": "", "max_duration": 360.04},
            {"caption": "pop", "lyrics": "", "max_duration": -1},
            {"caption": "pop", "lyrics": "", "max_duration": True},
            {"caption": "pop", "lyrics": "", "max_duration": "15"},
            {"caption": "pop", "lyrics": "", "max_duration": float("nan")},
            {"caption": "pop", "lyrics": "", "max_duration": float("inf")},
            {"caption": "pop", "lyrics": "", "max_duration": float("-inf")},
            {"caption": "pop", "lyrics": "", "max_duration": 10**10000},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": "-1"},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": str(int(UINT64_MAX) + 1)},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": "1.5"},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": "1e2"},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": ""},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": "１２"},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": 15},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": True},
        ]
        for body in rejected:
            with self.subTest(body=body):
                with self.assertRaises(StudioError) as caught:
                    parse_music_request(body)
                self.assertEqual(caught.exception.http_status, 422)
                self.assertEqual(caught.exception.code, "INPUT_INVALID")
        with self.assertRaises(StudioError) as caught:
            parse_music_request(["pop"])
        self.assertEqual(caught.exception.http_status, 400)

    def test_overflow_while_converting_duration_is_rejected(self):
        class OverflowInt(int):
            def __float__(self):
                raise OverflowError("too big")

        with self.assertRaises(StudioError) as caught:
            parse_music_request({"caption": "pop", "lyrics": "", "max_duration": OverflowInt(15)})
        self.assertEqual(caught.exception.http_status, 422)


class MusicApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.transport = None
        self.settings = make_settings(Path(self.tmp.name))

    def client_for(self, routes):
        self.transport = route_transport(routes)
        return TestClient(create_app(self.settings, self.transport))

    def test_create_forwards_exact_contract_once_and_returns_seed_as_string(self):
        routes = {
            ("POST", "/v1/music/generations"): (202, dict(FIXTURE["upstream_create_202"])),
        }
        payload = {
            "caption": "  Japanese city pop, warm analog synths  ",
            "lyrics": "[Verse]\nNeon lights across the sky",
            "max_duration": 15,
            "seed": UINT64_MAX,
        }
        with self.client_for(routes) as client:
            created = client.post("/api/generate/music", json=payload)
        self.assertEqual(created.status_code, 202)
        body = created.json()
        self.assertEqual(
            body,
            {
                "task_id": "a" * 32,
                "media_type": "music",
                "mode": "t2m",
                "status": "queued",
                "max_duration": 15.0,
                "seed": UINT64_MAX,
            },
        )
        self.assertIsInstance(body["seed"], str)
        self.assertNotRegex(created.text, r'"seed"\s*:\s*-?\d')
        self.assertEqual(len(self.transport.calls), 1)
        call = self.transport.calls[0]
        self.assertEqual(call["json"]["model"], "MiniMax-Music3")
        self.assertEqual(call["json"]["caption"], "Japanese city pop, warm analog synths")
        self.assertEqual(call["json"]["lyrics"], "[Verse]\nNeon lights across the sky")
        self.assertEqual(call["json"]["max_duration"], 15.0)
        self.assertIsInstance(call["json"]["seed"], int)
        self.assertNotIsInstance(call["json"]["seed"], bool)
        self.assertEqual(call["json"]["seed"], int(UINT64_MAX))
        encoded = json.dumps(call["json"])
        self.assertIn(UINT64_MAX, encoded)
        self.assertNotIn(f'"{UINT64_MAX}"', encoded)
        self.assertEqual(call["headers"]["Authorization"], "Bearer test-key")
        self.assertFalse(call["allow_redirects"])

    def test_empty_lyrics_and_omitted_seed_keep_upstream_seed_exact(self):
        def create(call):
            self.assertNotIn("seed", call["json"])
            self.assertEqual(call["json"]["lyrics"], "")
            body = dict(FIXTURE["upstream_create_202"])
            body["seed"] = int(JS_UNSAFE)
            return (202, body)

        with self.client_for({("POST", "/v1/music/generations"): create}) as client:
            created = client.post(
                "/api/generate/music",
                json={"caption": "instrumental", "max_duration": 15.0},
            )
        self.assertEqual(created.status_code, 202)
        self.assertEqual(created.json()["seed"], JS_UNSAFE)
        self.assertIsInstance(created.json()["seed"], str)
        self.assertNotIn("9007199254740992", created.text)

    def test_invalid_music_requests_do_not_call_upstream(self):
        raw_cases = [
            (b"\xff", "application/json", 400),
            (b"[]", "application/json", 400),
            (b'{"caption":"pop","max_duration":NaN}', "application/json", 422),
            (b'{"caption":"pop","max_duration":Infinity}', "application/json", 422),
            (b'{"caption":"pop","max_duration":-Infinity}', "application/json", 422),
            (b'{"caption":"pop","max_duration":15}', "text/plain", 415),
        ]
        json_cases = [
            {"caption": "pop", "lyrics": "", "max_duration": 0.039},
            {"caption": "pop", "lyrics": "", "max_duration": True},
            {"caption": "pop", "lyrics": "", "max_duration": 15, "seed": UINT64_MAX + "0"},
            {"caption": "pop", "max_duration": 15, "seed": 20261201},
        ]
        with self.client_for({}) as client:
            for content, content_type, status in raw_cases:
                response = client.post("/api/generate/music", content=content, headers={"Content-Type": content_type})
                self.assertEqual(response.status_code, status, response.text)
                if status == 422:
                    self.assertEqual(response.json()["error"]["code"], "INPUT_INVALID")
            for body in json_cases:
                response = client.post("/api/generate/music", json=body)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["error"]["code"], "INPUT_INVALID")
        self.assertEqual(self.transport.calls, [])

    def test_status_mapping_and_asset_selection(self):
        cases = {
            "queued": (music_body("queued"), "queued", False, False),
            "submitting": (music_body("submitting"), "running", False, False),
            "running": (music_body("running"), "running", False, False),
            "succeeded": (music_body("succeeded", [music_asset()]), "succeeded", False, True),
            "failed": (music_body("failed"), "failed", False, False),
            "needs_review": (music_body("needs_review"), "needs_review", True, False),
            "mystery": (music_body("mystery"), "needs_review", True, False),
        }
        for name, (payload, status, attention, ready) in cases.items():
            routes = {("GET", f"/v1/music/generations/{TASK_ID}"): (200, payload)}
            with self.subTest(name=name):
                with self.client_for(routes) as client:
                    response = client.get(f"/api/tasks/music/{TASK_ID}")
                self.assertEqual(response.status_code, 200)
                body = response.json()
                self.assertEqual(body["status"], status)
                self.assertEqual(body["attention_required"], attention)
                self.assertEqual(body["file_ready"], ready)
                self.assertNotEqual(body["status"], "succeeded") if name == "mystery" else None
                self.assertIsInstance(body["seed"], str)
                self.assertEqual(body["seed"], UINT64_MAX)
                self.assertNotIn("signature", response.text)
                self.assertNotIn("assets", response.text)
                self.assertEqual([call["method"] for call in self.transport.calls], ["GET"])

    def test_first_legal_music_asset_is_used_and_bad_assets_are_not_ready(self):
        legal = music_asset()
        later = music_asset(asset_id="d" * 32, url=f"/v1/files/{'d' * 32}?expires={EXPIRES}&signature={SIGNATURE}")
        image = music_asset(mime="image/png", asset_id="e" * 32, url=signed_image_path("e" * 32))
        mismatched = music_asset(asset_id="f" * 32, url=f"/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}")
        task_as_asset = music_asset(asset_id=TASK_ID, url=f"/v1/files/{TASK_ID}?expires={EXPIRES}&signature={SIGNATURE}")
        bad_hash = music_asset(sha="zz" + "a" * 62)
        bad_size = music_asset(size=0)
        huge = music_asset(size=MUSIC_LIMIT + 1)
        samples = [
            ("first-legal", [image, mismatched, legal, later], True),
            ("none", [], False),
            ("wrong-mime", [image], False),
            ("mismatch", [mismatched], False),
            ("task-id", [task_as_asset], False),
            ("hash", [bad_hash], False),
            ("size", [bad_size, huge], False),
        ]
        for name, assets, ready in samples:
            with self.subTest(name=name):
                routes = {("GET", f"/v1/music/generations/{TASK_ID}"): (200, music_body("succeeded", assets))}
                with self.client_for(routes) as client:
                    response = client.get(f"/api/tasks/music/{TASK_ID}")
                self.assertEqual(response.json()["file_ready"], ready)
                self.assertNotIn("8189", response.text)
                self.assertNotIn("signature", response.text)

    def test_query_errors_do_not_leak_or_retry(self):
        signed = FIXTURE["upstream_query_succeeded"]["assets"][0]["url"]
        mismatch = music_body("running", task_id="d" * 32)
        cases = {
            "bad-id": ("/api/tasks/music/not-an-id", None, 404),
            "mismatch": (f"/api/tasks/music/{TASK_ID}", (200, mismatch), 502),
            "missing": (f"/api/tasks/music/{TASK_ID}", (404, {"error": {"message": f"missing {signed} test-key"}}), 404),
            "unauthorized": (
                f"/api/tasks/music/{TASK_ID}",
                (401, {"error": {"message": f"bad test-key {signed}"}}),
                502,
            ),
            "forbidden": (f"/api/tasks/music/{TASK_ID}", (403, {"error": {"message": "nope test-key"}}), 502),
            "broken": (f"/api/tasks/music/{TASK_ID}", (200, b"not-json", {"content-type": "text/html"}), 502),
        }
        for name, (path, upstream, status) in cases.items():
            routes = {}
            if upstream is not None:
                routes[("GET", f"/v1/music/generations/{TASK_ID}")] = upstream
            with self.subTest(name=name):
                with self.client_for(routes) as client:
                    response = client.get(path)
                self.assertEqual(response.status_code, status, response.text)
                self.assertNotIn("test-key", response.text)
                self.assertNotIn("signature=", response.text)
                self.assertNotIn(signed, response.text)
                self.assertFalse(any(call["method"] == "POST" for call in self.transport.calls))
                self.assertLessEqual(len(self.transport.calls), 1)

        def explode(_call):
            raise TimeoutError("inference timeout")

        with self.client_for({("GET", f"/v1/music/generations/{TASK_ID}"): explode}) as client:
            timed = client.get(f"/api/tasks/music/{TASK_ID}")
        self.assertEqual(timed.status_code, 504)
        self.assertEqual(len(self.transport.calls), 1)
        self.assertNotIn("test-key", timed.text)

    def test_music_file_is_checked_and_range_sliced_locally(self):
        query = music_body("succeeded", [music_asset()])
        routes = {
            ("GET", f"/v1/music/generations/{TASK_ID}"): (200, query),
            ("GET", f"/v1/files/{ASSET_ID}"): (200, AUDIO, {"content-type": "audio/mpeg"}),
        }
        with self.client_for(routes) as client:
            inline = client.get(f"/api/tasks/music/{TASK_ID}/file")
            download = client.get(f"/api/tasks/music/{TASK_ID}/file?download=1")
            partial = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=0-1"})
            middle = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=2-5"})
            opened = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=40-"})
            suffix = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=-4"})
            clamped = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=40-80"})
            whole = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=-100"})
            exact = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=0-43"})
            missing = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=44-50"})
            multi = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=0-1,2-3"})
            invalid = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=abc"})
            backwards = client.get(f"/api/tasks/music/{TASK_ID}/file", headers={"Range": "bytes=5-4"})

        self.assertEqual(inline.status_code, 200)
        self.assertEqual(inline.content, AUDIO)
        self.assertEqual(inline.headers["content-type"].split(";", 1)[0], "audio/mpeg")
        self.assertIn("inline", inline.headers["content-disposition"])
        self.assertIn('filename="studio_aaaaaaaa.mp3"', inline.headers["content-disposition"])
        self.assertEqual(inline.headers["cache-control"], "private, no-store")
        self.assertEqual(inline.headers["x-content-type-options"], "nosniff")
        self.assertEqual(inline.headers["accept-ranges"], "bytes")
        self.assertIn("attachment", download.headers["content-disposition"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(partial.status_code, 206)
        self.assertEqual(partial.content, AUDIO[:2])
        self.assertEqual(partial.headers["content-range"], f"bytes 0-1/{len(AUDIO)}")
        self.assertEqual(partial.headers["content-length"], "2")
        self.assertEqual(middle.content, AUDIO[2:6])
        self.assertEqual(middle.headers["content-range"], f"bytes 2-5/{len(AUDIO)}")
        self.assertEqual(opened.headers["content-range"], f"bytes 40-43/{len(AUDIO)}")
        self.assertEqual(opened.content, AUDIO[40:])
        self.assertEqual(suffix.content, AUDIO[-4:])
        self.assertEqual(suffix.headers["content-range"], f"bytes 40-43/{len(AUDIO)}")
        self.assertEqual(clamped.status_code, 206)
        self.assertEqual(clamped.headers["content-range"], f"bytes 40-43/{len(AUDIO)}")
        self.assertEqual(whole.status_code, 206)
        self.assertEqual(whole.content, AUDIO)
        self.assertEqual(whole.headers["content-range"], f"bytes 0-43/{len(AUDIO)}")
        self.assertEqual(exact.status_code, 206)
        for response in (missing, multi, invalid, backwards):
            self.assertEqual(response.status_code, 416)
            self.assertEqual(response.headers["content-range"], f"bytes */{len(AUDIO)}")
            self.assertEqual(response.content, b"")
        file_calls = [call for call in self.transport.calls if urlsplit(call["url"]).path == f"/v1/files/{ASSET_ID}"]
        self.assertGreaterEqual(len(file_calls), 2)
        for call in file_calls:
            self.assertNotIn("Authorization", call["headers"])
            self.assertFalse(call["allow_redirects"])
            self.assertEqual(urlsplit(call["url"]).netloc, "127.0.0.1:8090")
        self.assertNotIn("test-key", inline.text)
        self.assertNotIn("signature", inline.headers.get("content-disposition", ""))

    def test_music_download_refreshes_signature_and_rejects_bad_bytes(self):
        signatures = ["ab" * 32, "cd" * 32]
        state = {"index": 0}

        def handler(call):
            path = urlsplit(call["url"]).path
            if path == f"/v1/music/generations/{TASK_ID}":
                signature = signatures[state["index"]]
                state["index"] += 1
                return (200, music_body("succeeded", [music_asset(url=f"/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={signature}")]))
            if path == f"/v1/files/{ASSET_ID}":
                return (200, AUDIO, {"content-type": "audio/mpeg"})
            raise AssertionError(call["url"])

        transport = FakeTransport(handler)
        reader = InferenceClient(self.settings, transport)
        first = reader.read_file("music", TASK_ID)
        second = reader.read_file("music", TASK_ID)
        self.assertEqual(first[0], "audio/mpeg")
        self.assertEqual(first[2], "studio_aaaaaaaa.mp3")
        self.assertEqual(second[1], AUDIO)
        queries = [urlsplit(call["url"]).query for call in transport.calls if "/v1/files/" in call["url"]]
        self.assertIn(signatures[0], queries[0])
        self.assertIn(signatures[1], queries[1])

        def bad_hash(call):
            path = urlsplit(call["url"]).path
            if path.endswith(TASK_ID):
                return (200, music_body("succeeded", [music_asset()]))
            return (200, b"tampered-bytes", {"content-type": "audio/mpeg"})

        with self.assertRaises(StudioError) as caught:
            InferenceClient(self.settings, FakeTransport(bad_hash)).read_file("music", TASK_ID)
        self.assertEqual(caught.exception.http_status, 502)
        self.assertNotIn("signature", str(caught.exception))

        def bad_mime(call):
            path = urlsplit(call["url"]).path
            if path.endswith(TASK_ID):
                return (200, music_body("succeeded", [music_asset()]))
            return (200, b"<html>nope</html>", {"content-type": "text/html"})

        with self.assertRaises(StudioError):
            InferenceClient(self.settings, FakeTransport(bad_mime)).read_file("music", TASK_ID)

        def empty_file(call):
            path = urlsplit(call["url"]).path
            if path.endswith(TASK_ID):
                return (200, music_body("succeeded", [music_asset(size=1, sha="ab" * 32)]))
            return (200, b"", {"content-type": "audio/mpeg"})

        with self.assertRaises(StudioError):
            InferenceClient(self.settings, FakeTransport(empty_file)).read_file("music", TASK_ID)

    def test_relative_music_url_is_pinned_and_absolute_music_url_is_rejected(self):
        base = self.settings.inference_base_url
        relative = FIXTURE["upstream_query_succeeded"]["assets"][0]["url"]
        resolved = resolve_signed_url(base, relative, kind="music")
        self.assertEqual(resolved, "http://127.0.0.1:8090" + relative)
        absolute_same_port = f"http://192.168.10.104:8090/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}"
        self.assertEqual(
            resolve_signed_url(base, absolute_same_port, kind="image"),
            f"http://127.0.0.1:8090/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}",
        )
        video = signed_video_url("192.168.10.104:8090")
        self.assertTrue(resolve_signed_url(base, video, kind="video").startswith("http://127.0.0.1:8090/v2/files/"))
        rejected = [
            absolute_same_port,
            f"//{ASSET_ID}",
            f"//127.0.0.1:8090/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}",
            f"/v1/files/../{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}",
            f"/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={'c' * 63}",
            f"/v1/files/{ASSET_ID}?expires={EXPIRES}&expires=2&signature={SIGNATURE}",
            f"/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}&next=1",
            f"/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}#part",
            f"http://user:pass@127.0.0.1:8090/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}",
            f"/v1/files\\{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}",
            f"http://127.0.0.1:8189/v1/files/{ASSET_ID}?expires={EXPIRES}&signature={SIGNATURE}",
            signed_video_url("127.0.0.1:8090"),
        ]
        for signed in rejected:
            with self.subTest(signed=signed):
                with self.assertRaises(StudioError):
                    resolve_signed_url(base, signed, kind="music")

    def test_music_redirect_is_not_followed(self):
        signed = FIXTURE["upstream_query_succeeded"]["assets"][0]["url"]
        transport = FakeTransport(None)

        def handler(call):
            if call["url"].endswith(f"/v1/music/generations/{TASK_ID}"):
                return (200, music_body("succeeded", [music_asset(url=signed)]))
            if f"/v1/files/{ASSET_ID}" in call["url"]:
                self.assertNotIn("Authorization", call["headers"])
                self.assertFalse(call["allow_redirects"])
                return HttpResponse(302, {"location": "http://192.168.10.104:8191/secret"}, b"")
            raise AssertionError(call["url"])

        transport.handler = handler
        with self.assertRaises(StudioError) as caught:
            InferenceClient(self.settings, transport).read_file("music", TASK_ID)
        self.assertEqual(caught.exception.code, "UPSTREAM_REDIRECT")
        self.assertEqual(len(transport.calls), 2)
        self.assertFalse(any("8191" in call["url"] or call["url"].endswith("/secret") for call in transport.calls))

    def test_health_keeps_image_and_video_when_music_changes(self):
        upstream = json.loads(json.dumps(FIXTURE["upstream_health"]))
        with self.client_for({("GET", "/v1/health"): (200, upstream)}) as client:
            ready = client.get("/api/health")
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json()["inference"], "ok")
        self.assertEqual(ready.json()["providers"]["image"]["status"], "ok")
        self.assertEqual(ready.json()["providers"]["video"]["status"], "ok")
        self.assertEqual(ready.json()["providers"]["music"]["status"], "ok")
        self.assertNotIn("comfyui", ready.text.lower())
        self.assertNotIn("8191", ready.text)

        degraded = json.loads(json.dumps(upstream))
        degraded["providers"]["music"]["status"] = "degraded"
        with self.client_for({("GET", "/v1/health"): (200, degraded)}) as client:
            music_down = client.get("/api/health")
        self.assertEqual(music_down.json()["inference"], "ok")
        self.assertEqual(music_down.json()["providers"]["image"]["status"], "ok")
        self.assertEqual(music_down.json()["providers"]["video"]["status"], "ok")
        self.assertEqual(music_down.json()["providers"]["music"]["status"], "degraded")

        missing = json.loads(json.dumps(upstream))
        del missing["providers"]["music"]
        with self.client_for(
            {
                ("GET", "/v1/health"): (200, missing),
                ("POST", "/v1/images/generations"): (
                    202,
                    {"task_id": TASK_ID, "model": "MiniMax-H3-Image", "status": "queued", "size": "1024x1024"},
                ),
            }
        ) as client:
            absent = client.get("/api/health")
            image = client.post("/api/generate/image", json={"prompt": "lake", "size": "1024x1024"})
        self.assertEqual(absent.json()["inference"], "ok")
        self.assertEqual(absent.json()["providers"]["music"]["status"], "unreachable")
        self.assertEqual(absent.json()["providers"]["image"]["status"], "ok")
        self.assertEqual(image.status_code, 202)
        self.assertEqual(image.json()["media_type"], "image")

        def explode(_call):
            raise ConnectionError("down")

        with self.client_for({("GET", "/v1/health"): explode}) as client:
            offline = client.get("/api/health")
        self.assertEqual(offline.json()["inference"], "unreachable")
        self.assertEqual(offline.json()["providers"]["music"]["status"], "unreachable")
        self.assertEqual(offline.json()["providers"]["video"]["status"], "unreachable")

        self.settings = make_settings(Path(self.tmp.name), inference_api_key="")
        with self.client_for({}) as client:
            unconfigured = client.get("/api/health")
            music = client.post("/api/generate/music", json={"caption": "pop", "max_duration": 15})
        self.assertEqual(unconfigured.json()["inference"], "misconfigured")
        self.assertEqual(unconfigured.json()["providers"]["music"]["status"], "misconfigured")
        self.assertEqual(unconfigured.json()["providers"]["image"]["status"], "misconfigured")
        self.assertEqual(music.status_code, 503)
        self.assertEqual(self.transport.calls, [])

    def test_image_range_header_does_not_change_the_existing_proxy(self):
        png = png_bytes()
        routes = {
            ("GET", f"/v1/images/generations/{TASK_ID}"): (
                200,
                {
                    "task_id": TASK_ID,
                    "model": "MiniMax-H3-Image",
                    "status": "succeeded",
                    "size": "1024x1024",
                    "assets": [
                        {
                            "asset_id": ASSET_ID,
                            "mime_type": "image/png",
                            "url": signed_image_path(),
                            "sha256": "d" * 64,
                            "size_bytes": 8,
                        }
                    ],
                },
            ),
            ("GET", f"/v1/files/{ASSET_ID}"): (200, png, {"content-type": "image/png"}),
        }
        with self.client_for(routes) as client:
            response = client.get(f"/api/tasks/image/{TASK_ID}/file", headers={"Range": "bytes=0-1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, png)
        self.assertNotIn("content-range", response.headers)

    def test_invalid_upstream_music_contract_is_not_success(self):
        bad_seed = dict(FIXTURE["upstream_create_202"])
        bad_seed["seed"] = True
        bad_model = dict(FIXTURE["upstream_create_202"])
        bad_model["model"] = "other"
        with self.client_for({("POST", "/v1/music/generations"): (202, bad_seed)}) as client:
            response = client.post("/api/generate/music", json={"caption": "pop", "max_duration": 15, "seed": "1"})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("test-key", response.text)
        with self.client_for({("POST", "/v1/music/generations"): (202, bad_model)}) as client:
            response = client.post("/api/generate/music", json={"caption": "pop", "max_duration": 15})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(len(self.transport.calls), 1)


class MusicSecurityTests(unittest.TestCase):
    def test_fixture_and_page_contract_do_not_depend_on_the_dev_kit_path(self):
        self.assertEqual(AUDIO_SHA, FIXTURE["upstream_query_succeeded"]["assets"][0]["sha256"])
        self.assertEqual(len(AUDIO), 44)
        self.assertIn(b"NOT playable", AUDIO)
        self.assertTrue((ROOT / "tests" / "fixtures" / "music_contract.json").is_file())
        self.assertNotIn("INFERENCE_API_KEY=", FIXTURE["note"])


if __name__ == "__main__":
    unittest.main()
