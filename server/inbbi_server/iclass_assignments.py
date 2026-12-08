"""같은 학교 세션에서 확인된 수강 강좌의 과제 목록만 읽는다."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
import re
from urllib.parse import urljoin

from .iclass_course_pages import collect_course_pages, trace
from .iclass_courses import SCHOOL_ORIGIN, Course, _school_url


_INDEX_PATH = "/mod/assign/index.php"
_DETAIL_PATH = "/mod/assign/view.php"
_ID = re.compile(r"[1-9][0-9]{0,17}")
_ZONED_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})")
_ICLASS_LOCAL_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}")
_KOREA_TIME = timezone(timedelta(hours=9))
_SUBMISSION_STATES = {
    "submitted": "submitted",
    "submitted for grading": "submitted",
    "제출 완료": "submitted",
    "채점을 위해 제출됨": "submitted",
    "draft": "draft",
    "draft (not submitted)": "draft",
    "임시 저장(미제출)": "draft",
    "no submission": "not_submitted",
    "not submitted": "not_submitted",
    "미제출": "not_submitted",
    "제출하지 않음": "not_submitted",
}


# Standard Moodle lists names, due dates, submissions and grades in one table.
# Grade cells and assignment detail content are outside the collection boundary.
_SNAPSHOT = r"""() => {
    const root = document.querySelector('#region-main, main, [role="main"]');
    const result = {recognized: false, empty: false, partial: false, rows: []};
    if (!root) return result;
    const visible = (el) => el && el.getClientRects().length &&
        !el.closest('[hidden], [aria-hidden="true"], .d-none');
    const normalized = (text) => text.trim().toLowerCase().replace(/\s+/g, ' ');
    const names = ['assignment', 'assignments', '과제', '과제명', '과제 이름'];
    const dues = ['due date', 'due date/time', '마감일', '제출 마감일', '제출 기한', '종료 일시'];
    const submissions = ['submission', 'submission status', '제출', '제출 현황', '제출 상태'];
    // HTML cell indices do not account for spans. Keep logical column positions
    // so a grouped header or a merged week cell cannot shift a grade into status.
    const layout = (rows) => {
        const grid = rows.map(() => []);
        rows.forEach((row, index) => {
            let column = 0;
            for (const cell of row.cells) {
                while (grid[index][column]) column++;
                const span = cell.rowSpan || rows.length - index;
                for (let down = index; down < Math.min(index + span, rows.length) &&
                    rows[down].parentElement === row.parentElement; down++) {
                    for (let across = column; across < column + cell.colSpan; across++) {
                        grid[down][across] = cell;
                    }
                }
                column += cell.colSpan;
            }
        });
        return grid;
    };
    const columns = (grid, labels) => {
        for (let index = grid.length - 1; index >= 0; index--) {
            const selected = new Map();
            grid[index].forEach((cell, column) => {
                if (labels.includes(normalized(cell.textContent))) {
                    const positions = selected.get(cell) || [];
                    positions.push(column);
                    selected.set(cell, positions);
                }
            });
            if (selected.size) return selected.size === 1 ? selected.values().next().value : [];
        }
        return [];
    };
    const tables = [];
    for (const table of root.querySelectorAll('table')) {
        if (!visible(table)) continue;
        const headers = table.tHead?.rows.length ? Array.from(table.tHead.rows) : [];
        if (!headers.length) {
            for (const row of table.rows) {
                if (!row.cells.length || Array.from(row.cells).some((cell) => cell.tagName !== 'TH')) break;
                headers.push(row);
            }
        }
        if (!headers.length && table.rows[0]) headers.push(table.rows[0]);
        const grid = layout(headers);
        const name = columns(grid, names);
        const due = columns(grid, dues);
        const status = columns(grid, submissions);
        if (name.length && (due.length || status.length)) {
            tables.push({ table, headers, name, due, status });
        }
    }
    if (tables.length > 1) return result;
    if (!tables.length) {
        const emptyLabels = ['there are no assignments', 'no assignments', '과제가 없습니다',
            '등록된 과제가 없습니다', '이 강좌에는 과제가 없습니다'];
        result.empty = Array.from(root.querySelectorAll('[role="alert"], .notification, .alert, p, div'))
            .some((el) => visible(el) && emptyLabels.includes(normalized(el.innerText).replace(/[.!]$/, '')));
        return result;
    }
    const {table, headers, name, due, status} = tables[0];
    result.recognized = true;
    result.partial = Array.from(root.querySelectorAll('a[rel="next"], a[rel="prev"], .pagination .page-item:not(.active):not(.disabled) a'))
        .some((el) => visible(el) && !el.closest('.disabled, [aria-disabled="true"]'));
    const rows = Array.from(table.rows).filter((row) => !headers.includes(row) && row.parentElement !== table.tFoot);
    const grid = layout(rows);
    const cellsAt = (cells, positions) => [...new Set(positions.map((index) => cells[index]).filter(Boolean))];
    for (let index = 0; index < rows.length; index++) {
        const row = rows[index];
        if (!visible(row) || row.closest('table') !== table) continue;
        if (row.cells.length === 1 && row.cells[0].colSpan > 1 && !row.querySelector('a[href]') &&
            (row.cells[0].tagName === 'TH' || !row.textContent.trim())) continue;
        const nameCells = cellsAt(grid[index], name);
        const links = nameCells.flatMap((cell) => Array.from(cell.querySelectorAll('a[href]')))
            .filter(visible);
        const link = links.length === 1 ? links[0] : null;
        if (!visible(link)) {
            result.partial = true;
            continue;
        }
        const dates = cellsAt(grid[index], due);
        const statuses = cellsAt(grid[index], status);
        // If one merged data cell supplies two fields, its meaning is ambiguous.
        const date = dates.length === 1 && !statuses.includes(dates[0]) && !nameCells.includes(dates[0])
            ? dates[0] : null;
        const submission = statuses.length === 1 && !dates.includes(statuses[0]) && !nameCells.includes(statuses[0])
            ? statuses[0] : null;
        const dated = date?.querySelector('time[datetime], [data-due-at], [data-timestamp]');
        const rawDue = dated?.getAttribute('datetime') || dated?.getAttribute('data-due-at') ||
            dated?.getAttribute('data-timestamp') || date?.getAttribute('data-due-at') ||
            date?.getAttribute('data-timestamp') || date?.textContent.trim() || '';
        result.rows.push({
            href: link.getAttribute('href').slice(0, 501),
            title: link.textContent.slice(0, 251),
            due: rawDue.slice(0, 65),
            submission: (submission?.textContent || '').slice(0, 101)
        });
    }
    return result;
}"""


@dataclass(frozen=True)
class Assignment:
    assignment_id: str
    course_id: str
    title: str
    url: str
    due_at: str | None = None
    submission_status: str = "unknown"


@dataclass(frozen=True)
class AssignmentBatch:
    items: tuple[Assignment, ...]
    partial: bool = False


def _due_at(value) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        if _ZONED_ISO.fullmatch(value):
            parsed = datetime.fromisoformat(value)
        elif _ICLASS_LOCAL_DATE.fullmatch(value):
            parsed = datetime.fromisoformat(value).replace(tzinfo=_KOREA_TIME)
        elif re.fullmatch(r"[0-9]{10}(?:[0-9]{3})?", value):
            scale = 1000 if len(value) == 13 else 1
            parsed = datetime.fromtimestamp(int(value) / scale, UTC)
        else:
            return None
        return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        return None


def _parse_assignment(row, course_id: str, index_url: str) -> Assignment | None:
    if not isinstance(row, dict):
        return None
    href, title = row.get("href"), row.get("title")
    if not isinstance(href, str) or not isinstance(title, str) or len(href) > 500:
        return None
    title = " ".join(title.split())
    if not title or len(title) > 250:
        return None
    try:
        target = _school_url(urljoin(index_url, href))
    except ValueError:
        return None
    if target is None or target.path != _DETAIL_PATH or target.fragment:
        return None
    if not target.query.startswith("id=") or not _ID.fullmatch(target.query[3:]):
        return None
    assignment_id = target.query[3:]
    submission = row.get("submission")
    status = " ".join(submission.split()).lower() if isinstance(submission, str) else ""
    return Assignment(
        assignment_id, course_id, title, f"{SCHOOL_ORIGIN}{_DETAIL_PATH}?id={assignment_id}",
        _due_at(row.get("due")), _SUBMISSION_STATES.get(status, "unknown"),
    )


def _parse_index(snapshot, course_id: str, index_url: str) -> AssignmentBatch | None:
    if not isinstance(snapshot, dict):
        return None
    if snapshot.get("recognized") is not True:
        return AssignmentBatch(()) if snapshot.get("empty") is True else None
    rows = snapshot.get("rows")
    if not isinstance(rows, list):
        return None
    items = {}
    partial = snapshot.get("partial") is not False
    for row in rows:
        assignment = _parse_assignment(row, course_id, index_url)
        if assignment is None:
            partial = True
            continue
        items.setdefault(assignment.assignment_id, assignment)
    # A recognized header alone can precede a pending script render. It is
    # insufficient evidence that the course has no assignments.
    return AssignmentBatch(tuple(items.values()), partial) if items else None


async def collect_assignments(page, courses: tuple[Course, ...]) -> AssignmentBatch | None:
    """Read verified courses using bounded shared navigation; failures are partial."""
    if _school_url(page.url) is None:
        return None
    if not courses:
        return AssignmentBatch(())
    verified = tuple(dict.fromkeys(course.course_id for course in courses if _ID.fullmatch(course.course_id)))
    partial = any(not _ID.fullmatch(course.course_id) for course in courses)
    targets = tuple(f"{SCHOOL_ORIGIN}{_INDEX_PATH}?id={course_id}" for course_id in verified)
    snapshots = await collect_course_pages(page, targets, _SNAPSHOT)
    items = []
    completed = False
    for index, (course_id, url, snapshot) in enumerate(zip(verified, targets, snapshots, strict=True), 1):
        batch = _parse_index(snapshot, course_id, url)
        if batch is None:
            trace.info("assignments course=%d parse=%s", index,
                       "document_unavailable" if snapshot is None else "unrecognized")
            partial = True
            continue
        trace.info("assignments course=%d parse=%s count=%d", index,
                   "partial" if batch.partial else "complete", len(batch.items))
        completed = True
        items.extend(batch.items)
        partial = partial or batch.partial
    return AssignmentBatch(tuple(items), partial) if completed else None
