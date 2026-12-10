"""Flutter 인증 계약과 학교 로그인 어댑터 사이의 HTTP 경계."""

import asyncio
import hashlib
import json
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from functools import partial

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from .course_progress import project_progress
from .course_snapshots import CourseSnapshotStore
from .course_sync import (
    build_manifest, cache_scope, manifest_etag, manifest_is_current, resource_path, resource_revision,
)
from .iclass_login import LoginStatus
from .sessions import InvalidSession


COOKIE = "inbbi_refresh"
COOKIE_PATH = "/api/v1/auth"
LOGIN_PATH = f"{COOKIE_PATH}/login"
LOGIN_FAILURE_STATUSES = {
    LoginStatus.INVALID_INPUT: 400,
    LoginStatus.INVALID_CREDENTIALS: 401,
    LoginStatus.ADDITIONAL_AUTH_REQUIRED: 409,
    LoginStatus.BUSY: 429,
    LoginStatus.INDETERMINATE: 503,
    LoginStatus.UNAVAILABLE: 503,
}


@dataclass(frozen=True)
class ApiSettings:
    allowed_origins: tuple[str, ...] = ()
    secure_cookies: bool = True
    cookie_samesite: str = "lax"
    login_limit: int = 5
    login_window: int = 300
    allowed_methods: tuple[str, ...] = ("GET", "POST")

    def __post_init__(self):
        if self.cookie_samesite not in ("strict", "lax", "none"):
            raise ValueError("Invalid cookie policy")
        if self.cookie_samesite == "none" and not self.secure_cookies:
            raise ValueError("SameSite none requires secure cookies")
        if self.login_limit < 1 or self.login_window < 1:
            raise ValueError("Invalid rate limit")
        if "*" in self.allowed_origins:
            raise ValueError("Explicit origins required")


class InputError(Exception):
    pass


def error(code, status):
    return JSONResponse({"error": code}, status_code=status)


def login_error(code, status, *, legacy_error=None):
    return JSONResponse({"error": legacy_error or code, "code": code}, status_code=status)


async def read_body(request):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 8192:
            raise InputError()
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise InputError()
    try:
        value = json.loads(data)
    except (ValueError, UnicodeError):
        raise InputError() from None
    if not isinstance(value, dict):
        raise InputError()
    return value


class LoginLimiter:
    """프로세스별 제한. 분산 배포는 공유 limiter로 대체해야 한다."""

    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self.entries = OrderedDict()

    def allow(self, client, account):
        now = time.monotonic()
        # 원시 계정은 제한 상태에도 보관하지 않는다.
        digest = hashlib.sha256(account.encode("ascii")).hexdigest()
        keys = (("client", client), ("account", client, digest))
        for key in keys:
            times = self.entries.get(key, deque())
            while times and times[0] <= now - self.window:
                times.popleft()
            if len(times) >= self.limit:
                return False
        if len(self.entries) >= 20000:
            for key in list(self.entries):
                times = self.entries[key]
                if not times or times[-1] <= now - self.window:
                    del self.entries[key]
            if len(self.entries) >= 20000:
                return False
        for key in keys:
            self.entries.setdefault(key, deque()).append(now)
        return True


