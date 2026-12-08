"""사용자별 I-Class 수강 목록 스냅샷을 보관하는 제한된 메모리 저장소."""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .iclass_courses import Course


@dataclass(frozen=True)
class _Snapshot:
    courses: tuple["Course", ...] | None
    collected_at: str | None
    stored_at: float
    failed: bool


def _empty(status):
    return {"status": status, "collectedAt": None, "items": []}


class CourseSnapshotStore:
    """프로세스별 최대 500명·사용자당 100과목. 15분 후 stale, 24시간 후 만료."""

    def __init__(self, *, clock=monotonic):
        self._clock = clock
        self._entries: OrderedDict[str, _Snapshot] = OrderedDict()
        self._lock = Lock()

    def _get_valid(self, user_id, now):
        previous = self._entries.get(user_id)
        if previous is not None and now - previous.stored_at >= 86_400:
            del self._entries[user_id]
            return None
        return previous

    def record(self, user_id: str, courses: tuple["Course", ...] | None):
        with self._lock:
            now = self._clock()
            previous = self._get_valid(user_id, now)
            if courses is not None and len(courses) <= 100:
                collected_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
                snapshot = _Snapshot(tuple(courses), collected_at, now, False)
            elif previous is not None and previous.courses is not None:
                snapshot = _Snapshot(previous.courses, previous.collected_at, previous.stored_at, True)
            else:
                snapshot = _Snapshot(None, None, now, True)
            self._entries[user_id] = snapshot
            self._entries.move_to_end(user_id)
            if len(self._entries) > 500:
                self._entries.popitem(last=False)

    def get(self, user_id: str):
        with self._lock:
            now = self._clock()
            snapshot = self._get_valid(user_id, now)
            if snapshot is None:
                return _empty("not_collected")
            self._entries.move_to_end(user_id)
        if snapshot.courses is None:
            return _empty("unavailable")
        return {
            "status": "stale" if snapshot.failed or now - snapshot.stored_at >= 900 else "ready",
            "collectedAt": snapshot.collected_at,
            "items": [
                {"id": course.course_id, "title": course.title, "url": course.url,
                 "progress": course.progress}
                for course in snapshot.courses
            ],
        }
