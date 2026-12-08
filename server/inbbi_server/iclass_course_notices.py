"""Read announcement metadata from boards advertised by verified active courses."""

from dataclasses import dataclass
from datetime import date
import re
from urllib.parse import parse_qs, urljoin

from .iclass_course_pages import collect_course_pages
from .iclass_courses import SCHOOL_ORIGIN, _school_url


_BOARD_PATH = "/mod/ubboard/view.php"
_ARTICLE_PATH = "/mod/ubboard/article.php"
_ID = re.compile(r"[1-9][0-9]{0,17}")
_DATE = re.compile(r"(20[0-9]{2})[-.](\d{1,2})[-.](\d{1,2})")
_NOTICE_TITLES = {
    "공지", "공지 사항", "공지사항", "강좌 공지", "강좌공지", "강좌 공지사항",
    "강좌공지사항", "강의 공지", "강의공지", "강의 공지사항", "강의공지사항",
    "announcements", "course announcements",
}
_MAX_BOARD_PAGES = 50

# I-Class ubboard tables put the article title in the second column and the
# publication date in the fourth. The same layout is used by the public board.
_SNAPSHOT = r"""() => {
    const root = document.querySelector('#region-main, main[role="main"], [role="main"]');
    if (!root) return null;
    const visible = (node) => node?.getClientRects().length > 0 &&
        !node.closest('[hidden], [aria-hidden="true"], .d-none');
    const normalized = (value) => value.trim().toLowerCase().replace(/\s+/g, ' ');
    const postSelector = 'a[href*="/mod/ubboard/article.php"], a[href^="article.php?"]';
    const titleLabels = ['제목', 'title', 'subject'];
    const dateLabels = ['작성일', '등록일', '작성일자', '등록일자', '날짜', 'date'];
    const tables = [];
    const explicitEmpty = ['등록된 게시물이 없습니다', '등록된 게시글이 없습니다',
        '게시물이 없습니다', '게시글이 없습니다', 'no posts', 'there are no posts'];
    const empty = Array.from(root.querySelectorAll('td, p, .alert, .notification, [role="alert"]'))
        .some(node => visible(node) &&
            explicitEmpty.includes(normalized(node.innerText).replace(/[.!]$/, '')));
    const rows = [];
    for (const table of root.querySelectorAll('table')) {
        if (!visible(table)) continue;
        const first = table.tHead?.rows[0] ?? table.rows[0];
        const headers = Array.from(first?.cells ?? [], cell => normalized(cell.textContent));
        const title = headers.findIndex(label => titleLabels.includes(label));
        const posted = headers.findIndex(label => dateLabels.includes(label));
        if ((title >= 0 && posted >= 0) || table.querySelector(postSelector)) {
            tables.push({table, first, title: title >= 0 ? title : 1, posted: posted >= 0 ? posted : 3});
        }
    }
    if (tables.length > 1 || (!tables.length && !empty)) return null;
    let partial = false;
    if (tables.length) {
        const {table, first, title, posted} = tables[0];
        for (const row of table.rows) {
            if (row === first && row.querySelector('th')) continue;
            if (!visible(row) || row.closest('table') !== table || row.parentElement === table.tFoot) continue;
            const name = row.cells[title];
            const cell = row.cells[posted];
            const link = name?.querySelector(postSelector);
            if (!visible(link)) {
                if (!empty) partial = true;
                continue;
            }
            rows.push({
                href: (link.getAttribute('href') || '').slice(0, 501),
                title: link.textContent.slice(0, 301),
                date: (cell?.querySelector('time[datetime]')?.getAttribute('datetime') ??
                    cell?.innerText ?? '').slice(0, 41)
            });
        }
    }
    if (!rows.length && !empty) return null;
    const controls = Array.from(root.querySelectorAll(
        '.pagination a, .paging a, a[rel="next"]'
    )).filter(node => visible(node) &&
        !node.closest('.disabled, .active, [aria-disabled="true"], [aria-current="page"]'));
    const pages = controls.map(node => node.getAttribute('href') || '');
    return {rows, partial, pages};
}"""


