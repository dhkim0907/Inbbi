"""Read public-list entries from a fixed set of official university boards."""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, UTC
from html.parser import HTMLParser
import re
from time import monotonic
from urllib.parse import urljoin, urlsplit

import httpx
from fastapi import Query

from .iclass_public_notices import ICLASS_BOARD_URL, parse_iclass_public_notices


@dataclass(frozen=True)
class NoticeSource:
    key: str
    name: str
    url: str
    entry_path: str


_UNIVERSITY = "https://www.inha.ac.kr/bbs/kr/8/artclList.do"
_UNIVERSITY_ENTRY = r"/bbs/kr/8/([1-9]\d*)/artclView\.do"
SOURCES = {
    source.key: source for source in (
        NoticeSource("school", "학교 공지", _UNIVERSITY, _UNIVERSITY_ENTRY),
        NoticeSource("iclass", "I-Class 공지", ICLASS_BOARD_URL, ""),
        NoticeSource("academic", "학사 공지", _UNIVERSITY + "?bbsClSeq=77", _UNIVERSITY_ENTRY),
        NoticeSource("scholarship", "장학 공지", _UNIVERSITY + "?bbsClSeq=215", _UNIVERSITY_ENTRY),
        NoticeSource("future_mobility", "미래자동차사업단",
                     "https://fvt.inha.ac.kr/fvt/board/5", r"/fvt/boardview/5/([1-9]\d*)"),
        NoticeSource("learning_center", "교수학습개발센터",
                     "https://ctlt.inha.ac.kr/ko/ctl_news/news", r"/ko/ctl_news/news/view/([1-9]\d*)"),
    )
}
_DATE = re.compile(r"(?<!\d)(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})(?!\d)")
_MAX_BYTES = 750_000


def _normalized(parts):
    return " ".join(" ".join(parts).split())


def _published_at(text):
    match = _DATE.search(text)
    if match:
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return None


class _NoticeParser(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source = source
        self.origin = urlsplit(source.url)
        self.result = {}
        self.row = None
        self.shared_headline = False
        self.anchor = None
        self.title = []

    def _finish_anchor(self):
        if self.anchor is None:
            return
        entry_id, url = self.anchor
        title = _normalized(self.title)
        self.anchor = None
        self.title = []
        if self.shared_headline and not (
            self.source.key == "scholarship" and "장학" in title
        ):
            return
        if not title or entry_id in self.result or len(self.result) >= 40:
            return
        item = {"id": f"{self.source.key}:{entry_id}", "title": title[:300],
                "url": url, "publishedOn": None}
        self.result[entry_id] = item
        if self.row is not None:
            self.row[2].append(item)

    def _finish_row(self):
        self._finish_anchor()
        if self.row is not None:
            _, text, items = self.row
            published_on = _published_at(_normalized(text))
            for item in items:
                item["publishedOn"] = published_on
            self.row = None
            self.shared_headline = False

    def handle_starttag(self, tag, attrs):
        if tag in {"tr", "article"} or (tag == "li" and self.row is None):
            self._finish_row()
            self.row = (tag, [], [])
            self.shared_headline = (
                self.source.key in {"scholarship", "academic"}
                and "headline" in (dict(attrs).get("class") or "").split()
            )
        if tag != "a":
            return
        self._finish_anchor()
        href = dict(attrs).get("href")
        if not href or len(href) > 500:
            return
        try:
            target = urlsplit(urljoin(self.source.url, href))
            match = re.fullmatch(self.source.entry_path, target.path)
            if (match and target.scheme == "https" and target.hostname == self.origin.hostname
                    and target.port in (None, 443) and target.username is None
                    and target.password is None):
                self.anchor = (match[1], f"https://{self.origin.hostname}{target.path}")
        except ValueError:
            pass

    def handle_endtag(self, tag):
        if tag == "a":
            self._finish_anchor()
        if self.row is not None and tag == self.row[0]:
            self._finish_row()

    def handle_data(self, data):
        if self.anchor is not None:
            self.title.append(data)
        elif self.row is not None:
            self.row[1].append(data)


def parse_notices(source, html):
    if source.key == "iclass":
        return parse_iclass_public_notices(html)
    parser = _NoticeParser(source)
    parser.feed(html)
    parser.close()
    parser._finish_row()
    return list(parser.result.values())


async def _fetch_html(url, *, host=None):
    async with asyncio.timeout(7):
        headers = {"Accept": "text/html"}
        extensions = {}
        if host is not None:
            headers["Host"] = host
            extensions["sni_hostname"] = host
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
            async with client.stream("GET", url, headers=headers, extensions=extensions) as response:
                response.raise_for_status()
                if "text/html" not in response.headers.get("Content-Type", "").lower():
                    raise ValueError("Unexpected board response")
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(content) + len(chunk) > _MAX_BYTES:
                        raise ValueError("Board response too large")
                    content.extend(chunk)
                return content.decode(response.encoding or "utf-8", errors="strict")


class PublicNoticeService:
    def __init__(self, *, fetch=_fetch_html, clock=monotonic):
        self._fetch = fetch
        self._clock = clock
        self._cache = {}
        self._failed_at = {}
        self._locks = {source: asyncio.Lock() for source in SOURCES}

    async def get(self, key):
        async with self._locks[key]:
            now = self._clock()
            cached = self._cache.get(key)
            if cached and now - cached[0] < 300:
                return {"status": "ready", "collectedAt": cached[1], "items": cached[2]}
            failed_at = self._failed_at.get(key)
            if failed_at is None or now - failed_at >= 30:
                try:
                    items = parse_notices(SOURCES[key], await self._fetch(SOURCES[key].url))
                    if not items:
                        raise ValueError("Could not verify board list")
                except (ValueError, httpx.HTTPError, TimeoutError):
                    self._failed_at[key] = self._clock()
                else:
                    collected = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
                    self._cache[key] = (self._clock(), collected, items)
                    self._failed_at.pop(key, None)
                    return {"status": "ready", "collectedAt": collected, "items": items}
            if cached and now - cached[0] < 86_400:
                return {"status": "stale", "collectedAt": cached[1], "items": cached[2]}
            return {"status": "unavailable", "collectedAt": None, "items": []}


def add_public_notice_routes(app, *, service=None):
    from .api import error

    service = service if service is not None else PublicNoticeService()

    @app.get("/api/v1/notices/public/sources")
    async def public_notice_sources():
        return {"items": [{"id": source.key, "name": source.name, "url": source.url}
                          for source in SOURCES.values()]}

    @app.get("/api/v1/notices/public")
    async def public_notices(source: str = Query(default="school", max_length=40)):
        if source not in SOURCES:
            return error("invalid_source", 400)
        return await service.get(source)
