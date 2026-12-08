"""사용자 로컬 입력으로 실제 HTTP 인증 수명을 확인한다. 토큰 출력 금지."""

from datetime import datetime, timezone
import json
from pathlib import Path

import httpx

from .check_iclass import read_credentials


def check_lifecycle(client, login_id, password):
    report = {"mode": "auth_api_lifecycle", "login": False, "access": False,
              "refresh": False, "logout": False, "revoked_access": False}
    refresh = None
    try:
        response = client.post("/api/v1/auth/login", json={"loginId": login_id, "password": password})
        report["login_status"] = response.status_code
        if response.status_code != 200:
            return report
        pair = response.json()
        access, refresh = pair.get("accessToken"), pair.get("refreshToken")
        if not isinstance(access, str) or not isinstance(refresh, str):
            return report
        report["login"] = True
        response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + access})
        if response.status_code != 200:
            return report
        user = response.json().get("userId")
        report["access"] = isinstance(user, str) and bool(user)
        response = client.post("/api/v1/auth/refresh", json={"refreshToken": refresh})
        if response.status_code != 200:
            return report
        rotated = response.json()
        new_access, new_refresh = rotated.get("accessToken"), rotated.get("refreshToken")
        if not isinstance(new_access, str) or not isinstance(new_refresh, str):
            return report
        old_refresh, refresh = refresh, new_refresh
        response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + new_access})
        report["refresh"] = (response.status_code == 200 and
                              response.json().get("userId") == user and
                              new_access != access and new_refresh != old_refresh)
        response = client.post("/api/v1/auth/logout", json={"refreshToken": refresh})
        report["logout"] = response.status_code == 204
        response = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + new_access})
        report["revoked_access"] = response.status_code == 401
        return report
    finally:
        if isinstance(refresh, str) and refresh and not report["logout"]:
            try:
                client.post("/api/v1/auth/logout", json={"refreshToken": refresh})
            except Exception:
                pass  # 통신 자체가 불가능한 경우 폐기는 보장되지 않으며 만료로 제한한다.


def main():
    report = {"mode": "auth_api_lifecycle", "status": "unavailable"}
    try:
        # 고정 loopback 대상. 프록시 환경·리다이렉트를 통해 계정을 다른 곳에 보내지 않는다.
        with httpx.Client(base_url="http://127.0.0.1:8766", timeout=15,
                          follow_redirects=False, trust_env=False) as client:
            if client.get("/healthz").status_code != 200:
                raise RuntimeError("not ready")
            login_id, password = read_credentials()
            try:
                report = check_lifecycle(client, login_id, password)
            finally:
                del login_id, password
    except (KeyboardInterrupt, EOFError):
        report["status"] = "cancelled"
    except Exception:
        report["status"] = "unavailable"
    report["recorded_at"] = datetime.now(timezone.utc).isoformat()
    destination = Path(__file__).resolve().parents[2] / "config" / "auth-api-check.local.json"
    destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
    return 0 if all(report.get(key) is True for key in (
        "login", "access", "refresh", "logout", "revoked_access"
    )) else 1


if __name__ == "__main__":
    raise SystemExit(main())
