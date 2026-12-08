"""Read enrolled courses in an already authenticated I-Class dashboard."""

import asyncio
from dataclasses import dataclass
import math
import re
from urllib.parse import urljoin, urlsplit


SCHOOL_ORIGIN = "https://learn.inha.ac.kr"
DASHBOARD_URL = f"{SCHOOL_ORIGIN}/my/"
MAX_COURSES = 100
_DASHBOARD_PATHS = {"/my", "/my/", "/my/index.php", "/my/courses.php"}
_LANDING_PATHS = _DASHBOARD_PATHS | {"/", "/index.php"}
_COURSE_QUERY = re.compile(r"id=([1-9][0-9]{0,17})")

_SNAPSHOT = r"""() => {
    const visible = (element) =>
        element.getClientRects().length > 0 &&
        !element.closest('[hidden], [aria-hidden="true"], .d-none');
    // Only Moodle's enrolled course overview. Dashboard navigation and public
    // course links elsewhere on the page must not be interpreted as enrolments.
    const roots = Array.from(document.querySelectorAll(
        '[data-block="myoverview"], .block_myoverview, [data-region="myoverview"], ' +
        '[data-region="course-overview"], [data-region="courses-view"], ' +
        '.progress_courses .my-course-lists'
    )).filter(visible);
    const headings = Array.from(document.querySelectorAll('h2, h3, h4, [role="heading"]'))
        .filter((heading) => visible(heading) &&
            ['강좌 전체보기', '나의 강좌'].includes(heading.textContent.trim()));
    const custom = headings.length === 1
        ? headings[0].closest('section, [role="region"], .block, .card')
        : null;
    if (custom && !roots.some((root) => root.contains(custom) || custom.contains(root))) {
        roots.push(custom);
    }
    const regions = roots.filter((root) =>
        !roots.some((ancestor) => ancestor !== root && ancestor.contains(root)));
    const links = new Set();
    let empty = false;
    for (const region of regions) {
        const views = [
            ...(region.matches('[data-region="courses-view"]') ? [region] : []),
            ...region.querySelectorAll('[data-region="courses-view"]')
        ].filter(visible);
        const filtered = views.some((view) => view.dataset.grouping &&
            !['all', 'allincludinghidden'].includes(view.dataset.grouping))
            || Array.from(region.querySelectorAll('input[type="search"]'))
                .some((input) => visible(input) && input.value.trim());
        const morePages = Array.from(region.querySelectorAll(
            '[data-control="next"], [data-control="previous"], a[rel="next"], a[rel="prev"]'
        )).some((control) => visible(control) &&
            !control.closest('.disabled, [disabled], [aria-disabled="true"]'));
        if (filtered || morePages) return {complete: false, empty: false, links: []};
        const selector = region.matches('.my-course-lists')
            ? 'a.course_link[href]'
            : region === custom
            ? 'a[href*="/course/view.php?"]'
            : 'a.coursename[href], [data-region="course-name"] a[href], ' +
              'a[data-region="course-name"][href], .my-course-lists a.course_link[href]';
        const visibleLinks = Array.from(region.querySelectorAll(selector)).filter(visible);
        const knownLinks = new Set(visibleLinks.map((link) => link.href));
        if (views.some((view) => Number(view.dataset.totalcoursecount) > knownLinks.size)) {
            return {complete: false, empty: false, links: []};
        }
        for (const link of visibleLinks) {
            links.add(link);
            if (links.size > 100) return {complete: false, empty: false, links: []};
        }
        empty ||= Array.from(region.querySelectorAll(
            '[data-region="no-courses"], [data-region="no-courses-available"]'
        )).some(visible);
    }
    return {
        complete: true,
        empty,
        links: Array.from(links, (link) => ({
            href: (link.getAttribute('href') || '').slice(0, 501),
            title: (link.querySelector('.multiline[title]')?.getAttribute('title')
                || link.querySelector('.course-name .course-title h3')?.textContent
                || link.querySelector('[data-region="course-name"]')?.textContent
                || link.textContent || '').slice(0, 251),
            progress: link.closest('[data-course-progress]')?.getAttribute('data-course-progress') ??
                link.closest('.course_box, .card')?.querySelector(
                    '[role="progressbar"][aria-valuemax="100"], progress[max="100"]'
                )?.getAttribute('aria-valuenow') ??
                link.closest('.course_box, .card')?.querySelector('progress[max="100"]')?.getAttribute('value')
        }))
    };
}"""


@dataclass(frozen=True)
class Course:
    course_id: str
    title: str
    url: str
    progress: float | None = None


def _school_url(url: str):
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme == "https"
            and parsed.hostname == "learn.inha.ac.kr"
            and parsed.port in (None, 443)
            and parsed.username is None
            and parsed.password is None
        ):
            return parsed
    except ValueError:
        pass
    return None


def _dashboard(url: str, *, include_landing: bool = False) -> bool:
    parsed = _school_url(url)
    paths = _LANDING_PATHS if include_landing else _DASHBOARD_PATHS
    return parsed is not None and parsed.path in paths


def _course(link, dashboard_url: str) -> Course | None:
    if not isinstance(link, dict):
        return None
    href, title = link.get("href"), link.get("title")
    if not isinstance(href, str) or not isinstance(title, str) or len(href) > 500:
        return None
    title = " ".join(title.split())
    if not title or len(title) > 250:
        return None
    try:
        target = _school_url(urljoin(dashboard_url, href))
    except ValueError:
        return None
    if target is None or target.path != "/course/view.php" or target.fragment:
        return None
    match = _COURSE_QUERY.fullmatch(target.query)
    if match is None:
        return None
    course_id = match.group(1)
    progress = link.get("progress")
    if isinstance(progress, str) and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,4})?", progress):
        progress = float(progress)
    if type(progress) not in (int, float) or not math.isfinite(progress) or not 0 <= progress <= 100:
        progress = None
    return Course(course_id, title, f"{SCHOOL_ORIGIN}/course/view.php?id={course_id}", progress)


def _parse_snapshot(snapshot, dashboard_url: str) -> tuple[Course, ...] | None:
    if not isinstance(snapshot, dict) or snapshot.get("complete") is not True:
        return None
    links = snapshot.get("links")
    if not isinstance(links, list) or len(links) > MAX_COURSES:
        return None
    if not links:
        return () if snapshot.get("empty") is True else None
    courses = {}
    for link in links:
        course = _course(link, dashboard_url)
        if course is not None:
            courses.setdefault(course.course_id, course)
    return tuple(courses.values()) if courses else None


async def collect_courses(page, *, wait_seconds: float = 0.9) -> tuple[Course, ...] | None:
    """Return None when the dashboard is unavailable or its state is unknown."""
    if _school_url(page.url) is None:
        return None
    if _dashboard(page.url, include_landing=True):
        snapshot = await page.evaluate(_SNAPSHOT)
        if not _dashboard(page.url, include_landing=True):
            return None
        courses = _parse_snapshot(snapshot, page.url)
        if courses is not None:
            return courses
    if not _dashboard(page.url, include_landing=True):
        await page.goto(SCHOOL_ORIGIN + "/", wait_until="domcontentloaded", timeout=1500)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_seconds
    while _dashboard(page.url, include_landing=True):
        snapshot = await page.evaluate(_SNAPSHOT)
        if not _dashboard(page.url, include_landing=True):
            return None
        courses = _parse_snapshot(snapshot, page.url)
        if courses is not None or loop.time() >= deadline:
            return courses
        await asyncio.sleep(min(0.1, max(0, deadline - loop.time())))
    return None
