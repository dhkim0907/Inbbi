import unittest
from unittest.mock import AsyncMock, patch

from server.inbbi_server.iclass_courses import Course
from server.inbbi_server.iclass_learning import LearningBatch, LearningItem, collect_learning


ORIGIN = "https://learn.inha.ac.kr"
COLLECT = "server.inbbi_server.iclass_learning.collect_course_pages"


def course(course_id):
    return Course(course_id, "Course", f"{ORIGIN}/course/view.php?id={course_id}")


def snapshot(items=(), partial=False):
    return {"items": list(items), "partial": partial}


class FakePage:
    def __init__(self, url=ORIGIN + "/my/"):
        self.url = url


class LearningCollectorTests(unittest.IsolatedAsyncioTestCase):
    async def test_attendance_is_matched_only_inside_its_course_and_week(self):
        video = {"href": "/mod/vod/view.php?id=11", "title": "강의",
                 "sectionLabel": "15주차 [12월07일 - 12월13일]",
                 "studyWindow": "2026-12-07 00:00:00 ~ 2026-12-20 23:59:59"}
        documents = tuple(dict(snapshot([video]), attendance=f"/report/ubcompletion/progress.php?id={key}")
                          for key in ("1", "2"))
        reports = ([{"week": "15", "title": "강의", "state": "O"}],
                   [{"week": "15", "title": "강의", "state": "X"}])
        with patch(COLLECT, new=AsyncMock(side_effect=[documents, reports])) as collect:
            result = await collect_learning(FakePage(), (course("1"), course("2")))
        self.assertEqual(tuple(collect.await_args.args[1]), tuple(
            f"{ORIGIN}/report/ubcompletion/user_progress_a.php?id={key}" for key in ("1", "2")
        ))
        self.assertEqual([(item.course_id, item.completion) for item in result.items],
                         [("1", "completed"), ("2", "incomplete")])
        self.assertEqual(result.items[0].study_end_at, "2026-12-20T14:59:59Z")
        self.assertIsNone(result.items[0].due_at)

    async def test_classifies_only_trusted_links_and_returns_confirmed_metadata(self):
        page = FakePage()
        documents = (snapshot([
            {"href": "/mod/vod/view.php?id=11", "title": " 강의   1 ", "completion": "1"},
            {"href": "/mod/vod/view.php?id=11", "title": "Duplicate"},
            {"href": "/mod/quiz/view.php?id=12", "title": "퀴즈", "completion": "0",
             "due": "2026-12-08T17:00:00+09:00"},
            {"href": "/mod/forum/view.php?id=13", "title": "공지사항"},
            {"href": "/mod/forum/view.php?id=14", "title": "자유 토론", "forumType": "general"},
            {"href": "/mod/resource/view.php?id=15", "title": "자료", "due": "12/08/26"},
            {"href": "/mod/assign/view.php?id=16", "title": "과제"},
            {"href": "//outside.test/mod/vod/view.php?id=17", "title": "외부"},
            {"href": "/mod/quiz/view.php?id=18&action=start", "title": "액션"},
        ]),)
        with patch(COLLECT, new=AsyncMock(return_value=documents)) as read:
            result = await collect_learning(page, (course("23"),))
        self.assertEqual(result, LearningBatch((
            LearningItem("11", "23", "강의 1", f"{ORIGIN}/mod/vod/view.php?id=11", "lecture", "completed"),
            LearningItem("12", "23", "퀴즈", f"{ORIGIN}/mod/quiz/view.php?id=12", "quiz", "incomplete",
                         "2026-12-08T08:00:00Z"),
            LearningItem("13", "23", "공지사항", f"{ORIGIN}/mod/forum/view.php?id=13", "course_notice"),
            LearningItem("15", "23", "자료", f"{ORIGIN}/mod/resource/view.php?id=15", "resource"),
        ), partial=True))
        self.assertEqual(read.await_args.args[:2], (page, (course("23").url,)))

    async def test_keeps_explicit_empty_and_distinguishes_unavailable(self):
        page = FakePage()
        with patch(COLLECT, new=AsyncMock(side_effect=[(snapshot(), None), (None,)])) as read:
            self.assertEqual(await collect_learning(page, ()), LearningBatch(()))
            read.assert_not_awaited()
            self.assertEqual(await collect_learning(page, (course("1"), course("2"))),
                             LearningBatch((), partial=True))
            self.assertIsNone(await collect_learning(page, (course("1"),)))

    async def test_includes_content_resources_and_explicit_section_metadata(self):
        entries = [
            {"href": "/mod/econtents/view.php?id=31", "title": "전자 자료", "sectionLabel": "  2주차\n학습 "},
            {"href": "/mod/book/view.php?id=32", "title": "교재", "sectionLabel": "X" * 161},
            {"href": "/mod/ubboard/view.php?id=33", "title": "강좌 공지"},
            {"href": "/mod/quiz/view.php?id=34", "title": "퀴즈", "completion": "fail",
             "due": "1767225600000"},
        ]
        with patch(COLLECT, new=AsyncMock(return_value=(snapshot(entries),))):
            result = await collect_learning(FakePage(), (course("1"),))
        self.assertEqual(result, LearningBatch((
            LearningItem("31", "1", "전자 자료", f"{ORIGIN}/mod/econtents/view.php?id=31", "resource",
                         section_label="2주차 학습"),
            LearningItem("32", "1", "교재", f"{ORIGIN}/mod/book/view.php?id=32", "resource"),
            LearningItem("33", "1", "강좌 공지", f"{ORIGIN}/mod/ubboard/view.php?id=33", "course_notice"),
            LearningItem("34", "1", "퀴즈", f"{ORIGIN}/mod/quiz/view.php?id=34", "quiz", "completed",
                         "2026-01-01T00:00:00Z"),
        )))

    async def test_includes_all_verified_courses_beyond_four_and_preserves_order(self):
        courses = tuple(course(str(index)) for index in range(1, 9))
        documents = tuple(
            snapshot([{"href": f"/mod/vod/view.php?id={100 + index}", "title": "Video"}])
            for index in range(1, 9)
        )
        with patch(COLLECT, new=AsyncMock(return_value=documents)) as read:
            result = await collect_learning(FakePage(), courses)
        self.assertIsNotNone(result)
        self.assertFalse(result.partial)
        self.assertEqual([item.course_id for item in result.items], [str(index) for index in range(1, 9)])
        self.assertEqual(read.await_args.args[1], tuple(value.url for value in courses))

    async def test_uses_canonical_urls_only_and_does_not_repeat_duplicates(self):
        courses = (
            course("1"), course("bad"), course("2"), course("1"),
            Course("3", "Course", "https://outside.test/course/view.php?id=3"),
        )
        with patch(COLLECT, new=AsyncMock(return_value=(snapshot(),) * 3)) as read:
            result = await collect_learning(FakePage(), courses)
        self.assertEqual(result, LearningBatch((), partial=True))
        self.assertEqual(read.await_args.args[1], tuple(course(i).url for i in ("1", "2", "3")))

    async def test_rejects_unauthenticated_origin_before_opening_tabs(self):
        with patch(COLLECT, new=AsyncMock()) as read:
            result = await collect_learning(FakePage(url="https://outside.test/"), (course("1"),))
        self.assertIsNone(result)
        read.assert_not_awaited()

    async def test_preserves_more_than_one_hundred_activities_in_one_course(self):
        entries = [
            {"href": f"/mod/vod/view.php?id={index}", "title": f"Video {index}"}
            for index in range(1, 126)
        ]
        with patch(COLLECT, new=AsyncMock(return_value=(snapshot(entries),))):
            result = await collect_learning(FakePage(), (course("4"),))
        self.assertEqual(len(result.items), 125)
        self.assertFalse(result.partial)

    async def test_hidden_or_unsupported_rows_are_not_reported_as_confirmed_empty(self):
        confirmed = {"href": "/mod/lesson/view.php?id=14", "title": "Lesson"}
        unsupported = {"href": "/mod/scorm/view.php?id=15", "title": "Unknown"}
        documents = (snapshot([confirmed, unsupported]), snapshot(partial=True))
        with patch(COLLECT, new=AsyncMock(return_value=documents)):
            result = await collect_learning(FakePage(), (course("1"), course("2")))
        self.assertEqual(result, LearningBatch((
            LearningItem("14", "1", "Lesson", f"{ORIGIN}/mod/lesson/view.php?id=14", "lecture"),
        ), partial=True))
