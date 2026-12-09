from datetime import UTC, datetime
import unittest

from server.inbbi_server.course_progress import project_progress


class CourseProgressTests(unittest.TestCase):
    def test_undated_overview_demo_is_excluded_but_unknown_coursework_is_retained(self):
        demo = {"id": "1", "courseId": "5", "kind": "lecture", "completion": "unknown",
                "title": "시범강의 소개 영상", "sectionLabel": "강의 개요", "dueAt": None}
        learning = {"status": "ready", "items": [demo,
            dict(demo, id="2", sectionLabel="5주차 [9월28일 - 10월04일]"),
            dict(demo, id="3", studyEndAt="2026-10-04T14:59:59Z", completion="incomplete"),
        ]}
        result = project_progress(learning=learning, now=datetime(2026, 10, 1, tzinfo=UTC))
        self.assertEqual(result["overall"]["lectures"], {
            "total": 2, "completed": 0, "pending": 1, "unknown": 1, "ratio": 0,
        })
        self.assertEqual(result["thisWeek"]["lectures"]["total"], 2)
        self.assertEqual(result["thisWeek"]["undated"]["lectures"], 0)

    def test_explicit_course_week_takes_precedence_over_study_end(self):
        learning = {"status": "ready", "items": [
            {"id": "5", "courseId": "1", "dueAt": None, "kind": "lecture", "completion": "completed",
             "sectionLabel": "15주차 [12월07일 - 12월13일]", "studyEndAt": "2026-12-20T14:59:59Z"},
        ]}
        week = project_progress(learning=learning, now=datetime(2026, 12, 9, tzinfo=UTC))["thisWeek"]
        self.assertEqual(week["lectures"]["ratio"], 1)
        self.assertEqual(week["byCourse"][0]["lectures"]["completed"], 1)

    def test_seoul_week_includes_started_boundary_and_excludes_next_week(self):
        def item(id, due, **state):
            return {"id": id, "courseId": "5", "dueAt": due, **state}

        assignments = {"status": "ready", "items": [
            item("1", "2026-12-06T15:00:00Z", submissionStatus="submitted"),
            item("2", "2026-12-13T15:00:00Z", submissionStatus="draft"),
            item("3", None, submissionStatus="unknown"),
        ]}
        lectures = {"status": "ready", "items": [
            item("1", "2026-12-10T04:00:00Z", kind="lecture", completion="incomplete"),
            item("2", "2026-12-10T04:00:00Z", kind="quiz", completion="completed"),
        ]}
        progress = project_progress(assignments, lectures, now=datetime(2026, 12, 9, tzinfo=UTC))
        self.assertEqual(progress["status"], "ready")
        self.assertEqual(progress["overall"]["assignments"], {
            "total": 3, "completed": 1, "pending": 1, "unknown": 1, "ratio": .5,
        })
        week = progress["thisWeek"]
        self.assertEqual((week["startDate"], week["endDateExclusive"]), ("2026-12-07", "2026-12-14"))
        self.assertEqual(week["combined"], {
            "total": 2, "completed": 1, "pending": 1, "unknown": 0, "ratio": .5,
        })
        self.assertEqual(week["undated"], {"assignments": 1, "lectures": 0})

    def test_missing_and_partial_data_do_not_report_zero_percent(self):
        self.assertEqual(project_progress()["status"], "not_collected")
        result = project_progress({"status": "ready", "items": []})
        self.assertEqual(result["status"], "partial")
        self.assertIsNone(result["thisWeek"]["combined"]["ratio"])
