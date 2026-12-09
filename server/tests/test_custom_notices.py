from unittest import TestCase

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.inbbi_server.custom_notices import add_custom_notice_routes


class CustomNoticeTests(TestCase):
    def setUp(self):
        self.fetches = []
        app = FastAPI()

        async def fetch(url):
            self.fetches.append(url)
            if url.endswith("/gone"):
                response = httpx.Response(404, request=httpx.Request("GET", url))
                response.raise_for_status()
            if url.endswith("/landing"):
                return '<nav><a href="/about">기관 소개</a></nav>'
            return """
                <table><tr class="post">
                    <td><a class="title" href="/bbs/kr/8/23/artclView.do">공지 제목</a></td>
                    <td class="date">2026.12.08.</td>
                </tr></table>
                <div class="post"><a class="title" href="https://other.test/article">외부 링크</a></div>
            """

        add_custom_notice_routes(app, fetch=fetch, allowed_hosts={"notices.example"})
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def request(self, url, **fields):
        response = self.client.post("/api/v1/notices/custom", json={"url": url, **fields})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_board_import_supports_automatic_and_manual_selection(self):
        url = "https://notices.example/board"
        for fields in ({}, {"row": ".post", "title": ".title", "link": "a", "date": ".date"}):
            with self.subTest(fields=fields):
                result = self.request(url, **fields)
                self.assertEqual(result, {"status": "ready", "items": [{
                    "title": "공지 제목",
                    "url": "https://notices.example/bbs/kr/8/23/artclView.do",
                    "publishedOn": "2026-12-08",
                }]})

    def test_rejected_addresses_never_reach_fetch(self):
        for url, reason in (
            ("https://127.0.0.1/board", "unsupported_site"),
            ("http://notices.example/board", "invalid_url"),
            ("https://notices.example:8443/board", "invalid_url"),
            ("https://notices.example@other.test/board", "invalid_url"),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.request(url)["status"], reason)
        self.assertEqual(self.fetches, [])

    def test_distinguishes_missing_page_structure_and_invalid_selectors(self):
        base = "https://notices.example"
        self.assertEqual(self.request(base + "/gone")["status"], "not_found")
        self.assertEqual(self.request(base + "/landing")["status"], "no_items")
        self.assertEqual(self.request(base + "/board", row=".post")["status"], "invalid_selectors")
