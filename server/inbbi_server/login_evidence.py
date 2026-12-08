"""로그인 후 DOM의 제한된 식별자 후보를 비교하는 진단 전용 코드."""

import re
import asyncio

from .iclass_login import IClassLogin, LoginResult, LoginStatus


async def collect_display_name(page):
    """Read only the visible name from the signed-in user's own menu."""
    if not IClassLogin._trusted_origin(page.url):
        return None
    names = await page.evaluate("""() => Array.from(document.querySelectorAll(
        '.usermenu .usertext, [data-region="usermenu"] .usertext, .usermenu li.user_department'
    )).filter(node => node.getClientRects().length &&
        !node.closest('[hidden], [aria-hidden="true"]')).map(node => node.textContent)""")
    if not IClassLogin._trusted_origin(page.url) or not isinstance(names, list):
        return None
    unique = {" ".join(name.split()) for name in names if isinstance(name, str)}
    unique.discard("")
    if len(unique) != 1:
        return None
    name = unique.pop()
    return name if len(name) <= 100 else None


# 다른 학생의 프로필 링크를 현재 사용자로 오인하지 않도록 전체 문서를
# 검색하지 않는다. 아래 후보가 실제 I-Class의 현재 사용자인지는 별도 검증한다.
IDENTITY_SNAPSHOT = """() => {
    const ids = [];
    const notices = document.querySelectorAll('#nav-notification-popover-container[data-userid]');
    for (const node of notices) ids.push({source: 'notification_userid', value: node.getAttribute('data-userid')});
    for (const node of document.querySelectorAll('.usermenu a[href]')) {
        const url = new URL(node.getAttribute('href'), location.href);
        if (url.origin === location.origin && url.pathname === '/user/profile.php') {
            ids.push({source: 'user_menu_profile', value: url.searchParams.get('id')});
        }
    }
    return {
        login_form: Boolean(document.querySelector('#input-username') || document.querySelector('#input-password')),
        logout_link: Array.from(document.querySelectorAll('a[href]')).some(node => {
            const url = new URL(node.getAttribute('href'), location.href);
            return url.origin === location.origin && url.pathname === '/login/logout.php';
        }),
        identities: ids
    };
}"""


def summarize_pair(first, second):
    """원시 ID를 반환하지 않고 두 관찰의 일치 여부만 요약한다."""
    def identities(snapshot):
        values = {}
        for item in snapshot.get("identities", []):
            source, value = item.get("source"), item.get("value")
            if source not in {"notification_userid", "user_menu_profile"}:
                continue
            if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,18}", value):
                values.setdefault(source, set()).add(value)
        return values

    left, right = identities(first), identities(second)
    all_left = set().union(*left.values()) if left else set()
    all_right = set().union(*right.values()) if right else set()
    stable = len(all_left) == len(all_right) == 1 and all_left == all_right
    signals = all(
        snapshot.get("trusted_origin") is True
        and snapshot.get("login_form") is False
        and snapshot.get("logout_link") is True
        for snapshot in (first, second)
    )
    return {
        "mode": "identity_evidence",
        "candidate_sources": sorted(set(left) & set(right)),
        "identity_present": bool(all_left and all_right),
        "identity_consistent": stable,
        "login_signals_consistent": signals,
        "candidate_check_passed": stable and signals,
        # 후보 위치의 의미를 실계정에서 검토하기 전 운영 인증에 사용하지 않는다.
        "automatic_authentication_verified": False,
    }


async def collect_identity_pair(page):
    async def snapshot():
        if not IClassLogin._trusted_origin(page.url):
            return {"trusted_origin": False}
        result = await page.evaluate(IDENTITY_SNAPSHOT)
        result["trusted_origin"] = IClassLogin._trusted_origin(page.url)
        return result

    first = await snapshot()
    if not first.get("trusted_origin") or first.get("login_form") or not first.get("logout_link"):
        return summarize_pair(first, {})
    await page.reload(wait_until="domcontentloaded", timeout=15000)
    second = await snapshot()
    return summarize_pair(first, second)


async def confirm_login(page, *, wait_seconds=5):
    """관찰한 학교 로그인 신호를 재확인한다. 사용자 ID나 앱 토큰은 발급하지 않는다."""
    async def confirmed_snapshot():
        if not IClassLogin._trusted_origin(page.url):
            return False
        snapshot = await page.evaluate(IDENTITY_SNAPSHOT)
        return (
            IClassLogin._trusted_origin(page.url)
            and isinstance(snapshot, dict)
            and snapshot.get("login_form") is False
            and snapshot.get("logout_link") is True
        )

    deadline = asyncio.get_running_loop().time() + wait_seconds
    while True:
        if await confirmed_snapshot():
            # 리다이렉트 중 잠깐 남은 DOM이나 캐시만으로 성공하지 않는다.
            await page.reload(wait_until="domcontentloaded", timeout=5000)
            if await confirmed_snapshot():
                return LoginResult(LoginStatus.LOGIN_CONFIRMED)
            return LoginResult(LoginStatus.INDETERMINATE)
        if asyncio.get_running_loop().time() >= deadline:
            return LoginResult(LoginStatus.INDETERMINATE)
        await asyncio.sleep(.2)
