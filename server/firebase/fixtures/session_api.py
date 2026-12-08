"""Run isolated FastAPI sessions for local Firebase and Flutter tests."""

import argparse
import re
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from fastapi import Request
from fastapi.responses import Response

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from server.inbbi_server.api import ApiSettings, InputError, create_app, error, read_body
from server.inbbi_server.iclass_login import LoginResult, LoginStatus
from server.inbbi_server.sessions import SessionStore


FUNCTIONS_API = "http://127.0.0.1:5001/demo-inbbi/us-central1/api"
DOMAIN_PATH = re.compile(
    r"/api/v1/(?:calendar/(?:events|app-events(?:/[^/]+)?)"
    r"|auth/firebase/token"
    r"|notifications(?:/[^/]+/receipts)?|devices/[^/]+/fcm-token"
    r"|notification-preferences)"
)


def add_domain_proxy(app):
    """Expose auth and Firebase domain APIs at a single local Flutter base URL."""
    @app.api_route("/api/v1/{domain_path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
    async def proxy(request: Request, domain_path: str):
        path = request.scope["raw_path"].decode("ascii")
        if not DOMAIN_PATH.fullmatch(path):
            return error("not_found", 404)
        headers = {}
        authorization = request.headers.get("authorization")
        if authorization is not None:
            headers["Authorization"] = authorization
        payload = {}
        if path == "/api/v1/auth/firebase/token":
            if request.method != "POST":
                return error("method_not_allowed", 405)
        elif request.method in {"POST", "PATCH", "PUT"}:
            try:
                payload["json"] = await read_body(request)
            except InputError:
                return error("invalid_input", 400)
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=False, trust_env=False) as client:
                response = await client.request(
                    request.method, FUNCTIONS_API + path, params=request.query_params,
                    headers=headers, **payload,
                )
        except httpx.HTTPError:
            return error("firebase_unavailable", 503)
        return Response(
            response.content,
            status_code=response.status_code,
            headers={"Content-Type": response.headers.get("Content-Type", "application/json")},
        )


class FakeSchoolAuthenticator:
    async def login(self, account, password):
        if account in {"fixture-student-a", "fixture-student-b"} and password == "fixture-password":
            return LoginResult(LoginStatus.LOGIN_CONFIRMED)
        return LoginResult(LoginStatus.INVALID_CREDENTIALS)


def web_port(value):
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a port from 1 to 65535") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("expected a port from 1 to 65535")
    return port


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int)
    parser.add_argument(
        "--web-port", type=web_port, default=8080,
        help="Flutter web port (default: 8080)",
    )
    parser.add_argument(
        "--web-host", choices=("127.0.0.1", "localhost"), default="127.0.0.1",
        help="Flutter web origin hostname (default: 127.0.0.1)",
    )
    args = parser.parse_args()
    store = SessionStore("sqlite://", secrets.token_bytes(32))

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            store.close()

    settings = ApiSettings(
        allowed_origins=(f"http://{args.web_host}:{args.web_port}",),
        secure_cookies=False,
        allowed_methods=("GET", "POST", "PATCH", "PUT", "DELETE"),
    )
    app = create_app(FakeSchoolAuthenticator(), store, settings, lifespan)
    add_domain_proxy(app)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
