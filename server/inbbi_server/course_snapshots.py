"""사용자별 I-Class 수강 목록과 학습 결과를 보관하는 메모리 저장소."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from threading import RLock
from time import monotonic
from typing import TYPE_CHECKING, Generic, TypeVar

from .course_deadlines import project_deadlines
from .course_progress import project_progress
from .learning_profile import LearningProfile

if TYPE_CHECKING:
    from .iclass_assignments import Assignment, AssignmentBatch
    from .iclass_courses import Course
    from .iclass_course_notices import CourseNotice, CourseNoticeBatch
    from .iclass_learning import LearningBatch, LearningItem


_Item = TypeVar("_Item")
_MAX_USERS = 500
_MAX_COURSES = 100
_STALE_AFTER = 900
_EXPIRE_AFTER = 86_400


@dataclass(frozen=True)
class _Snapshot(Generic[_Item]):
    items: tuple[_Item, ...] | None
    collected_at: str | None
    stored_at: float
    failed: bool = False
    partial: bool = False


def _empty(status):
    return {"status": status, "collectedAt": None, "items": []}


def _record(items, previous, now, *, partial=False):
    if items is not None:
        collected_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        return _Snapshot(tuple(items), collected_at, now, partial=partial)
    if previous is not None and previous.items is not None:
        return replace(previous, failed=True)
    return _Snapshot(None, None, now, failed=True)


class CourseSnapshotStore:
    """프로세스 메모리에 수강·과제·학습 항목별로 최대 500명을 보관한다."""

    def __init__(self, *, clock=monotonic):
        self._clock = clock
        self._entries: OrderedDict[str, _Snapshot[Course]] = OrderedDict()
        self._assignments: OrderedDict[str, _Snapshot[Assignment]] = OrderedDict()
        self._learning: OrderedDict[str, _Snapshot[LearningItem]] = OrderedDict()
        self._course_notices: OrderedDict[str, _Snapshot[CourseNotice]] = OrderedDict()
        self._profiles: OrderedDict[str, _Snapshot[LearningProfile]] = OrderedDict()
        self._lock = RLock()

    @staticmethod
    def _get_valid(entries, user_id, now):
        previous = entries.get(user_id)
        if previous is not None and now - previous.stored_at >= _EXPIRE_AFTER:
            del entries[user_id]
            return None
        return previous

    @staticmethod
    def _put(entries, user_id, snapshot):
        entries[user_id] = snapshot
        entries.move_to_end(user_id)
        if len(entries) > _MAX_USERS:
            entries.popitem(last=False)

    def record(
        self, user_id: str, courses: tuple[Course, ...] | None, *,
        assignments: AssignmentBatch | None = None,
        learning: LearningBatch | None = None,
        course_notices: CourseNoticeBatch | None = None,
        display_name: str | None = None,
        profile: LearningProfile | None = None,
        coursework_pending: bool = False,
    ):
        with self._lock:
            now = self._clock()
            if courses is not None and len(courses) > _MAX_COURSES:
                courses = None
            previous = self._get_valid(self._entries, user_id, now)
            recorded = _record(courses, previous, now)
            self._put(self._entries, user_id, recorded)
            course_ids = None if courses is None else {course.course_id for course in courses}
            self._record_scoped_items(self._assignments, user_id, course_ids, assignments, now, pending=coursework_pending)
            self._record_scoped_items(self._learning, user_id, course_ids, learning, now, pending=coursework_pending)
            self._record_scoped_items(self._course_notices, user_id, course_ids, course_notices, now,
                                      pending=coursework_pending)
            previous = self._get_valid(self._profiles, user_id, now)
            if profile is None and display_name:
                profile = LearningProfile(display_name=display_name)
            self._put(self._profiles, user_id,
                      _record((profile,) if profile else None, previous, now))
            return recorded

    def complete_coursework(self, user_id, recorded, *, assignments, learning, course_notices=None):
        with self._lock:
            now = self._clock()
            if self._get_valid(self._entries, user_id, now) is not recorded or recorded.items is None:
                return
            course_ids = {course.course_id for course in recorded.items}
            self._record_scoped_items(self._assignments, user_id, course_ids, assignments, now)
            self._record_scoped_items(self._learning, user_id, course_ids, learning, now)
            self._record_scoped_items(self._course_notices, user_id, course_ids, course_notices, now)
            self._update_course_progress(user_id, recorded, course_ids, learning)

    def _update_course_progress(self, user_id, recorded, course_ids, learning):
        if learning is None or learning.partial or any(item.course_id not in course_ids for item in learning.items):
            return
        lectures = {}
        for item in learning.items:
            if item.kind == "lecture":
                lectures.setdefault(item.course_id, []).append(item.completion)
        updated = []
        for course in recorded.items:
            states = lectures.get(course.course_id, [])
            if (course.progress is None and states
                    and all(state in {"completed", "incomplete"} for state in states)):
                course = replace(course, progress=100 * states.count("completed") / len(states))
            updated.append(course)
        self._put(self._entries, user_id, replace(recorded, items=tuple(updated)))

    def _record_scoped_items(self, entries, user_id, course_ids, batch, now, *, pending=False):
        previous = self._get_valid(entries, user_id, now)
        if pending and (previous is None or previous.items is None):
            entries.pop(user_id, None)
            return
        items = None
        partial = False
        if course_ids is not None:
            if previous is not None and previous.items is not None:
                previous = replace(previous, items=tuple(
                    item for item in previous.items if item.course_id in course_ids
                ))
            if batch is not None:
                items = tuple(item for item in batch.items if item.course_id in course_ids)
                partial = batch.partial or len(items) != len(batch.items)
        self._put(entries, user_id, _record(items, previous, now, partial=partial))

    def _get(self, entries, user_id, serialize):
        with self._lock:
            now = self._clock()
            snapshot = self._get_valid(entries, user_id, now)
            if snapshot is None:
                return _empty("not_collected")
            entries.move_to_end(user_id)
        if snapshot.items is None:
            return _empty("unavailable")
        status = "partial" if snapshot.partial else "ready"
        if snapshot.failed or now - snapshot.stored_at >= _STALE_AFTER:
            status = "stale"
        return {
            "status": status,
            "collectedAt": snapshot.collected_at,
            "items": [serialize(item) for item in snapshot.items],
        }

    def get(self, user_id: str):
        return self._get(self._entries, user_id, lambda course: {
            "id": course.course_id, "title": course.title, "url": course.url,
            "progress": course.progress,
        })

    def get_assignments(self, user_id: str):
        return self._get(self._assignments, user_id, lambda assignment: {
            "id": assignment.assignment_id, "courseId": assignment.course_id,
            "title": assignment.title, "url": assignment.url,
            "dueAt": assignment.due_at, "submissionStatus": assignment.submission_status,
        })

    def get_learning_items(self, user_id: str):
        return self._get(self._learning, user_id, lambda item: {
            "id": item.item_id, "courseId": item.course_id, "title": item.title,
            "url": item.url, "kind": item.kind, "completion": item.completion,
            "dueAt": item.due_at, "sectionLabel": item.section_label,
            **({"studyEndAt": item.study_end_at} if item.study_end_at else {}),
        })

    def get_course_notices(self, user_id: str):
        return self._get(self._course_notices, user_id, lambda item: {
            "id": item.notice_id, "courseId": item.course_id, "title": item.title,
            "url": item.url, "publishedOn": item.published_on,
        })

    def get_course_deadlines(self, user_id: str):
        with self._lock:
            assignments = self.get_assignments(user_id)
            learning = self.get_learning_items(user_id)
        return project_deadlines(assignments, learning)

    def get_course_progress(self, user_id: str, *, week_start=None):
        with self._lock:
            return project_progress(self.get_assignments(user_id), self.get_learning_items(user_id),
                                    week_start=week_start)

    def get_sync_resources(self, user_id: str, *, week_start=None):
        with self._lock:
            assignments = self.get_assignments(user_id)
            learning = self.get_learning_items(user_id)
            return {
                "courses": self.get(user_id),
                "assignments": assignments,
                "learning-items": learning,
                "learning-profile": self.get_profile(user_id),
                "course-notices": self.get_course_notices(user_id),
                "course-deadlines": project_deadlines(assignments, learning),
                "course-progress": project_progress(assignments, learning, week_start=week_start),
            }

    def get_profile(self, user_id: str):
        profile = self._get(self._profiles, user_id, lambda item: item)
        item = next(iter(profile["items"]), LearningProfile())
        return {"status": profile["status"], "collectedAt": profile["collectedAt"],
                "displayName": item.display_name, "department": item.department,
                "grade": item.grade}
