import unittest

from server.inbbi_server.course_deadlines import project_deadlines


def snapshot(status="ready", items=(), collected_at="2026-12-08T12:00:00Z"):
    return {"status": status, "collectedAt": collected_at, "items": items}


def item(
    item_id="1", course_id="7", due_at="2026-12-08T23:30:00+09:00",
    kind="lecture", completion="unknown", submission="unknown",
):
    return {
        "id": item_id, "courseId": course_id, "dueAt": due_at, "kind": kind,
        "completion": completion, "submissionStatus": submission,
        "title": "테스트", "url": "https://learn.inha.ac.kr/",
    }


class CourseDeadlineTests(unittest.TestCase):
    def test_projects_only_known_dated_pending_work_in_time_order(self):
        assignments = snapshot(items=[
            item(),
            item("2", submission="submitted"),
            item("3", due_at=None),
            item("4", due_at="2026-12-08T12:00:00"),
            item("5", due_at="bad"),
        ])
        learning = snapshot(items=[
            item(due_at="2026-12-08T14:30:00Z"),
            item("3", kind="quiz", due_at="2026-12-07T03:03:00.000200Z"),
            item("4", kind="quiz", due_at="2026-12-07T03:03:00Z"),
            item("5", completion="completed"),
            item("6", kind="resource"),
            item("7", kind="course_notice"),
        ], collected_at="2026-12-08T20:00:00+09:00")
        result = project_deadlines(assignments, learning)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["collectedAt"], "2026-12-08T11:00:00Z")
        self.assertEqual([i["id"] for i in result["items"]],
                         ["learning:7:4", "learning:7:3", "assignment:7:1", "learning:7:1"])
        self.assertEqual(result["items"][2], {
            "id": "assignment:7:1", "courseId": "7", "sourceId": "1",
            "dueAt": "2026-12-08T14:30:00Z", "kind": "assignment",
            "title": "테스트", "url": "https://learn.inha.ac.kr/",
        })

    def test_deduplicates_and_does_not_use_uncollected_sources(self):
        repeated = item()
        result = project_deadlines(
            snapshot("partial", [repeated, repeated, item(course_id="8")]),
            snapshot("unavailable", [item("5")], None),
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual([i["id"] for i in result["items"]], ["assignment:7:1", "assignment:8:1"])

    def test_preserves_unavailable_pending_empty_and_stale_distinctions(self):
        pending = snapshot("not_collected", collected_at=None)
        unavailable = snapshot("unavailable", collected_at=None)
        ready = snapshot()
        stale = snapshot("stale")
        self.assertEqual(project_deadlines(pending, pending), {
            "status": "not_collected", "collectedAt": None, "items": [],
        })
        for left, right, expected in (
            (pending, unavailable, "unavailable"),
            (ready, pending, "partial"),
            (stale, ready, "stale"),
            (ready, ready, "ready"),
        ):
            self.assertEqual(project_deadlines(left, right)["status"], expected)
