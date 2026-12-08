"""Run isolated FastAPI sessions for the Firebase emulator integration test."""

import argparse
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from server.inbbi_server.api import ApiSettings, create_app
from server.inbbi_server.iclass_login import LoginResult, LoginStatus
from server.inbbi_server.sessions import SessionStore


class FakeSchoolAuthenticator:
    async def login(self, account, password):
        if account in {"fixture-student-a", "fixture-student-b"} and password == "fixture-password":
            return LoginResult(LoginStatus.LOGIN_CONFIRMED)
        return LoginResult(LoginStatus.INVALID_CREDENTIALS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int)
    port = parser.parse_args().port
    store = SessionStore("sqlite://", secrets.token_bytes(32))

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            store.close()

    app = create_app(FakeSchoolAuthenticator(), store, ApiSettings(), lifespan)
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False)


if __name__ == "__main__":
    main()
