"""실제 Playwright provider와 앱 인증 API의 실행 진입점."""

import asyncio
import argparse
import ipaddress
from contextlib import asynccontextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit

from .iclass_login import IClassLogin, LoginResult, LoginStatus
from .login_evidence import collect_learning_profile, confirm_login


ROOT = Path(__file__).resolve().parents[2]


def load_config(path):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    key = config.get("identityKey")
    if not isinstance(key, str) or len(key.encode("utf-8")) < 32:
        raise ValueError("identityKey는 32바이트 이상이어야 합니다.")
    local = config.get("allowLocalDevelopment", False)
    if type(local) is not bool:
        raise ValueError("allowLocalDevelopment는 bool이어야 합니다.")
    database = config.get("databaseUrl", "")
    if not isinstance(database, str) or not (
        database.startswith("postgresql+psycopg://")
        or (local and database.startswith("sqlite:///"))
    ):
        raise ValueError("운영 DB는 PostgreSQL, 로컬 개발 DB는 SQLite를 사용합니다.")
    origins = config.get("allowedOrigins", [])
    if not isinstance(origins, list) or not all(isinstance(x, str) for x in origins):
        raise ValueError("allowedOrigins는 출처 문자열 목록이어야 합니다.")
    for origin in origins:
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path or parsed.query or parsed.fragment
            or (parsed.scheme != "https" and not (
                local and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            ))
        ):
            raise ValueError("명시적인 HTTPS 출처만 허용합니다. 로컬 개발은 loopback HTTP 가능합니다.")
    secure = config.get("secureCookies", True)
    if type(secure) is not bool or (not secure and not local):
        raise ValueError("운영 쿠키에는 Secure가 필요합니다.")
    same_site = config.get("cookieSameSite", "lax")
    if same_site not in {"lax", "strict", "none"} or (same_site == "none" and not secure):
        raise ValueError("SameSite 설정이 올바르지 않습니다.")
    bind_host = config.get("bindHost", "127.0.0.1")
    address = ipaddress.ip_address(bind_host)
    if local and not address.is_loopback:
        raise ValueError("로컬 개발은 loopback에서만 실행합니다.")
    proxies = config.get("trustedProxyIps", [])
    if not isinstance(proxies, list) or not all(isinstance(x, str) for x in proxies):
        raise ValueError("trustedProxyIps는 명시적인 IP 목록이어야 합니다.")
    for proxy in proxies:
        ip = ipaddress.ip_address(proxy)
        if ip.is_unspecified or ip.is_multicast:
            raise ValueError("신뢰할 프록시 IP를 명시하세요.")
    browser_channel = config.get("browserChannel")
    if browser_channel is not None and (
        not local or browser_channel not in {"chrome", "msedge"}
    ):
        raise ValueError("설치된 브라우저 채널은 로컬 개발에서만 명시할 수 있습니다.")
    return config


class PlaywrightAuthenticator:
    def __init__(self):
        self.service = None

    async def login(self, login_id, password):
        if self.service is None:
            return LoginResult(LoginStatus.UNAVAILABLE)
        return await self.service.login(login_id, password)


