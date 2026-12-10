"""학교 계정 제출 없이 HTTP 보안 경계와 Flutter 계약을 검증한다."""

import threading
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace

from fastapi.testclient import TestClient

from server.inbbi_server.api import ApiSettings, create_app
from server.inbbi_server.iclass_login import LoginResult, LoginStatus
from server.inbbi_server.sessions import InvalidSession, SessionStore


class Provider:
    def __init__(self, status=LoginStatus.LOGIN_CONFIRMED):
        self.status = status
        self.calls = []

    async def login(self, account, password):
        self.calls.append((account, password))
        if isinstance(self.status, Exception):
            raise self.status
        identity = "school-identity" if self.status == LoginStatus.AUTHENTICATED else None
        return LoginResult(self.status, identity)


class Store:
    def __init__(self):
        self.calls = []
        self.thread = None

    def issue(self, account):
        self.thread = threading.get_ident()
        self.calls.append(("issue", account))
        return SimpleNamespace(access_token="fixture-access", refresh_token="fixture-refresh", expires_in=900)

    def rotate(self, token):
        self.calls.append(("rotate", token))
        if token != "fixture-refresh":
            raise InvalidSession()
        return SimpleNamespace(access_token="fixture-next", refresh_token="fixture-rotated", expires_in=900)

    def revoke(self, token):
        self.calls.append(("revoke", token))

    def authenticate(self, token):
        if token != "fixture-access":
            raise InvalidSession()
        return "opaque-user"


