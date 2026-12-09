"""Read-only calendar projection of dated, outstanding I-Class activities."""

from datetime import UTC, datetime


_COLLECTED = {"ready", "partial", "stale"}


def _instant(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is not None:
            return parsed.astimezone(UTC)
    except (ValueError, OverflowError):
        pass
    return None


def _format_instant(value):
    return value.isoformat().replace("+00:00", "Z")


def project_deadlines(assignments, learning):
    snapshots = (assignments, learning)
    statuses = tuple(snapshot["status"] for snapshot in snapshots)
    if "stale" in statuses:
        status = "stale"
    elif statuses == ("ready", "ready"):
        status = "ready"
    elif any(value in _COLLECTED for value in statuses):
        status = "partial"
    elif "unavailable" in statuses:
        status = "unavailable"
    else:
        status = "not_collected"

    dates = []
    deadlines = {}
    for source, snapshot in zip(("assignment", "learning"), snapshots, strict=True):
        if snapshot["status"] not in _COLLECTED:
            continue
        collected = _instant(snapshot["collectedAt"])
        if collected is not None:
            dates.append(collected)
        for item in snapshot["items"]:
            if source == "assignment":
                if item["submissionStatus"] == "submitted":
                    continue
                kind = "assignment"
            else:
                kind = item["kind"]
                if kind not in {"lecture", "quiz"} or item["completion"] == "completed":
                    continue
            due_at = _instant(item["dueAt"])
            if due_at is None:
                continue
            source_id, course_id = item["id"], item["courseId"]
            deadline_id = f"{source}:{course_id}:{source_id}"
            deadlines.setdefault(deadline_id, (due_at, {
                "id": deadline_id, "courseId": course_id, "sourceId": source_id,
                "kind": kind, "title": item["title"], "url": item["url"],
                "dueAt": _format_instant(due_at),
            }))

    ordered_keys = sorted(deadlines, key=lambda key: (deadlines[key][0], key))
    return {
        "status": status,
        "collectedAt": _format_instant(min(dates)) if dates else None,
        "items": [deadlines[key][1] for key in ordered_keys],
    }
