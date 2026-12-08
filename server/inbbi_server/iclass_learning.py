"""Read visible activity metadata without visiting activities."""

from dataclasses import dataclass
from datetime import UTC, datetime
import re
from urllib.parse import urljoin

from .iclass_course_pages import collect_course_pages, trace
from .iclass_courses import SCHOOL_ORIGIN, Course, _school_url


_ID = re.compile(r"[1-9][0-9]{0,17}")
_MODULE_QUERY = re.compile(r"id=([1-9][0-9]{0,17})")
_ISO_DUE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)")
_KINDS = {
    "lesson": "lecture",
    "vod": "lecture",
    "video": "lecture",
    "ubvideo": "lecture",
    "quiz": "quiz",
    "resource": "resource",
    "page": "resource",
    "folder": "resource",
    "book": "resource",
    "url": "resource",
    "imscp": "resource",
    "ubboard": "course_notice",
    "ubfile": "resource",
    "econtents": "resource",
}
_NOTICE_TITLES = {"announcements", "news forum", "공지", "공지사항", "강좌 공지", "강좌 공지사항"}
_SECTION_LABEL_MAX = 160

# Moodle course sections expose module rows; navigation and sidebars may
# contain links with the very same module URLs.
_SNAPSHOT = r"""() => {
    const visible = (node) => node.getClientRects().length > 0 &&
        !node.closest('[hidden], [aria-hidden="true"], .d-none');
    const main = document.querySelector('#region-main, main[role="main"], main');
    if (!main) return null;
    const sections = Array.from(main.querySelectorAll(
        '.course-content [data-for="section"], .course-content .section, ' +
        '.course-content .course-section, [data-region="course-content"] [data-for="section"]'
    )).filter(visible);
    const sectionsWithList = sections.filter((section) => section.querySelector(
        'ul.section, ul[data-for="cmlist"], .section-activity-list, [data-region="activity-list"]'
    ));
    const rows = new Set();
    let partial = false;
    for (const section of sectionsWithList) {
        for (const row of section.querySelectorAll('li.activity, [data-for="cmitem"]')) {
            if (row.matches('.modtype_label')) continue;
            const parentRow = row.parentElement?.closest('li.activity, [data-for="cmitem"]');
            if (parentRow && section.contains(parentRow)) continue;
            if (visible(row)) rows.add(row);
            else partial = true;
        }
    }
    if (!sectionsWithList.length) {
        return main.querySelector('[data-region="no-activities"]') &&
            visible(main.querySelector('[data-region="no-activities"]')) ?
            {items: [], partial: false} : null;
    }
    const entries = [];
    for (const row of rows) {
        const section = row.closest('[data-for="section"], li.section, .course-section, .section.main');
        const sectionName = section ? Array.from(section.querySelectorAll(
            '.sectionname, [data-for="section_title"]'
        )).find((name) => visible(name) && name.closest(
            '[data-for="section"], li.section, .course-section, .section.main'
        ) === section) : null;
        const link = Array.from(row.querySelectorAll(
            '.activityinstance a[href], .activityname a[href], a.aalink[href], ' +
            '[data-region="activity-name"] a[href]'
        )).find(visible);
        if (!link) {
            partial = true;
            continue;
        }
        const title = link.querySelector('.instancename')?.cloneNode(true);
        title?.querySelectorAll('.accesshide, .sr-only, .visually-hidden').forEach((node) => node.remove());
        const completion = row.querySelector(
            '[data-completion-state], [data-completionstate]'
        );
        const completionIcon = row.querySelector('.autocompletion img, .manualcompletion img')?.getAttribute('src');
        const due = row.matches('[data-due-at], [data-due-timestamp]') ? row : row.querySelector(
            '[data-due-at], [data-due-timestamp], time[data-purpose="due"], time[data-type="due"]'
        );
        entries.push({
            href: (link.getAttribute('href') || '').slice(0, 501),
            title: (title?.textContent || link.textContent || '').slice(0, 251),
            sectionLabel: sectionName?.textContent.slice(0, 161),
            forumType: row.getAttribute('data-forum-type'),
            completion: row.getAttribute('data-completion-state') ||
                row.getAttribute('data-completionstate') ||
                completion?.getAttribute('data-completion-state') ||
                completion?.getAttribute('data-completionstate') ||
                (completionIcon?.match(/\/completion-(?:auto|manual)-(y|n|pass|fail)(?:[./?]|$)/)?.[1]),
            due: due?.getAttribute('data-due-at') || due?.getAttribute('datetime') ||
                due?.getAttribute('data-due-timestamp')
        });
    }
    return {items: entries, partial};
}"""


