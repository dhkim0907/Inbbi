import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import httpx

from server.inbbi_server.main import build_app


class FirebaseEmulatorModeTests(unittest.TestCase):
    def setUp(self):
        config = patch("server.inbbi_server.main.load_config")
        self.addCleanup(config.stop)
        self.config = config.start()
        store = patch("server.inbbi_server.sessions.SessionStore")
        self.addCleanup(store.stop)
        store.start()
        self.config.return_value = {
            "allowLocalDevelopment": True,
            "databaseUrl": "sqlite://",
            "identityKey": "local-test-key-" * 4,
            "allowedOrigins": ["http://localhost:8080"],
        }
        env = patch.dict(os.environ, {"INBBI_SERVER_CONFIG": "unused.json", "DEBUG": "", "PWDEBUG": ""})
        self.addCleanup(env.stop)
        env.start()

    def mock_upstream(self, handler):
        async_client = httpx.AsyncClient

        def create_client(**options):
            self.assertFalse(options["trust_env"])
            self.assertFalse(options["follow_redirects"])
            return async_client(transport=httpx.MockTransport(handler), **options)

        patcher = patch("server.inbbi_server.firebase_proxy.httpx.AsyncClient", side_effect=create_client)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_real_runner_enables_proxy_only_with_explicit_local_flag(self):
        self.assertEqual(TestClient(build_app()).post("/api/v1/auth/firebase/token").status_code, 404)
        self.config.return_value["allowLocalDevelopment"] = False
        with self.assertRaisesRegex(ValueError, "로컬 개발"):
            build_app(firebase_emulator=True)

    def test_token_exchange_forwards_only_bearer_and_keeps_school_login_local(self):
        def upstream(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(str(request.url), "http://127.0.0.1:5001/demo-inbbi/us-central1/api/api/v1/auth/firebase/token")
            self.assertEqual(request.headers["Authorization"], "Bearer app-session")
            self.assertNotIn("Cookie", request.headers)
            self.assertNotIn("Origin", request.headers)
            self.assertEqual(request.content, b"")
            return httpx.Response(200, json={"customToken": "emulator-token"}, headers={"Set-Cookie": "blocked=1"})

        factory = self.mock_upstream(upstream)
        # Without entering the context, TestClient skips Playwright startup.
        client = TestClient(build_app(firebase_emulator=True))
        login = client.post("/api/v1/auth/login", json={"loginId": "fixture", "password": "fixture"})
        self.assertEqual(login.status_code, 503)
        factory.assert_not_called()
        response = client.post(
            "/api/v1/auth/firebase/token", json={"password": "not-forwarded"},
            headers={"Authorization": "Bearer app-session", "Origin": "http://localhost:8080",
                     "Cookie": "inbbi_refresh=secret"},
        )
        self.assertEqual(response.json(), {"customToken": "emulator-token"})
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "http://localhost:8080")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        factory.assert_called_once()

    def test_notification_id_with_an_encoded_separator_remains_one_segment(self):
        def upstream(request):
            self.assertTrue(request.url.raw_path.endswith(b"/notifications/a%2Fb/receipts"))
            self.assertEqual(request.content, b'{"status":"opened"}')
            return httpx.Response(204)

        factory = self.mock_upstream(upstream)
        client = TestClient(build_app(firebase_emulator=True))
        response = client.post("/api/v1/notifications/a%2Fb/receipts", json={"status": "opened"})
        self.assertEqual(response.status_code, 204)
        rejected = client.post("/api/v1/notifications/a/b/receipts", json={"status": "opened"})
        self.assertEqual(rejected.status_code, 404)
        factory.assert_called_once()

    def test_course_deadline_sync_forwards_app_bearer_and_empty_body(self):
        def upstream(request):
            self.assertEqual(request.method, "POST")
            self.assertTrue(request.url.path.endswith("/api/v1/calendar/sync-course-deadlines"))
            self.assertEqual(request.headers["Authorization"], "Bearer app-session")
            self.assertNotIn("Cookie", request.headers)
            self.assertEqual(request.content, b"{}")
            return httpx.Response(200, json={"status": "ready"})

        self.mock_upstream(upstream)
        client = TestClient(build_app(firebase_emulator=True))
        response = client.post("/api/v1/calendar/sync-course-deadlines", json={},
                               headers={"Authorization": "Bearer app-session"})
        self.assertEqual(response.json(), {"status": "ready"})
