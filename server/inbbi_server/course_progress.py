"""Progress projection over the user's collected I-Class activities."""

from datetime import date, datetime, timedelta, timezone
import re

from .course_deadlines import _instant


_SEOUL = timezone(timedelta(hours=9))
_EMPTY = {"status": "not_collected", "items": []}
_WEEK_LABEL = re.compile(r"\d{1,2}주차\s*\[\s*(\d{1,2})월\s*(\d{1,2})일\s*-\s*(\d{1,2})월\s*(\d{1,2})일\s*\]")


def _status(assignments, lectures):
    statuses = {assignments["status"], lectures["status"]}
    if "stale" in statuses:
        return "stale"
    if statuses == {"ready"}:
        return "ready"
    if statuses.intersection({"ready", "partial"}):
        return "partial"
    return "unavailable" if "unavailable" in statuses else "not_collected"


def _summary(states):
    completed = states.count("completed")
    pending = states.count("pending")
    known = completed + pending
    return {"total": len(states), "completed": completed, "pending": pending,
            "unknown": len(states) - known, "ratio": completed / known if known else None}


def _is_tracked_lecture(item):
    if item["kind"] != "lecture":
        return False
    return not (
        item.get("sectionLabel") == "강의 개요"
        and (item.get("title") or "").startswith("시범강의")
        and item["completion"] == "unknown"
        and not (item.get("dueAt") or item.get("studyEndAt"))
    )


def _lecture_in_week(item, monday, next_monday):
    label = _WEEK_LABEL.fullmatch(item.get("sectionLabel") or "")
    if label:
        start_month, start_day, end_month, end_day = map(int, label.groups())
        study_end = _instant(item.get("studyEndAt"))
        anchor = study_end.astimezone(_SEOUL).date() if study_end else monday
        dates = []
        for year in (anchor.year - 1, anchor.year, anchor.year + 1):
            try:
                start = date(year, start_month, start_day)
                end = date(year + (end_month < start_month), end_month, end_day)
            except ValueError:
                continue
            if 0 <= (end - start).days <= 7:
                dates.append((start, end))
        if dates:
            start, end = min(dates, key=lambda value: abs(value[1] - anchor))
            return start < next_monday and end >= monday
    due = _instant(item.get("dueAt")) or _instant(item.get("studyEndAt"))
    return monday <= due.astimezone(_SEOUL).date() < next_monday if due else None


def project_progress(assignments=_EMPTY, learning=_EMPTY, *, now=None, week_start=None):
    today = (now or datetime.now(_SEOUL)).astimezone(_SEOUL).date()
    monday = week_start if week_start is not None else today - timedelta(days=today.weekday())
    next_monday = monday + timedelta(days=7)
    overall, weekly, undated, courses = {}, {}, {}, {}
    for category, items, field, states in (
        ("assignments", assignments["items"], "submissionStatus", {
            "submitted": "completed", "not_submitted": "pending", "draft": "pending",
        }),
        ("lectures", (item for item in learning["items"] if _is_tracked_lecture(item)),
         "completion", {"completed": "completed", "incomplete": "pending"}),
    ):
        rows = {(item["courseId"], item["id"]): item for item in items}
        all_states, week_states = [], []
        undated[category] = 0
        for item in rows.values():
            state = states.get(item[field], "unknown")
            all_states.append(state)
            if category == "lectures":
                in_week = _lecture_in_week(item, monday, next_monday)
            else:
                due = _instant(item["dueAt"])
                in_week = monday <= due.astimezone(_SEOUL).date() < next_monday if due else None
            course = courses.setdefault(item["courseId"], {"assignments": [], "lectures": []})
            if in_week is None:
                undated[category] += 1
            elif in_week:
                week_states.append(state)
                course[category].append(state)
        overall[category] = _summary(all_states)
        weekly[category] = week_states
    return {
        "status": _status(assignments, learning),
        "sourceStatus": {"assignments": assignments["status"], "lectures": learning["status"]},
        "overall": overall,
        "thisWeek": {
            "startDate": monday.isoformat(), "endDateExclusive": next_monday.isoformat(),
            **{key: _summary(value) for key, value in weekly.items()},
            "combined": _summary(weekly["assignments"] + weekly["lectures"]),
            "undated": undated,
            "byCourse": [{"courseId": course_id, **{key: _summary(value) for key, value in counts.items()}}
                         for course_id, counts in sorted(courses.items())],
        },
    }
