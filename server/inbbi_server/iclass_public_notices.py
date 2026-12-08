"""Extract announcement metadata from the public I-Class board."""

from datetime import date
from html.parser import HTMLParser
import re
from urllib.parse import parse_qs, urljoin, urlsplit


ICLASS_BOARD_URL = "https://learn.inha.ac.kr/mod/ubboard/view.php?id=1"
_ORIGIN = "https://learn.inha.ac.kr"
_ENTRY_PATH = "/mod/ubboard/article.php"
_ENTRY_ID = re.compile(r"[1-9][0-9]{0,17}")
_DATE = re.compile(r"(20[0-9]{2})[-.](\d{1,2})[-.](\d{1,2})")


def _entry_id(href):
    if not href or len(href) > 500:
        return None
    try:
        target = urlsplit(urljoin(ICLASS_BOARD_URL, href))
        if (target.scheme != "https" or target.hostname != "learn.inha.ac.kr"
                or target.port not in (443, None) or target.username is not None
                or target.password is not None or target.path != _ENTRY_PATH
                or target.fragment):
            return None
        query = parse_qs(target.query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
    except ValueError:
        return None
    if query.get("id") != ["1"] or query.keys() - {"id", "bwid", "page"}:
        return None
    if "page" in query and (len(query["page"]) != 1 or not _ENTRY_ID.fullmatch(query["page"][0])):
        return None
    entries = query.get("bwid", [])
    return entries[0] if len(entries) == 1 and _ENTRY_ID.fullmatch(entries[0]) else None


class _BoardParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = {}
        self._table_depth = 0
        self._column = None
        self._entry = None
        self._anchor = None
        self._title = ""
        self._date_text = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._table_depth += 1
        if self._table_depth != 1:
            return
        if tag == "tr":
            self._column = -1
            self._entry = self._anchor = None
            self._title = ""
            self._date_text = []
        if self._column is None:
            return
        if tag == "td":
            self._column += 1
        if tag == "a" and self._column == 1 and self._entry is None:
            entry = _entry_id(dict(attrs).get("href"))
            if entry is not None:
                self._anchor = (entry, [])

    def handle_endtag(self, tag):
        if self._table_depth == 1:
            if tag == "a" and self._anchor is not None:
                entry, parts = self._anchor
                title = " ".join("".join(parts).split())
                if title:
                    self._entry, self._title = entry, title
                self._anchor = None
            if tag == "tr":
                self._finish_row()
        if tag == "table" and self._table_depth:
            self._table_depth -= 1

    def handle_data(self, data):
        if self._table_depth != 1:
            return
        if self._anchor is not None:
            self._anchor[1].append(data)
        elif self._column == 3:
            self._date_text.append(data)

    def _finish_row(self):
        if self._entry is not None:
            published = None
            match = _DATE.fullmatch("".join(self._date_text).strip())
            if match is not None:
                try:
                    published = date(*map(int, match.groups())).isoformat()
                except ValueError:
                    pass
            self.items.setdefault(self._entry, {
                "id": f"iclass:{self._entry}",
                "title": self._title[:300],
                "url": f"{_ORIGIN}{_ENTRY_PATH}?id=1&bwid={self._entry}",
                "publishedOn": published,
            })
        self._column = self._entry = self._anchor = None


def parse_iclass_public_notices(html):
    parser = _BoardParser()
    parser.feed(html)
    parser.close()
    return list(parser.items.values())