@dataclass(frozen=True)
class LearningItem:
    item_id: str
    course_id: str
    title: str
    url: str
    kind: str
    completion: str = "unknown"
    due_at: str | None = None
    section_label: str | None = None


@dataclass(frozen=True)
class LearningBatch:
    items: tuple[LearningItem, ...]
    partial: bool = False


def _completion(value) -> str:
    if value in ("1", "2", "3", "completed", "complete", "y", "pass", "fail"):
        return "completed"
    if value in ("0", "incomplete", "n"):
        return "incomplete"
    return "unknown"


def _due_at(value) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"[1-9][0-9]{9}", value):
            date = datetime.fromtimestamp(int(value), UTC)
        elif re.fullmatch(r"[1-9][0-9]{12}", value):
            date = datetime.fromtimestamp(int(value) / 1000, UTC)
        elif _ISO_DUE.fullmatch(value):
            date = datetime.fromisoformat(value).astimezone(UTC)
        else:
            return None
        return date.isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        return None


def _item(entry, course_id: str, course_url: str) -> tuple[LearningItem | None, bool]:
    if not isinstance(entry, dict):
        return None, True
    href, title = entry.get("href"), entry.get("title")
    if not isinstance(href, str) or not isinstance(title, str) or len(href) > 500:
        return None, True
    title = " ".join(title.split())
    if not title or len(title) > 250:
        return None, True
    try:
        url = _school_url(urljoin(course_url, href))
    except ValueError:
        return None, True
    if url is None:
        return None, False
    path = re.fullmatch(r"/mod/([a-z]+)/(view|index)\.php", url.path)
    item = _MODULE_QUERY.fullmatch(url.query)
    if path is None or item is None or url.fragment:
        return None, True
    module, operation = path.groups()
    if module == "assign" and operation == "view":
        return None, False  # Assignments are collected separately.
    if module == "forum" and operation == "view" and (
        entry.get("forumType") == "news" or title.casefold() in _NOTICE_TITLES
    ):
        kind = "course_notice"
    elif module == "forum" and operation == "view" and entry.get("forumType"):
        return None, False
    elif operation == "view":
        kind = _KINDS.get(module)
    else:
        kind = None
    if kind is None:
        return None, True
    raw_section = entry.get("sectionLabel")
    section_label = " ".join(raw_section.split()) if isinstance(raw_section, str) else ""
    return LearningItem(
        item.group(1), course_id, title,
        f"{SCHOOL_ORIGIN}{url.path}?{url.query}",
        kind, _completion(entry.get("completion")), _due_at(entry.get("due")),
        section_label if 0 < len(section_label) <= _SECTION_LABEL_MAX else None,
    ), False


async def collect_learning(page, courses: tuple[Course, ...]) -> LearningBatch | None:
    if _school_url(page.url) is None:
        return None
    if not courses:
        return LearningBatch(())

    course_ids = tuple(dict.fromkeys(
        course.course_id for course in courses
        if isinstance(course.course_id, str) and _ID.fullmatch(course.course_id)
    ))
    if not course_ids:
        return None
    targets = tuple(f"{SCHOOL_ORIGIN}/course/view.php?id={course_id}" for course_id in course_ids)
    documents = await collect_course_pages(page, targets, _SNAPSHOT)

    items = {}
    checked = 0
    partial = False
    for index, (course_id, target, raw) in enumerate(zip(course_ids, targets, documents, strict=True), 1):
        if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
            trace.info("learning course=%d parse=unrecognized_or_unavailable", index)
            continue
        checked += 1
        unknown_entries = 0
        incomplete_rows = raw.get("partial") is not False
        for entry in raw["items"]:
            item, unknown = _item(entry, course_id, target)
            unknown_entries += unknown
            if item is not None:
                items.setdefault((item.course_id, item.item_id), item)
        partial |= incomplete_rows or unknown_entries > 0
        trace.info("learning course=%d rows=%d incomplete_rows=%s unknown_entries=%d",
                   index, len(raw["items"]), incomplete_rows, unknown_entries)
    covered = set(course_ids)
    partial |= checked != len(course_ids) or any(
        not isinstance(course.course_id, str) or course.course_id not in covered for course in courses
    )
    return LearningBatch(tuple(items.values()), partial) if checked else None