def create_app(authenticator, store, settings: ApiSettings, lifespan=None, *,
               course_snapshots: CourseSnapshotStore | None = None):
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    publications = app.state.coursework_publications = set()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_credentials=True,
        allow_methods=list(settings.allowed_methods),
        allow_headers=["Content-Type", "Authorization", "If-None-Match"],
        expose_headers=["ETag", "X-IClass-Revision"],
    )
    limiter = LoginLimiter(settings.login_limit, settings.login_window)

    @app.middleware("http")
    async def boundary(request, call_next):
        failure = (
            login_error
            if request.method == "POST" and request.url.path in (LOGIN_PATH, LOGIN_PATH + "/")
            else error
        )
        origin = request.headers.get("origin")
        if origin is not None and origin not in settings.allowed_origins:
            response = failure("forbidden", 403)
        else:
            try:
                response = await call_next(request)
            except Exception:
                # 제공자/DB 예외에 비밀번호·토큰이 포함될 수 있다.
                response = failure(LoginStatus.UNAVAILABLE.value, 503)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        return response

    def token_response(pair, web):
        value = {"accessToken": pair.access_token, "expiresIn": pair.expires_in}
        if not web:
            value["refreshToken"] = pair.refresh_token
        response = JSONResponse(value)
        if web:
            response.set_cookie(
                COOKIE, pair.refresh_token, httponly=True,
                secure=settings.secure_cookies, samesite=settings.cookie_samesite,
                path=COOKIE_PATH,
            )
        return response

    async def refresh_token(request):
        data = await read_body(request)
        if set(data) - {"refreshToken"}:
            raise InputError()
        web = request.headers.get("origin") is not None
        if web:
            if "refreshToken" in data:
                raise InputError()
            token = request.cookies.get(COOKIE)
        else:
            if COOKIE in request.cookies:
                return None, False, error("forbidden", 403)
            token = data.get("refreshToken")
        if not isinstance(token, str) or not token or len(token) > 512:
            return None, web, error("invalid_credentials", 401)
        return token, web, None

    @app.get("/healthz")
    async def health():
        return {"status": "ok"}

    @app.post(LOGIN_PATH)
    async def login(request: Request):
        try:
            data = await read_body(request)
            account, password = data.get("loginId"), data.get("password")
            if (set(data) != {"loginId", "password"}
                    or not isinstance(account, str) or not account
                    or len(account) > 256 or not account.isascii()
                    or any(ord(char) < 33 or ord(char) > 126 for char in account)
                    or not isinstance(password, str) or not password or len(password) > 1024):
                raise InputError()
        except InputError:
            return login_error(LoginStatus.INVALID_INPUT.value, 400)
        client = request.client.host if request.client else "unknown"
        if not limiter.allow(client, account):
            response = login_error(LoginStatus.BUSY.value, 429)
            response.headers["Retry-After"] = str(settings.login_window)
            return response
        result = await authenticator.login(account, password)
        if result.status in (LoginStatus.LOGIN_CONFIRMED, LoginStatus.AUTHENTICATED):
            pair = await run_in_threadpool(store.issue, account)
            response = token_response(pair, request.headers.get("origin") is not None)
            if course_snapshots is not None:
                try:
                    user_id = await run_in_threadpool(store.authenticate, pair.access_token)
                    recorded = await run_in_threadpool(
                        course_snapshots.record,
                        user_id, result.courses, assignments=result.assignments,
                        learning=result.learning, display_name=result.display_name, profile=result.profile,
                        course_notices=result.course_notices,
                        coursework_pending=result.coursework_task is not None,
                    )
                    if result.coursework_task is not None:
                        async def publish_coursework(task):
                            collected = None
                            try:
                                if not task.cancelled():
                                    collected = task.result()
                            except Exception:
                                pass
                            try:
                                await run_in_threadpool(
                                    course_snapshots.complete_coursework, user_id, recorded,
                                    assignments=collected.assignments if collected else None,
                                    learning=collected.learning if collected else None,
                                    course_notices=collected.course_notices if collected else None,
                                )
                            except Exception:
                                # 학습 결과의 쓰기 실패가 앱 세션을 무효화하지 않는다.
                                pass

                        def schedule_publication(task):
                            publication = asyncio.create_task(publish_coursework(task))
                            publications.add(publication)
                            publication.add_done_callback(publications.discard)

                        result.coursework_task.add_done_callback(schedule_publication)
                except Exception:
                    # 수강 목록이 제공되지 않아도 이미 발급한 앱 세션을 반환한다.
                    pass
            return response
        failure = result.status
        if failure not in LOGIN_FAILURE_STATUSES:
            failure = LoginStatus.UNAVAILABLE
        legacy_error = LoginStatus.UNAVAILABLE.value if failure == LoginStatus.INDETERMINATE else None
        return login_error(failure.value, LOGIN_FAILURE_STATUSES[failure], legacy_error=legacy_error)

    @app.post("/api/v1/auth/refresh")
    async def refresh(request: Request):
        try:
            token, web, failure = await refresh_token(request)
            if failure is not None:
                return failure
            pair = await run_in_threadpool(store.rotate, token)
            return token_response(pair, web)
        except InputError:
            return error("invalid_input", 400)
        except InvalidSession:
            return error("invalid_credentials", 401)

    @app.post("/api/v1/auth/logout")
    async def logout(request: Request):
        try:
            token, web, failure = await refresh_token(request)
            if failure is not None:
                # 없는 토큰의 로그아웃은 멱등이지만 CSRF 거절은 유지한다.
                if failure.status_code != 401:
                    return failure
            else:
                await run_in_threadpool(store.revoke, token)
            response = Response(status_code=204)
            if web:
                response.delete_cookie(
                    COOKIE, path=COOKIE_PATH, secure=settings.secure_cookies,
                    httponly=True, samesite=settings.cookie_samesite,
                )
            return response
        except InputError:
            return error("invalid_input", 400)

    async def authenticate_bearer(request):
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 512:
            raise InvalidSession()
        return await run_in_threadpool(store.authenticate, token)

    @app.get("/api/v1/auth/me")
    async def me(request: Request):
        try:
            user = await authenticate_bearer(request)
            return {"userId": user}
        except InvalidSession:
            return error("invalid_credentials", 401)

    async def collection_response(request: Request, getter, *, resource, empty=None):
        try:
            user = await authenticate_bearer(request)
        except InvalidSession:
            return error("invalid_credentials", 401)
        if getter is None:
            payload = empty() if empty else {"status": "not_collected", "collectedAt": None, "items": []}
        else:
            payload = await run_in_threadpool(getter, user)
        revision = resource_revision(cache_scope(user), resource_path(resource, payload), payload)
        return JSONResponse(payload, headers={"X-IClass-Revision": revision})

    @app.get("/api/v1/courses")
    async def courses(request: Request):
        return await collection_response(request, course_snapshots.get if course_snapshots else None, resource="courses")

    @app.get("/api/v1/assignments")
    async def assignments(request: Request):
        return await collection_response(
            request, course_snapshots.get_assignments if course_snapshots else None, resource="assignments",
        )

    @app.get("/api/v1/learning-items")
    async def learning_items(request: Request):
        return await collection_response(
            request, course_snapshots.get_learning_items if course_snapshots else None, resource="learning-items",
        )

    @app.get("/api/v1/learning-profile")
    async def learning_profile(request: Request):
        return await collection_response(
            request, course_snapshots.get_profile if course_snapshots else None, resource="learning-profile",
            empty=lambda: {"status": "not_collected", "collectedAt": None, "displayName": None,
                           "department": None, "grade": None},
        )

    @app.get("/api/v1/course-notices")
    async def course_notices(request: Request):
        return await collection_response(
            request, course_snapshots.get_course_notices if course_snapshots else None, resource="course-notices",
        )

    @app.get("/api/v1/course-deadlines")
    async def course_deadlines(request: Request):
        return await collection_response(
            request, course_snapshots.get_course_deadlines if course_snapshots else None, resource="course-deadlines",
        )

    def requested_week(request):
        raw = request.query_params.get("weekStart")
        if raw is None:
            return None
        try:
            week = date.fromisoformat(raw)
        except ValueError:
            raise InputError() from None
        if raw != week.isoformat() or week.weekday() != 0 or week > date.max - timedelta(days=7):
            raise InputError()
        return week

    @app.get("/api/v1/course-progress")
    async def course_progress(request: Request):
        try:
            week_start = requested_week(request)
        except InputError:
            return error("invalid_input", 400)
        return await collection_response(
            request, partial(course_snapshots.get_course_progress, week_start=week_start) if course_snapshots else None,
            resource="course-progress", empty=partial(project_progress, week_start=week_start),
        )

    @app.get("/api/v1/iclass/sync-manifest")
    async def iclass_sync_manifest(request: Request):
        try:
            user = await authenticate_bearer(request)
        except InvalidSession:
            return error("invalid_credentials", 401)
        try:
            week_start = requested_week(request)
        except InputError:
            return error("invalid_input", 400)
        source = course_snapshots if course_snapshots is not None else CourseSnapshotStore()
        manifest = await run_in_threadpool(build_manifest, source, user, week_start=week_start)
        etag = manifest_etag(manifest)
        headers = {"ETag": etag, "Vary": "Authorization"}
        if manifest_is_current(request.headers.getlist("if-none-match"), etag):
            return Response(status_code=304, headers=headers)
        return JSONResponse(manifest, headers=headers)

    return app