class AuthApiTests(unittest.TestCase):
    def setUp(self):
        self.provider, self.store = Provider(), Store()
        self.settings = ApiSettings(allowed_origins=("https://app.example",))
        self.client = TestClient(create_app(self.provider, self.store, self.settings))
        self.web = {"Origin": "https://app.example"}

    def login(self, **kwargs):
        return self.client.post("/api/v1/auth/login", json={"loginId": "StudentA", "password": "fixture-password"}, **kwargs)

    def test_native_contract_exact_account_and_threadpool(self):
        result = self.login()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {"accessToken": "fixture-access", "refreshToken": "fixture-refresh", "expiresIn": 900})
        self.assertEqual(self.store.calls, [("issue", "StudentA")])
        self.assertEqual(self.provider.calls, [("StudentA", "fixture-password")])
        self.assertNotEqual(self.store.thread, threading.get_ident())
        self.assertNotIn("set-cookie", result.headers)
        self.assertEqual(result.headers["cache-control"], "no-store")
        refreshed = self.client.post("/api/v1/auth/refresh", json={"refreshToken": "fixture-refresh"})
        self.assertEqual(refreshed.json()["refreshToken"], "fixture-rotated")
        self.assertEqual(self.client.post("/api/v1/auth/logout", json={"refreshToken": "fixture-refresh"}).status_code, 204)

    def test_web_cookie_and_rotation_no_json_refresh(self):
        response = self.login(headers=self.web)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("refreshToken", response.json())
        cookie = response.headers["set-cookie"]
        for attribute in ("HttpOnly", "Secure", "SameSite=lax", "Path=/api/v1/auth"):
            self.assertIn(attribute, cookie)
        response = self.client.post("/api/v1/auth/refresh", json={}, headers={**self.web, "Cookie": "inbbi_refresh=fixture-refresh"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("refreshToken", response.json())
        self.assertIn("inbbi_refresh=fixture-rotated", response.headers["set-cookie"])
        response = self.client.post("/api/v1/auth/logout", json={}, headers={**self.web, "Cookie": "inbbi_refresh=fixture-refresh"})
        self.assertEqual(response.status_code, 204)
        self.assertIn("Max-Age=0", response.headers["set-cookie"])

    def test_origin_csrf_and_web_native_separation(self):
        rejected = self.login(headers={"Origin": "https://evil.example"})
        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(rejected.json(), {"error": "forbidden", "code": "forbidden"})
        self.assertEqual(self.provider.calls, [])
        for route in ("refresh", "logout"):
            path = "/api/v1/auth/" + route
            response = self.client.post(path, json={}, headers={"Cookie": "inbbi_refresh=fixture-refresh"})
            self.assertEqual(response.status_code, 403)
            response = self.client.post(path, json={"refreshToken": "fixture-refresh"}, headers=self.web)
            self.assertEqual(response.status_code, 400)
            response = self.client.post(path, json={}, headers={"Origin": "null", "Cookie": "inbbi_refresh=fixture-refresh"})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.store.calls, [])

    def test_preflight_credentials_allowlist(self):
        response = self.client.options("/api/v1/auth/login", headers={**self.web, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "https://app.example")
        self.assertEqual(response.headers["access-control-allow-credentials"], "true")

    def test_provider_statuses_and_no_session_on_failure(self):
        expected = {
            LoginStatus.INVALID_CREDENTIALS: 401, LoginStatus.ADDITIONAL_AUTH_REQUIRED: 409,
            LoginStatus.UNAVAILABLE: 503, LoginStatus.INDETERMINATE: 503,
            LoginStatus.INVALID_INPUT: 400, LoginStatus.BUSY: 429,
        }
        for status, http_status in expected.items():
            with self.subTest(status=status):
                provider, store = Provider(status), Store()
                client = TestClient(create_app(provider, store, ApiSettings()))
                response = client.post("/api/v1/auth/login", json={"loginId": "StudentA", "password": "fixture-password"})
                self.assertEqual(response.status_code, http_status)
                legacy = "unavailable" if status == LoginStatus.INDETERMINATE else status.value
                self.assertEqual(response.json(), {"error": legacy, "code": status.value})
                self.assertEqual(store.calls, [])
                self.assertNotIn("fixture-password", response.text)
        self.provider.status = LoginStatus.AUTHENTICATED
        self.assertEqual(self.login().status_code, 200)
        self.assertEqual(self.store.calls[-1], ("issue", "StudentA"))

    def test_invalid_input_never_reflects_password(self):
        cases = [[], {}, {"loginId": "한글", "password": "fixture-password"},
                 {"loginId": " StudentA", "password": "fixture-password"},
                 {"loginId": "a", "password": 123}, {"loginId": "a", "password": "x" * 9000}]
        for value in cases:
            response = self.client.post("/api/v1/auth/login", json=value)
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json(), {"error": "invalid_input", "code": "invalid_input"})
        response = self.client.post("/api/v1/auth/login", content=b'{"password":"fixture-password"', headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("fixture-password", response.text)
        self.assertEqual(self.provider.calls, [])

    def test_rate_limit_blocks_account_switching(self):
        client = TestClient(create_app(self.provider, self.store, ApiSettings(login_limit=2)))
        for account in ("a", "b"):
            self.assertEqual(client.post("/api/v1/auth/login", json={"loginId": account, "password": "fixture-password"}).status_code, 200)
        response = client.post("/api/v1/auth/login", json={"loginId": "c", "password": "fixture-password"})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json(), {"error": "busy", "code": "busy"})
        self.assertIn("retry-after", response.headers)
        self.assertEqual(len(self.provider.calls), 2)

    def test_me_invalid_refresh_and_idempotent_logout(self):
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": "Bearer fixture-access"}).json(), {"userId": "opaque-user"})
        response = self.client.post("/api/v1/auth/refresh", json={"refreshToken": "invalid"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"error": "invalid_credentials"})
        self.assertEqual(self.client.post("/api/v1/auth/logout", json={}).status_code, 204)
        self.assertEqual(self.client.get("/healthz").json(), {"status": "ok"})

    def test_provider_and_database_exceptions_are_redacted(self):
        self.provider.status = RuntimeError("fixture-password fixture-refresh database-secret")
        response = self.login()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "unavailable", "code": "unavailable"})
        self.provider.status = LoginStatus.LOGIN_CONFIRMED
        def failing_issue(account):
            raise RuntimeError("fixture-password database-secret")
        self.store.issue = failing_issue
        self.assertEqual(self.login().json(), {"error": "unavailable", "code": "unavailable"})

    def test_lifespan_injection(self):
        events = []
        @asynccontextmanager
        async def lifespan(app):
            events.append("start")
            yield
            events.append("stop")
        with TestClient(create_app(self.provider, self.store, self.settings, lifespan)) as client:
            self.assertEqual(client.get("/healthz").status_code, 200)
        self.assertEqual(events, ["start", "stop"])

    def test_real_session_refresh_replay_logout_and_isolation(self):
        store = SessionStore("sqlite://", b"fixture-identity-key-32-bytes-long!")
        self.addCleanup(store.close)
        client = TestClient(create_app(self.provider, store, ApiSettings()))
        def login(account):
            return client.post("/api/v1/auth/login", json={"loginId": account, "password": "fixture-password"}).json()
        first, other = login("StudentA"), login("StudentB")
        def me(token):
            return client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + token})
        self.assertNotEqual(me(first["accessToken"]).json(), me(other["accessToken"]).json())
        rotated = client.post("/api/v1/auth/refresh", json={"refreshToken": first["refreshToken"]}).json()
        self.assertEqual(client.post("/api/v1/auth/refresh", json={"refreshToken": first["refreshToken"]}).status_code, 401)
        self.assertEqual(me(rotated["accessToken"]).status_code, 401)
        self.assertEqual(me(other["accessToken"]).status_code, 200)
        self.assertEqual(client.post("/api/v1/auth/logout", json={"refreshToken": other["refreshToken"]}).status_code, 204)
        self.assertEqual(me(other["accessToken"]).status_code, 401)


if __name__ == "__main__":
    unittest.main()
