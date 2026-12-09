"""로그인 증거를 확인하고 본인 프로필의 표시 필드를 읽는다."""

import asyncio
import re
from urllib.parse import parse_qs, urlsplit

from .iclass_login import IClassLogin, LoginResult, LoginStatus
from .learning_profile import LearningProfile


def _single_text(candidates):
    values = {" ".join(value.split()) for value in candidates if isinstance(value, str)}
    values.discard("")
    if len(values) != 1:
        return None
    value = values.pop()
    return value if len(value) <= 100 else None


def _grade(value):
    match = re.fullmatch(r"([1-9])\s*(?:학년)?", value or "")
    return int(match[1]) if match else None


async def collect_learning_profile(page):
    if not IClassLogin._trusted_origin(page.url):
        return None
    try:
        async with asyncio.timeout(1.5):
            trigger = page.locator(".user-info-menu .user-info-popover")
            if await trigger.count() == 1:
                popup = page.locator(".user-info-menu .popover-content .user-info-picture")
                if not await popup.is_visible():
                    await trigger.click(timeout=900)
                if IClassLogin._trusted_origin(page.url) and await popup.count() == 1:
                    department = _single_text(await popup.locator("p.department").all_text_contents())
                    name = _single_text(await popup.locator("h4").all_text_contents())
                    if department:
                        return LearningProfile(name, department)
    except Exception:
        pass
    menu = await page.evaluate("""() => {
        const menus = '.usermenu, [data-region="usermenu"]';
        const links = [...document.querySelectorAll(menus)]
            .flatMap(menu => [...menu.querySelectorAll('a[href]')])
            .map(link => new URL(link.href));
        return {
            names: [...document.querySelectorAll('.usermenu .usertext, [data-region="usermenu"] .usertext')]
                .filter(node => node.getClientRects().length &&
                    !node.closest('[hidden], [aria-hidden="true"]'))
                .map(node => node.textContent),
            profileIds: links.filter(url => url.origin === location.origin &&
                url.pathname === '/user/profile.php').map(url => url.searchParams.get('id'))
        };
    }""")
    if not IClassLogin._trusted_origin(page.url):
        return None
    name = _single_text(menu["names"])
    own_id = _single_text(menu["profileIds"])
    fields = {}
    if re.fullmatch(r"[1-9][0-9]{0,18}", own_id or ""):
        try:
            async with asyncio.timeout(2):
                tab = await page.context.new_page()
                try:
                    await tab.goto(
                        f"https://learn.inha.ac.kr/user/profile.php?id={own_id}",
                        wait_until="domcontentloaded",
                    )
                    if _own_profile(tab.url, own_id):
                        fields = await tab.evaluate("""() => {
                            const main = document.querySelector('main, [role="main"], #region-main');
                            if (!main) return {};
                            const fields = {department: [], affiliation: [], grade: []};
                            const labels = 'dt, th, .label, .contentnode > :is(h3, h4, h5, h6, strong)';
                            for (const label of main.querySelectorAll(labels)) {
                                const pair = label.nextElementSibling;
                                if (!pair || (!pair.matches('dd, td, .value') &&
                                    !(label.parentElement.matches('.contentnode') && pair.matches('div, p, span')))) continue;
                                if (!pair.getClientRects().length || pair.closest('[hidden], [aria-hidden="true"]')) continue;
                                const key = label.textContent.trim().replace(/[:：]$/, '').trim().toLowerCase();
                                if (['학과', '소속 학과', '소속학과', '학부(과)', 'department'].includes(key)) {
                                    fields.department.push(pair.textContent);
                                }
                                if (['소속', 'affiliation'].includes(key)) fields.affiliation.push(pair.textContent);
                                if (['학년', 'grade', 'year of study'].includes(key)) {
                                    fields.grade.push(pair.textContent);
                                }
                            }
                            return fields;
                        }""")
                        if not _own_profile(tab.url, own_id):
                            fields = {}
                finally:
                    await tab.close()
        except Exception:
            pass
    departments = fields.get("department", [])
    if not any(isinstance(value, str) and value.strip() for value in departments):
        departments = fields.get("affiliation", [])
    department = _single_text(departments)
    grades = {_grade(value) for value in fields.get("grade", [])}
    grades.discard(None)
    grade = grades.pop() if len(grades) == 1 else None
    if name or department or grade:
        return LearningProfile(name, department, grade)
    return None


def _own_profile(url, own_id):
    if not IClassLogin._trusted_origin(url):
        return False
    parsed = urlsplit(url)
    return parsed.path == "/user/profile.php" and parse_qs(parsed.query).get("id") == [own_id]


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
