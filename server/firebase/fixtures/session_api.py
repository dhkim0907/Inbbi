"""Run isolated FastAPI sessions for local Firebase and Flutter tests."""

import argparse
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from server.inbbi_server.api import ApiSettings, create_app
from server.inbbi_server.course_snapshots import CourseSnapshotStore
from server.inbbi_server.firebase_proxy import FIREBASE_ALLOWED_METHODS, add_firebase_emulator_proxy
from server.inbbi_server.iclass_login import LoginResult, LoginStatus
from server.inbbi_server.iclass_courses import Course
from server.inbbi_server.sessions import SessionStore


class FakeSchoolAuthenticator:
    async def login(self, account, password):
        if password == "fixture-password":
            if account == "fixture-student-a":
                return LoginResult(LoginStatus.LOGIN_CONFIRMED, courses=(
                    Course("101", "웹 프로그래밍 (테스트)", "https://learn.inha.ac.kr/course/view.php?id=101", 40),
                    Course("102", "자료구조 (테스트)", "https://learn.inha.ac.kr/course/view.php?id=102"),
                ))
            if account == "fixture-student-b":
                return LoginResult(LoginStatus.LOGIN_CONFIRMED, courses=())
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
        allowed_methods=FIREBASE_ALLOWED_METHODS,
    )
    app = create_app(
        FakeSchoolAuthenticator(), store, settings, lifespan, course_snapshots=CourseSnapshotStore(),
    )
    add_firebase_emulator_proxy(app)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
