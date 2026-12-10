"""SQLite 파일에서 I-Class 수집 결과와 세대 경계를 검증한다."""

from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import unittest

from sqlalchemy import create_engine

from server.inbbi_server.course_sync import build_manifest
from server.inbbi_server.database import snapshot_metadata
from server.inbbi_server.iclass_assignments import Assignment, AssignmentBatch
from server.inbbi_server.iclass_course_notices import CourseNotice, CourseNoticeBatch
from server.inbbi_server.iclass_courses import Course
from server.inbbi_server.iclass_learning import LearningBatch, LearningItem
from server.inbbi_server.learning_profile import LearningProfile
from server.inbbi_server.persistent_course_snapshots import PersistentCourseSnapshotStore


_ORIGIN = "https://learn.inha.ac.kr"
_COURSE = Course("1", "강좌", f"{_ORIGIN}/course/view.php?id=1")
_NEXT_COURSE = Course("2", "새 강좌", f"{_ORIGIN}/course/view.php?id=2")
_ASSIGNMENT = Assignment("2", "1", "과제", f"{_ORIGIN}/mod/assign/view.php?id=2", "2026-12-10T00:00:00Z")
_LECTURE = LearningItem("3", "1", "강의", f"{_ORIGIN}/mod/vod/view.php?id=3", "lecture", "completed")
_NOTICE = CourseNotice("4:6", "1", "공지", f"{_ORIGIN}/mod/ubboard/article.php?id=4&bwid=6", "2026-12-01")


class PersistentCourseSnapshotsTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.url = "sqlite:///" + (Path(temp.name) / "snapshots.db").as_posix()
        self.now = 100_000
        self.engine = self._new_engine()
        snapshot_metadata().create_all(self.engine)
        self.first = self._store(self.engine)

    def _new_engine(self):
        engine = create_engine(self.url, hide_parameters=True)
        self.addCleanup(engine.dispose)
        return engine

    def _store(self, engine):
        return PersistentCourseSnapshotStore(engine, clock=lambda: self.now)

    def test_restores_collections_from_a_new_engine_and_preserves_user_scope(self):
        generation = self.first.record(
            "user-a", (_COURSE,), profile=LearningProfile("테스트", "컴퓨터공학과", 3),
            coursework_pending=True,
        )
        self.first.complete_coursework(
            "user-a", generation, assignments=AssignmentBatch((_ASSIGNMENT,)),
            learning=LearningBatch((_LECTURE,)), course_notices=CourseNoticeBatch((_NOTICE,)),
        )
        before = build_manifest(self.first, "user-a")
        self.engine.dispose()
        reopened = self._store(self._new_engine())
        self.assertEqual(build_manifest(reopened, "user-a"), before)
        self.assertEqual(reopened.get("user-a")["items"][0]["progress"], 100)
        self.assertEqual(reopened.get_assignments("user-a")["items"][0]["title"], "과제")
        self.assertEqual(reopened.get_learning_items("user-a")["items"][0]["completion"], "completed")
        self.assertEqual(reopened.get_course_notices("user-a")["items"][0]["publishedOn"], "2026-12-01")
        self.assertEqual(reopened.get_course_deadlines("user-a")["items"][0]["id"], "assignment:1:2")
        profile = reopened.get_profile("user-a")
        self.assertEqual(profile["displayName"], "테스트")
        self.assertEqual(profile["department"], "컴퓨터공학과")
        self.assertEqual(profile["grade"], 3)
        self.assertIsNone(reopened.get_profile("user-b")["department"])
        self.assertEqual(reopened.get_assignments("user-b")["status"], "not_collected")

    def test_deferred_collection_only_invalidates_affected_content_revisions(self):
        generation = self.first.record("user-a", (_COURSE,), coursework_pending=True)
        before = build_manifest(self.first, "user-a")["resources"]
        self.first.complete_coursework(
            "user-a", generation, assignments=AssignmentBatch((_ASSIGNMENT,)),
            learning=LearningBatch((_LECTURE,)), course_notices=CourseNoticeBatch((_NOTICE,)),
        )
        reopened = self._store(self._new_engine())
        after = build_manifest(reopened, "user-a")["resources"]
        changed = {key for key in before if before[key]["revision"] != after[key]["revision"]}
        self.assertEqual(changed, {
            "courses", "assignments", "learning-items", "course-notices", "course-deadlines", "course-progress",
        })

    def test_delayed_and_replayed_publications_cannot_replace_latest_membership(self):
        old = self.first.record("user-a", (_COURSE,), coursework_pending=True)
        other = self._store(self._new_engine())
        latest = other.record("user-a", (_NEXT_COURSE,), coursework_pending=True)
        self.first.complete_coursework(
            "user-a", old, assignments=AssignmentBatch((_ASSIGNMENT,)), learning=None,
        )
        self.assertEqual(other.get_assignments("user-a")["status"], "not_collected")
        right = Assignment("2", "2", "새 강좌 과제", _ASSIGNMENT.url)
        self.first.complete_coursework(
            "user-a", latest, assignments=AssignmentBatch((_ASSIGNMENT, right)), learning=None,
        )
        other.complete_coursework("user-a", latest, assignments=AssignmentBatch(()), learning=None)
        self.assertEqual(other.get("user-a")["items"][0]["id"], "2")
        assignments = other.get_assignments("user-a")
        self.assertEqual(assignments["status"], "partial")
        self.assertEqual([item["courseId"] for item in assignments["items"]], ["2"])

    def test_persisted_wall_clock_expiration_and_cleanup(self):
        self.first.record("user-a", (_COURSE,))
        self.now += 900
        reopened = self._store(self._new_engine())
        self.assertEqual(reopened.get("user-a")["status"], "stale")
        self.now += 86400 - 900
        self.assertEqual(reopened.get("user-a")["status"], "not_collected")
        self.assertEqual(reopened.cleanup_expired(), 1)
        self.assertEqual(self.first.cleanup_expired(), 0)

    def test_interrupted_collection_retains_only_previous_results_for_current_membership(self):
        self.first.record("user-a", (_COURSE, _NEXT_COURSE), assignments=AssignmentBatch((_ASSIGNMENT,)))
        interrupted = self.first.record("user-a", (_NEXT_COURSE,), coursework_pending=True)
        reopened = self._store(self._new_engine())
        assignments = reopened.get_assignments("user-a")
        self.assertEqual(assignments["status"], "stale")
        self.assertEqual(assignments["items"], [])
        retry = reopened.record("user-a", (_NEXT_COURSE,), coursework_pending=True)
        self.assertNotEqual(retry, interrupted)
        self.first.complete_coursework("user-a", interrupted, assignments=AssignmentBatch(()), learning=None)
        self.assertEqual(reopened.get_assignments("user-a")["status"], "stale")
        reopened.complete_coursework("user-a", retry, assignments=AssignmentBatch(()), learning=LearningBatch(()))
        self.assertEqual(reopened.get_course_deadlines("user-a")["status"], "ready")

    def test_simultaneous_same_user_records_accept_only_one_generation(self):
        other = self._store(self._new_engine())
        barrier = Barrier(2)

        def start(store, course):
            barrier.wait(timeout=5)
            return store.record("user-a", (course,), coursework_pending=True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = (pool.submit(start, self.first, _COURSE), pool.submit(start, other, _NEXT_COURSE))
            generations = tuple(job.result(timeout=10) for job in jobs)
        self.assertNotEqual(*generations)
        self.first.complete_coursework(
            "user-a", generations[0], assignments=AssignmentBatch((_ASSIGNMENT,)), learning=None,
        )
        right = Assignment("2", "2", "새 강좌 과제", _ASSIGNMENT.url)
        other.complete_coursework(
            "user-a", generations[1], assignments=AssignmentBatch((right,)), learning=None,
        )
        course_id = self.first.get("user-a")["items"][0]["id"]
        assignments = self.first.get_assignments("user-a")
        self.assertEqual(assignments["status"], "ready")
        self.assertEqual([item["courseId"] for item in assignments["items"]], [course_id])