def build_app(*, browser_channel=None, firebase_emulator=False):
    # 비밀을 포함할 수 있는 Playwright DEBUG 출력은 시작 전에 차단한다.
    if os.environ.get("DEBUG") or os.environ.get("PWDEBUG"):
        raise ValueError("DEBUG/PWDEBUG를 해제한 뒤 실행하세요.")
    from .api import ApiSettings, create_app
    from .iclass_assignments import collect_assignments
    from .iclass_course_notices import collect_course_notices
    from .iclass_courses import collect_courses
    from .iclass_learning import collect_learning
    from .public_academic_calendar import add_academic_calendar_routes
    from .custom_notices import add_custom_notice_routes
    from .public_notices import add_public_notice_routes
    from .sessions import SessionStore

    path = os.environ.get("INBBI_SERVER_CONFIG")
    if not path:
        raise ValueError("INBBI_SERVER_CONFIG에 서버 설정 파일을 지정하세요.")
    config = load_config(path)
    if firebase_emulator and not config.get("allowLocalDevelopment", False):
        raise ValueError("Firebase 에뮬레이터는 로컬 개발에서만 사용할 수 있습니다.")
    if browser_channel is not None:
        if not config.get("allowLocalDevelopment", False) or browser_channel not in {"chrome", "msedge"}:
            raise ValueError("브라우저 채널은 로컬 개발에서만 지정하세요.")
        config["browserChannel"] = browser_channel
    store = SessionStore(config["databaseUrl"], config["identityKey"].encode("utf-8"),
                         manage_schema=config.get("allowLocalDevelopment", False))
    provider = PlaywrightAuthenticator()

    @asynccontextmanager
    async def lifespan(app):
        from playwright.async_api import async_playwright

        try:
            async with async_playwright() as playwright:
                browser_options = {"headless": True}
                if config.get("browserChannel"):
                    browser_options["channel"] = config["browserChannel"]
                browser = await playwright.chromium.launch(**browser_options)
                try:
                    provider.service = IClassLogin(
                        browser, probe=confirm_login, course_collector=collect_courses,
                        assignment_collector=collect_assignments,
                        learning_collector=collect_learning,
                        profile_collector=collect_learning_profile,
                        course_notice_collector=collect_course_notices,
                        defer_coursework=True,
                    )
                    yield
                finally:
                    if provider.service is not None:
                        await provider.service.close()
                    provider.service = None
                    await browser.close()
        finally:
            if app.state.coursework_publications:
                await asyncio.gather(*app.state.coursework_publications, return_exceptions=True)
            store.close()

    settings = ApiSettings(
        allowed_origins=tuple(config.get("allowedOrigins", [])),
        secure_cookies=config.get("secureCookies", True),
        cookie_samesite=config.get("cookieSameSite", "lax"),
    )
    if firebase_emulator:
        from .firebase_proxy import FIREBASE_ALLOWED_METHODS, add_firebase_emulator_proxy

        settings = replace(settings, allowed_methods=FIREBASE_ALLOWED_METHODS)
    app = create_app(
        provider, store, settings, lifespan=lifespan, course_snapshots=store.course_snapshot_store(),
    )
    add_public_notice_routes(app)
    add_custom_notice_routes(app)
    add_academic_calendar_routes(app)
    if firebase_emulator:
        add_firebase_emulator_proxy(app)
    return app


def init_local_config():
    destination = ROOT / "config" / "server.local.json"
    destination.parent.mkdir(exist_ok=True)
    data = ROOT / ".secrets"
    data.mkdir(mode=0o700, exist_ok=True)
    config = {
        "allowLocalDevelopment": True,
        "databaseUrl": "sqlite:///" + (data / "inbbi-auth.sqlite").as_posix(),
        "identityKey": secrets.token_urlsafe(48),
        "allowedOrigins": ["http://localhost:8080", "http://127.0.0.1:8080"],
        "secureCookies": False,
        "cookieSameSite": "lax",
    }
    # 기존 설정·사용자 키를 덮어쓰지 않는다. 키 교체는 기존 사용자 매핑을 바꾼다.
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(config, stream, ensure_ascii=False, indent=2)
    print("config/server.local.json 생성 완료 (비밀 값은 출력하지 않음).")


def main():
    parser = argparse.ArgumentParser(description="Inbbi 인증 서버 (기본 loopback 전용)")
    parser.add_argument("--init-local-config", action="store_true")
    parser.add_argument("--config", default=str(ROOT / "config" / "server.local.json"))
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--browser-channel", choices=("chrome", "msedge"), help="로컬 설치 브라우저 사용")
    parser.add_argument("--firebase-emulator", action="store_true", help="로컬 demo-inbbi 에뮬레이터 연결")
    args = parser.parse_args()
    try:
        if args.init_local_config:
            init_local_config()
            return 0
        os.environ["INBBI_SERVER_CONFIG"] = args.config
        config = load_config(args.config)
        app = build_app(browser_channel=args.browser_channel, firebase_emulator=args.firebase_emulator)
    except Exception:
        print("서버 설정 또는 DB 초기화 실패. 비밀 값 없이 설정 경로·설치 상태를 확인하세요.")
        return 1
    import uvicorn

    proxies = config.get("trustedProxyIps", [])
    uvicorn.run(app, host=config.get("bindHost", "127.0.0.1"), port=args.port, access_log=False,
                proxy_headers=bool(proxies), forwarded_allow_ips=",".join(proxies), log_level="critical")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
