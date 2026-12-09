import unittest

from server.inbbi_server.public_notices import PublicNoticeService, SOURCES, parse_notices


BOARD = """
<table>
  <tr><td><a href="/bbs/kr/8/501/artclView.do?layout=unknown">
    <strong>수강</strong> 공지
  </a></td><td>2026.12.08.</td></tr>
  <tr><td><a href="https://other.example/bbs/kr/8/502/artclView.do">외부</a></td></tr>
  <tr><td><a href="/bbs/kr/8/501/artclView.do">중복</a></td></tr>
</table>
"""


class PublicNoticeTests(unittest.IsolatedAsyncioTestCase):
    def test_scoped_board_links_and_date(self):
        self.assertEqual(parse_notices(SOURCES["school"], BOARD), [{
            "id": "school:501", "title": "수강 공지",
            "url": "https://www.inha.ac.kr/bbs/kr/8/501/artclView.do",
            "publishedOn": "2026-12-08",
        }])

    def test_scholarship_skips_unrelated_shared_headlines(self):
        html = """
        <tr class="headline"><td><a href="/bbs/kr/8/10/artclView.do">채용 안내</a></td></tr>
        <tr class="headline"><td><a href="/bbs/kr/8/11/artclView.do">국가장학 안내</a></td></tr>
        <tr><td><a href="/bbs/kr/8/12/artclView.do">교육비 지원 안내</a></td></tr>
        """
        items = parse_notices(SOURCES["scholarship"], html)
        self.assertEqual([item["title"] for item in items], ["국가장학 안내", "교육비 지원 안내"])

    async def test_cached_results_and_unverified_page(self):
        now = 0
        calls = []

        async def fetch(url):
            calls.append(url)
            return BOARD if len(calls) == 1 else "<p>Temporary failure</p>"

        notices = PublicNoticeService(fetch=fetch, clock=lambda: now)
        first = await notices.get("school")
        self.assertEqual(first["status"], "ready")
        self.assertEqual((await notices.get("school"))["items"], first["items"])
        self.assertEqual(calls, [SOURCES["school"].url])
        now = 301
        self.assertEqual((await notices.get("school"))["status"], "stale")
        self.assertEqual((await notices.get("school"))["items"], first["items"])
        self.assertEqual(len(calls), 2)
        now = 86_400
        self.assertEqual((await notices.get("school"))["status"], "unavailable")
