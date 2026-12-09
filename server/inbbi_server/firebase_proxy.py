"""Forward the local Flutter Firebase routes to the demo emulator only."""

from urllib.parse import quote

import httpx
from fastapi import Request
from fastapi.responses import Response

from .api import InputError, error, read_body


FUNCTIONS_API = "http://127.0.0.1:5001/demo-inbbi/us-central1/api"
FIREBASE_ALLOWED_METHODS = ("GET", "POST", "PATCH", "PUT", "DELETE")
TOKEN_PATH = "/api/v1/auth/firebase/token"
ROUTES = (
    (TOKEN_PATH, ("POST",)),
    ("/api/v1/calendar/events", ("GET",)),
    ("/api/v1/calendar/sync-course-deadlines", ("POST",)),
    ("/api/v1/calendar/app-events", ("POST",)),
    ("/api/v1/calendar/app-events/{event_id}", ("PATCH", "DELETE")),
    ("/api/v1/notifications", ("GET",)),
    ("/api/v1/notifications/{event_id:path}/receipts", ("POST",)),
    ("/api/v1/devices/{device_id:path}/fcm-token", ("PUT", "DELETE")),
    ("/api/v1/notification-preferences", ("PUT",)),
)


def add_firebase_emulator_proxy(app):
    def endpoint_for(route):
        template = route.replace(":path}", "}")

        async def proxy(request: Request):
            # ASGI decodes escaped slashes, but Firebase accepts them inside an ID.
            # Keep each encoded argument in one upstream segment.
            segments = request.path_params
            if (
                request.scope["raw_path"].count(b"/") != route.count("/")
                or any(part in {"", ".", ".."} for part in segments.values())
            ):
                return error("not_found", 404)
            path = template.format_map({key: quote(value, safe="") for key, value in segments.items()})
            headers = {}
            authorization = request.headers.get("authorization")
            if authorization is not None:
                headers["Authorization"] = authorization

            payload = {}
            if route != TOKEN_PATH and request.method in {"POST", "PATCH", "PUT"}:
                try:
                    payload["json"] = await read_body(request)
                except InputError:
                    return error("invalid_input", 400)

            try:
                async with httpx.AsyncClient(
                    timeout=10, follow_redirects=False, trust_env=False,
                ) as client:
                    upstream = await client.request(
                        request.method, FUNCTIONS_API + path, params=request.query_params,
                        headers=headers, **payload,
                    )
            except httpx.HTTPError:
                return error("firebase_unavailable", 503)
            if upstream.is_redirect:
                return error("firebase_unavailable", 503)
            return Response(
                upstream.content,
                status_code=upstream.status_code,
                headers={"Content-Type": upstream.headers.get("Content-Type", "application/json")},
            )

        return proxy

    for route, methods in ROUTES:
        app.add_api_route(route, endpoint_for(route), methods=list(methods))
