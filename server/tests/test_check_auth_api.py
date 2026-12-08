import json
import unittest

import httpx

from server.inbbi_server.check_auth_api import check_lifecycle


class ApiDiagnosticTest(unittest.TestCase):
    def test_exception_after_login_attempts_session_cleanup(self):
        revoked = []

        def handler(request):
            if request.url.path.endswith("/login"):
                return httpx.Response(200, json={"accessToken": "fixture-access", "refreshToken": "fixture-refresh"})
            if request.url.path.endswith("/me"):
                raise httpx.ConnectError("fixture-failure")
            if request.url.path.endswith("/logout"):
                revoked.append(json.loads(request.content)["refreshToken"])
                return httpx.Response(204)
            raise AssertionError("unexpected path")

        with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(httpx.ConnectError):
                check_lifecycle(client, "fixture-user", "fixture-pass")
        self.assertEqual(revoked, ["fixture-refresh"])

    def test_rotation_response_error_can_revoke_original_refresh(self):
        revoked = []

        def handler(request):
            if request.url.path.endswith("/login"):
                return httpx.Response(200, json={"accessToken": "fixture-access", "refreshToken": "fixture-refresh"})
            if request.url.path.endswith("/me"):
                return httpx.Response(200, json={"userId": "fixture-user"})
            if request.url.path.endswith("/refresh"):
                return httpx.Response(200, content=b"not-json")
            if request.url.path.endswith("/logout"):
                revoked.append(json.loads(request.content)["refreshToken"])
                return httpx.Response(204)
            raise AssertionError("unexpected path")

        with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(ValueError):
                check_lifecycle(client, "fixture-user", "fixture-pass")
        self.assertEqual(revoked, ["fixture-refresh"])
