import unittest

from server.inbbi_server.iclass_public_notices import parse_iclass_public_notices


def _row(href, title="게시글", date="2026-12-08"):
    return f"""<tr><td>1</td><td><a href="{href}">{title}</a></td>
    <td>작성자</td><td>{date}</td><td>10</td></tr>"""


class IClassPublicNoticeTests(unittest.TestCase):
    def test_published_date_comes_from_the_board_column(self):
        html = """<table><tr><th>No.</th><th>Title</th><th>Writer</th>
        <th>Created Date</th><th>Hit</th></tr>"""
        html += _row("article.php?bwid=21&amp;id=1&amp;page=2",
                     '<b>2026-12-20</b> 서비스 안내 <img alt="Attachment">')
        html += _row("article.php?id=1&amp;bwid=21", "중복", "2026-12-10")
        html += _row("article.php?id=1&amp;bwid=22", date="2026-02-31")
        html += "</table>"
        self.assertEqual(parse_iclass_public_notices(html), [{
            "id": "iclass:21", "title": "2026-12-20 서비스 안내",
            "url": "https://learn.inha.ac.kr/mod/ubboard/article.php?id=1&bwid=21",
            "publishedOn": "2026-12-08",
        }, {
            "id": "iclass:22", "title": "게시글",
            "url": "https://learn.inha.ac.kr/mod/ubboard/article.php?id=1&bwid=22",
            "publishedOn": None,
        }])

    def test_rejects_external_ambiguous_and_other_board_links(self):
        invalid = [
            "https://example.com/mod/ubboard/article.php?id=1&amp;bwid=31",
            "https://learn.inha.ac.kr:444/mod/ubboard/article.php?id=1&amp;bwid=31",
            "article.php?id=2&amp;bwid=31",
            "article.php?id=1&amp;bwid=31&amp;bwid=32",
            "article.php?id=1&amp;bwid=31&amp;action=delete",
            "article.php?id=1&amp;bwid=31#target",
            "/mod/ubboard/view.php?id=1&amp;bwid=31",
        ]
        outside = '<a href="article.php?id=1&amp;bwid=32">메뉴</a>'
        self.assertEqual(parse_iclass_public_notices(
            outside + "<table>" + "".join(_row(href) for href in invalid) + "</table>"
        ), [])
