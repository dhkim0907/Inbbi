from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from server.inbbi_server.iclass_course_notices import (
    CourseNotice, CourseNoticeBatch, collect_course_notices,
)
from server.inbbi_server.iclass_courses import Course, SCHOOL_ORIGIN
from server.inbbi_server.iclass_learning import LearningBatch, LearningItem


COLLECT = "server.inbbi_server.iclass_course_notices.collect_course_pages"
PAGE = SimpleNamespace(url=SCHOOL_ORIGIN + "/")


def _course(course_id):
    return Course(course_id, "Course", f"{SCHOOL_ORIGIN}/course/view.php?id={course_id}")


def _board(board_id, course_id="10", title="공지사항", url=None):
    url = url or f"{SCHOOL_ORIGIN}/mod/ubboard/view.php?id={board_id}"
    return LearningItem(board_id, course_id, title, url, "course_notice")


def _post(board_id, post_id, title="정기 공지", date="2026-12-08"):
    return {"href": f"article.php?id={board_id}&bwid={post_id}", "title": title, "date": date}


def _snapshot(*rows, pages=(), partial=False):
    return {"rows": list(rows), "pages": list(pages), "partial": partial}


class CourseNoticeTests(unittest.IsolatedAsyncioTestCase):
    async def test_traverses_only_verified_notice_boards_and_their_pages(self):
        board = _board("50", title=" 강좌  공지사항 ")
        # These board-shaped items are either a Q&A board, a foreign URL, or
        # part of a different user's course.
        items = (board, _board("51", title="Q&A"), _board("52", course_id="20"),
                 _board("50", url="https://example.test/mod/ubboard/view.php?id=50"))
        pages = ("?id=50&page=2", "?id=51&page=2", "?id=50&page=2&action=delete")
        results = [
            (_snapshot(_post("50", "70"), _post("51", "71"), pages=pages),),
            (_snapshot(_post("50", "70"), _post("50", "72", date="2026-02-30"),
                       pages=("?id=50",)),),
        ]
        with patch(COLLECT, new=AsyncMock(side_effect=results)) as read:
            result = await collect_course_notices(PAGE, (_course("10"),), LearningBatch(items))
        self.assertEqual([call.args[1] for call in read.await_args_list], [
            (board.url,), (board.url + "&page=2",),
        ])
        self.assertEqual(result, CourseNoticeBatch((
            CourseNotice("50:70", "10", "정기 공지",
                         f"{SCHOOL_ORIGIN}/mod/ubboard/article.php?id=50&bwid=70", "2026-12-08"),
            CourseNotice("50:72", "10", "정기 공지",
                         f"{SCHOOL_ORIGIN}/mod/ubboard/article.php?id=50&bwid=72", None),
        ), partial=True))

    async def test_empty_failed_and_partial_board_reads_are_distinct(self):
        first, second = _board("50"), _board("51")
        with patch(COLLECT, new=AsyncMock(side_effect=[(_snapshot(),), (None,), (_snapshot(), None)])):
            self.assertEqual(await collect_course_notices(PAGE, (_course("10"),), LearningBatch((first,))),
                             CourseNoticeBatch(()))
            self.assertIsNone(await collect_course_notices(PAGE, (_course("10"),), LearningBatch((first,))))
            self.assertEqual(await collect_course_notices(PAGE, (_course("10"),), LearningBatch((first, second))),
                             CourseNoticeBatch((), partial=True))

    async def test_does_not_navigate_without_trusted_learning_results(self):
        with patch(COLLECT, new=AsyncMock()) as read:
            self.assertIsNone(await collect_course_notices(PAGE, (_course("10"),), None))
            self.assertIsNone(await collect_course_notices(
                SimpleNamespace(url="https://example.test"), (_course("10"),), LearningBatch((_board("50"),)),
            ))
            self.assertEqual(await collect_course_notices(
                PAGE, (_course("10"),), LearningBatch((_board("50", title="질의응답"),)),
            ), CourseNoticeBatch(()))
            read.assert_not_awaited()