@dataclass(frozen=True)
class CourseNotice:
    notice_id: str
    course_id: str
    title: str
    url: str
    published_on: str | None = None


@dataclass(frozen=True)
class CourseNoticeBatch:
    items: tuple[CourseNotice, ...]
    partial: bool = False


def _board_url(board_id, page=None):
    suffix = "" if page is None else f"&page={page}"
    return f"{SCHOOL_ORIGIN}{_BOARD_PATH}?id={board_id}{suffix}"


def _board_query(href, base, path):
    if not isinstance(href, str) or not href or len(href) > 500:
        return None
    try:
        target = _school_url(urljoin(base, href))
        if target is None or target.path != path or target.fragment:
            return None
        query = parse_qs(target.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
    except ValueError:
        return None
    if any(len(values) != 1 or not _ID.fullmatch(values[0]) for values in query.values()):
        return None
    return {key: values[0] for key, values in query.items()}


def _notice(row, base, board_id, course_id):
    if not isinstance(row, dict):
        return None
    query = _board_query(row.get("href"), base, _ARTICLE_PATH)
    if query is None or query.get("id") != board_id or query.keys() - {"id", "bwid", "page"}:
        return None
    article_id = query.get("bwid")
    title = row.get("title")
    if not article_id or not isinstance(title, str):
        return None
    title = " ".join(title.split())
    if not title or len(title) > 300:
        return None
    published_on = None
    date_text = row.get("date")
    match = _DATE.fullmatch(date_text.strip()) if isinstance(date_text, str) else None
    if match is not None:
        try:
            published_on = date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return CourseNotice(
        f"{board_id}:{article_id}", course_id, title,
        f"{SCHOOL_ORIGIN}{_ARTICLE_PATH}?id={board_id}&bwid={article_id}", published_on,
    )


async def collect_course_notices(page, courses, learning):
    """Use only positively identified announcement boards in the learning result."""
    if learning is None or _school_url(page.url) is None:
        return None
    course_ids = {course.course_id for course in courses}
    pending = {}
    partial = learning.partial
    for item in learning.items:
        if (item.course_id not in course_ids or item.kind != "course_notice"
                or " ".join(item.title.casefold().split()) not in _NOTICE_TITLES):
            continue
        query = _board_query(item.url, SCHOOL_ORIGIN, _BOARD_PATH)
        if query is None or query.keys() != {"id"} or query["id"] != item.item_id:
            partial = True
            continue
        pending.setdefault(_board_url(item.item_id), set()).add(item.course_id)
    if not pending:
        return CourseNoticeBatch((), partial)

    visited = set()
    attempts = {}
    notices = {}
    checked = 0
    while pending:
        batch, pending = pending, {}
        results = await collect_course_pages(page, tuple(batch), _SNAPSHOT)
        for (target, board_courses), snapshot in zip(batch.items(), results, strict=True):
            visited.add(target)
            if not isinstance(snapshot, dict) or not isinstance(snapshot.get("rows"), list):
                partial = True
                continue
            checked += 1
            partial |= snapshot.get("partial") is not False
            board_id = _board_query(target, SCHOOL_ORIGIN, _BOARD_PATH)["id"]
            for row in snapshot["rows"]:
                for course_id in sorted(board_courses):
                    notice = _notice(row, target, board_id, course_id)
                    if notice is None:
                        partial = True
                    else:
                        notices.setdefault((course_id, notice.notice_id), notice)
            pages = snapshot.get("pages")
            if not isinstance(pages, list):
                partial = True
                continue
            for link in pages:
                params = _board_query(link, target, _BOARD_PATH)
                if params is None or params.get("id") != board_id or params.keys() - {"id", "page"}:
                    partial = True
                    continue
                page_url = _board_url(board_id, params.get("page"))
                if page_url in visited or page_url in batch:
                    continue
                if page_url not in pending:
                    attempts[board_id] = attempts.get(board_id, 1) + 1
                    if attempts[board_id] > _MAX_BOARD_PAGES:
                        partial = True
                        continue
                pending.setdefault(page_url, set()).update(board_courses)
    return CourseNoticeBatch(tuple(notices.values()), partial) if checked else None
