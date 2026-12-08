"""로컬 전용 I-Class 진단. 계정은 TTY에서만 입력받고 저장하지 않는다."""

import argparse
import asyncio
import getpass
import json
import sys
import threading
import warnings
from pathlib import Path
from datetime import datetime, timezone

from .iclass_login import IClassLogin, LOGIN_URL, LoginResult, LoginStatus
from .login_evidence import collect_identity_pair, confirm_login


def read_credentials():
    if not sys.stdin.isatty():
        raise ValueError("대화형 터미널에서 실행하세요.")
    # getpass가 숨김 입력에 실패하면 일반 입력으로 대체하지 않는다.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        login_id = getpass.getpass("테스트 계정 아이디(표시 안 됨): ")
        password = getpass.getpass("비밀번호(표시 안 됨): ")
    return login_id, password


def safe_report(observation, signals):
    if observation not in {"success", "credential_error", "additional_auth", "unknown"}:
        observation = "unknown"
    return {
        "mode": "manual_observation",
        "observation": observation,
        "signals": {
            key: bool(signals.get(key, False))
            for key in ("trusted_origin", "login_form", "logout_link", "profile_link")
        },
        "automatic_authentication_verified": False,
    }


async def read_observation(prompt, reader=None):
    """시간 초과 때 종료를 막지 않는 수동 관찰 입력."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()
    reader = reader or input

    def deliver(value):
        if not future.done():
            future.set_result(value)

    def worker():
        try:
            value = reader(prompt)
        except Exception:
            value = "u"
        try:
            loop.call_soon_threadsafe(deliver, value)
        except RuntimeError:
            pass  # 입력 중 진단이 끝나 이벤트 루프가 이미 종료된 경우.

    threading.Thread(target=worker, daemon=True).start()
    return await future


async def inspect_signals(page):
    trusted = IClassLogin._trusted_origin(page.url)
    if not trusted:
        return {"trusted_origin": False}
    # 링크의 존재 여부만 반환한다. URL·사용자 ID·화면 본문은 수집하지 않는다.
    signals = await page.evaluate("""() => ({
        login_form: Boolean(document.querySelector('#input-username') &&
                            document.querySelector('#input-password')),
        logout_link: Boolean(document.querySelector('a[href*="/login/logout.php"]')),
        profile_link: Boolean(document.querySelector('a[href*="/user/profile.php"]'))
    })""")
    return {"trusted_origin": True, **signals}


async def run(args):
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        options = {"headless": args.check}
        if args.channel:
            options["channel"] = args.channel
        browser = await playwright.chromium.launch(**options)
        try:
            if args.check:
                context = await browser.new_context(accept_downloads=False)
                try:
                    page = await context.new_page()
                    await page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
                    print(json.dumps({"mode": "public_page_check", "signals": await inspect_signals(page)}))
                    return 0
                finally:
                    await context.close()

            login_id, password = read_credentials()
            report = None

            async def probe(page):
                nonlocal report
                if args.auto_check:
                    result = await confirm_login(page)
                    report = safe_report("unknown", await inspect_signals(page))
                    report["login_check"] = {
                        "status": result.status.value,
                        "login_confirmed": result.status is LoginStatus.LOGIN_CONFIRMED,
                        "app_identity_verified": False,
                    }
                    return result
                # 사용자 관찰은 자동 인증의 근거로 사용하지 않는다.
                print("브라우저에서 결과를 확인하세요. 추가 계정 입력·CAPTCHA 처리는 하지 마세요.")
                answer = await read_observation(
                    "화면 관찰 결과 [s:성공/f:계정 오류/a:추가 인증/u:불명]: ",
                )
                observation = {"s": "success", "f": "credential_error", "a": "additional_auth"}.get(
                    answer.strip().lower(), "unknown"
                )
                completed_report = safe_report(observation, await inspect_signals(page))
                if args.identity_check and observation == "success":
                    completed_report["identity_check"] = await collect_identity_pair(page)
                report = completed_report
                return LoginResult(LoginStatus.INDETERMINATE)

            try:
                # 수동 관찰 시간 포함. 운영 어댑터 기본 10초 설정은 그대로 유지한다.
                result = await IClassLogin(browser, probe=probe, timeout_seconds=300).login(
                    login_id, password
                )
            finally:
                # Python 메모리의 즉각적인 영점화를 보장하는 것은 아니다.
                del login_id, password
            if report is not None:
                print(json.dumps(report))
                if args.save_report:
                    save_report(report)
                return 0 if not args.auto_check or result.status is LoginStatus.LOGIN_CONFIRMED else 1
            failed_report = safe_report("unknown", {})
            failed_report["diagnostic_status"] = result.status.value
            print(json.dumps(failed_report))
            if args.save_report:
                save_report(failed_report)
            return 1
        finally:
            await browser.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="I-Class 로컬 로그인 진단 (계정·비밀번호 인자 없음)")
    parser.add_argument("--check", action="store_true", help="계정 입력 없는 공개 페이지 점검")
    parser.add_argument("--channel", choices=("chrome", "msedge"), help="설치된 브라우저 사용")
    parser.add_argument("--identity-check", action="store_true", help="성공 관찰 후 ID 후보의 새로고침 전후 일치 검사")
    parser.add_argument("--save-report", action="store_true", help="비밀 없는 진단 결과만 config/iclass-check.local.json에 저장")
    parser.add_argument("--auto-check", action="store_true", help="사용자 판정 입력 없이 로그인 신호를 새로고침 재확인")
    args = parser.parse_args(argv)
    if args.auto_check and args.identity_check:
        parser.error("--auto-check와 --identity-check는 별도로 실행하세요.")
    # Playwright API 로그에 fill 인자가 노출되지 않게 진단 환경을 거부한다.
    import os

    if os.environ.get("DEBUG") or os.environ.get("PWDEBUG"):
        print("DEBUG/PWDEBUG를 해제한 뒤 실행하세요.", file=sys.stderr)
        return 2
    try:
        return asyncio.run(run(args))
    except (KeyboardInterrupt, EOFError):
        print("진단을 취소했습니다.", file=sys.stderr)
        return 130
    except Exception:
        print("진단을 완료하지 못했습니다. 계정 입력 없이 --check로 환경을 확인하세요.", file=sys.stderr)
        return 1


def save_report(report):
    # 고정된 허용 필드로 재구성해 원시 ID나 임의 페이지 데이터의 저장을 막는다.
    clean = safe_report(report.get("observation", "unknown"), report.get("signals", {}))
    clean["recorded_at"] = datetime.now(timezone.utc).isoformat()
    status = report.get("diagnostic_status", "completed")
    clean["diagnostic_status"] = status if status in {
        "completed", "unavailable", "indeterminate", "invalid_input", "busy"
    } else "unknown"
    if "login_check" in report:
        status = report["login_check"].get("status")
        clean["login_check"] = {
            "status": status if status in {"login_confirmed", "indeterminate"} else "unavailable",
            "login_confirmed": status == "login_confirmed",
            "app_identity_verified": False,
        }
    identity = report.get("identity_check")
    if identity is not None:
        clean["identity_check"] = {
            "candidate_sources": [s for s in identity.get("candidate_sources", [])
                                  if s in {"notification_userid", "user_menu_profile"}],
            **{key: identity.get(key) is True for key in (
                "identity_present", "identity_consistent", "login_signals_consistent", "candidate_check_passed"
            )},
            "automatic_authentication_verified": False,
        }
    destination = Path(__file__).resolve().parents[2] / "config" / "iclass-check.local.json"
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
