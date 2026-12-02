from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from studio.app_factory import create_app
from tests.helpers import make_settings


PASSWORD = "correct-horse-1"
ORIGIN = "http://testserver"


def auth_settings(tmp: Path, **overrides):
    values = dict(registration_enabled=True, cookie_secure=False, session_ttl_seconds=604800, auth_rate_limit=8, auth_rate_window_seconds=600)
    values.update(overrides)
    return make_settings(tmp, **values)


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.id().split(".")[-1])
        import tempfile

        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.tmp = Path(self._dir.name)
        self.settings = auth_settings(self.tmp)
        self.app = create_app(self.settings, _quiet_transport())
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_register_logs_in_and_stores_only_hashes(self):
        created = _register(self.client, "Alice", "Alice")
        self.assertEqual(created.status_code, 201, created.text)
        body = created.json()
        self.assertEqual(body["user"]["username"], "Alice")
        self.assertEqual(body["user"]["display_name"], "Alice")
        self.assertNotIn("password", body["user"])
        self.assertNotIn("studio_session", created.text)
        self.assertTrue(body["csrf_token"])
        cookie = created.headers["set-cookie"]
        folded = cookie.lower()
        self.assertIn("studio_session=", folded)
        self.assertIn("httponly", folded)
        self.assertIn("samesite=lax", folded)
        self.assertIn("path=/", folded)
        self.assertIn("max-age=604800", folded)
        self.assertNotIn("secure", folded)
        token = self.client.cookies.get("studio_session")
        self.assertTrue(token)
        self.assertNotIn(token, created.text)
        database = self.settings.resolved_user_db_path().read_bytes()
        self.assertNotIn(token.encode(), database)
        self.assertNotIn(PASSWORD.encode(), database)
        self.assertIn(b"$argon2id$", database)

        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()["user"]["id"], body["user"]["id"])
        self.assertEqual(me.json()["csrf_token"], body["csrf_token"])
        self.assertNotIn("password", me.text.lower())

    def test_duplicate_and_case_conflict_share_one_username(self):
        self.assertEqual(_register(self.client, "Alice").status_code, 201)
        again = _register(self.client, "alice")
        self.assertEqual(again.status_code, 409, again.text)
        self.assertEqual(again.json()["error"]["code"], "USERNAME_TAKEN")

    def test_invalid_username_and_password_are_rejected(self):
        for username, password in (
            ("ab", PASSWORD),
            ("bad name", PASSWORD),
            ("alice@example", PASSWORD),
            ("a" * 33, PASSWORD),
            ("alice", "short-pass"),
            ("alice", "x" * 129),
        ):
            response = _register(self.client, username, display=None, password=password)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(response.json()["error"]["code"], "INPUT_INVALID")

    def test_login_failure_is_uniform_and_success_refreshes_the_session(self):
        _register(self.client, "alice")
        missing = _login(self.client, "nobody", PASSWORD)
        wrong = _login(self.client, "alice", "wrong-password-1")
        self.assertEqual(missing.status_code, 401)
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(missing.json()["error"]["message"], wrong.json()["error"]["message"])
        self.assertNotIn("password", missing.text.lower())
        logged = _login(self.client, "alice", PASSWORD)
        self.assertEqual(logged.status_code, 200, logged.text)
        self.assertIn("csrf_token", logged.json())
        self.assertNotIn(self.client.cookies.get("studio_session"), logged.text)

    def test_logout_revokes_the_session_and_expired_sessions_are_rejected(self):
        registered = _register(self.client, "alice")
        csrf = self.client.get("/api/auth/me").json()["csrf_token"]
        self.assertEqual(csrf, registered.json()["csrf_token"])
        rejected = self.client.post("/api/auth/logout", headers={"X-CSRF-Token": "not-the-token"})
        self.assertEqual(rejected.status_code, 403, rejected.text)
        self.assertEqual(rejected.json()["error"]["code"], "CSRF_INVALID")
        logged_out = self.client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
        self.assertEqual(logged_out.status_code, 204, logged_out.text)
        self.assertIn("max-age=0", logged_out.headers["set-cookie"].lower())
        stolen = registered.headers["set-cookie"]
        self.assertIn("studio_session=", stolen)
        replay = TestClient(self.app)
        replay.cookies.set("studio_session", self._cookie_value(stolen))
        self.assertEqual(replay.get("/api/auth/me").status_code, 401)

        fresh = TestClient(self.app)
        fresh.__enter__()
        self.addCleanup(fresh.__exit__, None, None, None)
        self.assertEqual(_register(fresh, "bob").status_code, 201)
        self.app.state.accounts.now = lambda: datetime.now(timezone.utc) + timedelta(days=8)
        self.assertEqual(fresh.get("/api/auth/me").status_code, 401)

    def test_state_changes_require_csrf_and_anonymous_generation_is_rejected(self):
        _register(self.client, "alice")
        csrf = self.client.get("/api/auth/me").json()["csrf_token"]
        missing = self.client.post("/api/generate/image", json={"prompt": "lake", "size": "1024x1024"})
        wrong = self.client.post(
            "/api/generate/image",
            json={"prompt": "lake", "size": "1024x1024"},
            headers={"X-CSRF-Token": "not-the-token"},
        )
        self.assertEqual(missing.status_code, 403)
        self.assertEqual(wrong.status_code, 403)
        self.assertEqual(missing.json()["error"]["code"], "CSRF_INVALID")
        accepted = self.client.post(
            "/api/generate/image",
            json={"prompt": "lake", "size": "1024x1024"},
            headers={"X-CSRF-Token": csrf},
        )
        self.assertNotEqual(accepted.status_code, 401)
        self.assertNotEqual(accepted.status_code, 403)

        stranger = TestClient(self.app)
        self.assertEqual(stranger.get("/api/auth/me").status_code, 401)
        self.assertEqual(stranger.post("/api/generate/image", json={"prompt": "lake", "size": "1024x1024"}).status_code, 401)
        self.assertEqual(stranger.get("/api/tasks/image/" + "a" * 32).status_code, 401)
        self.assertEqual(stranger.get("/api/tasks/image/" + "a" * 32 + "/file").status_code, 401)
        self.assertEqual(stranger.get("/api/history?media_type=image").status_code, 401)
        health = stranger.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertNotIn("studio-users", health.text)
        self.assertNotIn(PASSWORD, health.text)
        self.assertNotIn("test-key", health.text)

    def test_register_and_login_require_a_same_origin_request(self):
        rejected = self.client.post("/api/auth/register", json={"username": "alice", "password": PASSWORD})
        foreign = self.client.post(
            "/api/auth/register",
            json={"username": "alice", "password": PASSWORD},
            headers={"Origin": "http://evil.example"},
        )
        referred = self.client.post(
            "/api/auth/login",
            json={"username": "alice", "password": PASSWORD},
            headers={"Referer": "http://evil.example/login"},
        )
        self.assertEqual(rejected.status_code, 403, rejected.text)
        self.assertEqual(foreign.status_code, 403, foreign.text)
        self.assertEqual(referred.status_code, 403, referred.text)
        allowed = self.client.post(
            "/api/auth/register",
            json={"username": "alice", "password": PASSWORD},
            headers={"Referer": "http://testserver/"},
        )
        self.assertEqual(allowed.status_code, 201, allowed.text)

    def test_registration_can_be_disabled(self):
        self.settings = auth_settings(self.tmp / "closed", registration_enabled=False)
        app = create_app(self.settings, _quiet_transport())
        with TestClient(app) as client:
            closed = _register(client, "alice")
            self.assertEqual(closed.status_code, 403, closed.text)
            self.assertEqual(closed.json()["error"]["code"], "REGISTRATION_DISABLED")
            self.assertEqual(_login(client, "alice", PASSWORD).status_code, 401)

    def test_login_and_register_are_rate_limited(self):
        self.settings = auth_settings(self.tmp / "limited", auth_rate_limit=2, auth_rate_window_seconds=600)
        app = create_app(self.settings, _quiet_transport())
        with TestClient(app) as client:
            self.assertEqual(_register(client, "alice").status_code, 201)
            self.assertEqual(_register(client, "bob").status_code, 201)
            blocked = _register(client, "cara")
            self.assertEqual(blocked.status_code, 429, blocked.text)
            self.assertEqual(blocked.json()["error"]["code"], "RATE_LIMITED")

        login_settings = auth_settings(self.tmp / "login-limit", auth_rate_limit=2, auth_rate_window_seconds=600)
        login_app = create_app(login_settings, _quiet_transport())
        with TestClient(login_app) as client:
            self.assertEqual(_register(client, "alice").status_code, 201)
            self.assertEqual(_login(client, "alice", "wrong-password-1").status_code, 401)
            self.assertEqual(_login(client, "alice", "wrong-password-2").status_code, 401)
            limited = _login(client, "alice", PASSWORD)
            self.assertEqual(limited.status_code, 429, limited.text)

    def test_two_tabs_keep_one_csrf_token_for_the_same_session(self):
        registered = _register(self.client, "alice")
        first = registered.json()["csrf_token"]
        cookie = self.client.cookies.get("studio_session")
        other = TestClient(self.app)
        other.cookies.set("studio_session", cookie)
        tab_a = self.client.get("/api/auth/me")
        tab_b = other.get("/api/auth/me")
        again = self.client.get("/api/auth/me")
        self.assertEqual(tab_a.status_code, 200, tab_a.text)
        self.assertEqual(tab_b.status_code, 200, tab_b.text)
        self.assertEqual(tab_a.json()["csrf_token"], first)
        self.assertEqual(tab_b.json()["csrf_token"], first)
        self.assertEqual(again.json()["csrf_token"], first)
        for client, token in ((self.client, first), (other, tab_b.json()["csrf_token"])):
            removed = client.delete(
                "/api/history/image/" + "a" * 32,
                headers={"X-CSRF-Token": token},
            )
            self.assertEqual(removed.status_code, 404, removed.text)
            self.assertNotEqual(removed.json()["error"]["code"], "CSRF_INVALID")
        rejected = other.post("/api/auth/logout", headers={"X-CSRF-Token": "not-the-token"})
        self.assertEqual(rejected.status_code, 403, rejected.text)
        self.assertEqual(rejected.json()["error"]["code"], "CSRF_INVALID")
        logged_out = self.client.post("/api/auth/logout", headers={"X-CSRF-Token": first})
        self.assertEqual(logged_out.status_code, 204, logged_out.text)
        self.assertEqual(other.get("/api/auth/me").status_code, 401)

    def test_secure_cookie_flag_follows_configuration(self):
        self.settings = auth_settings(self.tmp / "secure", cookie_secure=True)
        app = create_app(self.settings, _quiet_transport())
        with TestClient(app) as client:
            created = _register(client, "alice")
            self.assertEqual(created.status_code, 201, created.text)
            self.assertIn("secure", created.headers["set-cookie"].lower())

    def _cookie_value(self, header: str) -> str:
        first = header.split(";", 1)[0]
        return first.split("=", 1)[1]


def _register(client, username, display="Person", password=PASSWORD):
    payload = {"username": username, "password": password}
    if display is not None:
        payload["display_name"] = display
    return client.post("/api/auth/register", json=payload, headers={"Origin": ORIGIN})


def _login(client, username, password):
    return client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": ORIGIN},
    )


def _quiet_transport():
    from tests.helpers import route_transport

    def image(_call):
        return (202, {"task_id": "a" * 32, "status": "queued"})

    return route_transport(
        {
            ("POST", "/v1/images/generations"): image,
            ("GET", "/v1/health"): (200, {"status": "ok", "providers": {}}),
        }
    )


if __name__ == "__main__":
    unittest.main()
