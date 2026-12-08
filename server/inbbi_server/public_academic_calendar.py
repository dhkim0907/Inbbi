"""인하대학교 공개 모바일 월간 학사일정을 읽는다."""

import asyncio
from calendar import monthrange
from datetime import UTC, date, datetime
from hashlib import sha256
from html.parser import HTMLParser
import re
from time import monotonic

import httpx


SOURCE_URL = "https://m.inha.ac.kr/timetable/eCalendar.aspx"
_BODY_LIMIT = 512 * 1024
_MAX_ROWS = 100
_FRESH_SECONDS = 300
_RETRY_SECONDS = 60
_STALE_SECONDS = 86_400
_MONTH = re.compile(r"(20\d{2})년\s*(0?[1-9]|1[0-2])월")
_DATE_PART = r"(\d{1,2})\.(\d{1,2})\.?(?:\(([월화수목금토일])\))?"
_RANGE = re.compile(rf"{_DATE_PART}(?:\s*[~～\-–]\s*{_DATE_PART})?")


class _CalendarDocument(HTMLParser):
    """공식 페이지에서 월 표제와 학사일정 표만 읽는다."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.periods = []
        self.rows = []
        self.sections = 0
        self.tables = 0
        self._period = None
        self._period_span_depth = 0
        self._section_depth = 0
        self._in_table = False
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        identifier = dict(attrs).get("id")
        if tag == "span":
            if identifier == "PERIOD_TITLE":
                if self._period is not None:
                    raise ValueError("Nested calendar periods")
                self._period = []
                self._period_span_depth = 1
            elif self._period is not None:
                self._period_span_depth += 1
        if tag == "div":
            if self._section_depth:
                self._section_depth += 1
            elif identifier == "table":
                self.sections += 1
                self._section_depth = 1
        if not self._section_depth:
            return
        if tag == "table":
            self.tables += 1
            self._in_table = True
        elif self._in_table and tag == "tr":
            if self._row is not None:
                raise ValueError("Nested calendar rows")
            self._row = []
        elif self._row is not None and tag in ("th", "td"):
            if self._cell is not None:
                raise ValueError("Nested calendar cells")
            self._cell = (tag, [])
        elif self._cell is not None and tag in ("script", "style"):
            raise ValueError("Unexpected content inside calendar cell")

    def handle_endtag(self, tag):
        if tag == "span" and self._period is not None:
            self._period_span_depth -= 1
            if not self._period_span_depth:
                self.periods.append(" ".join("".join(self._period).split()))
                self._period = None
        if tag == "div" and self._section_depth:
            self._section_depth -= 1
        if self._cell is not None and tag == self._cell[0]:
            kind, fragments = self._cell
            self._row.append((kind, " ".join("".join(fragments).split())))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._cell is not None:
                raise ValueError("Unclosed calendar cell")
            self.rows.append(self._row)
            self._row = None
        elif tag == "table" and self._in_table:
            if self._row is not None:
                raise ValueError("Unclosed calendar row")
            self._in_table = False

    def handle_data(self, data):
        if self._period is not None:
            self._period.append(data)
        if self._cell is not None:
            self._cell[1].append(data)


def _verified_date(year, month, day, weekday):
    value = date(year, month, day)
    if weekday is not None and "월화수목금토일"[value.weekday()] != weekday:
        raise ValueError("Calendar weekday does not match")
    return value


def _date_range(text, year, month):
    match = _RANGE.fullmatch(text)
    if match is None:
        raise ValueError("Unsupported calendar date format")
    start_month, start_day, start_weekday, end_month, end_day, end_weekday = match.groups()
    start = int(start_month), int(start_day)
    end = (int(end_month), int(end_day)) if end_month is not None else start
    month_start = date(year, month, 1)
    month_end = date(year, month, monthrange(year, month)[1])
    candidates = []
    # 표시 월에 걸치는 기간만 인정해 12월~1월과 전월에 시작한 기간을 처리한다.
    for start_year in (year - 1, year):
        try:
            first = _verified_date(start_year, *start, start_weekday)
            last = _verified_date(start_year + (end < start), *end, end_weekday)
        except ValueError:
            continue
        if first <= month_end and month_start <= last:
            candidates.append((first.isoformat(), last.isoformat()))
    if len(candidates) != 1:
        raise ValueError("Calendar period cannot be matched to the displayed month")
    return candidates[0]


def parse_academic_calendar(html):
    document = _CalendarDocument()
    document.feed(html)
    document.close()
    if (
        len(document.periods) != 1
        or document.sections != 1
        or document.tables != 1
        or document._section_depth
        or document._in_table
        or not document.rows
        or document.rows[0] != [("th", "기간"), ("th", "내용")]
        or len(document.rows) > _MAX_ROWS + 1
    ):
        raise ValueError("Unrecognized academic calendar")
    period = _MONTH.fullmatch(document.periods[0])
    if period is None:
        raise ValueError("Academic calendar month missing")
    year, month = map(int, period.groups())
    items = {}
    for row in document.rows[1:]:
        if len(row) != 2 or any(kind != "td" for kind, _ in row):
            raise ValueError("Unrecognized academic calendar row")
        date_text, title = (value for _, value in row)
        if not title or len(title) > 300:
            raise ValueError("Invalid academic calendar title")
        start, end = _date_range(date_text, year, month)
        key = sha256(f"{start}\n{end}\n{title}".encode()).hexdigest()[:24]
        items[key] = {"id": key, "title": title, "startDate": start, "endDate": end}
    return {
        "month": f"{year:04d}-{month:02d}",
        "items": sorted(items.values(), key=lambda item: (item["startDate"], item["endDate"], item["title"])),
    }


async def fetch_academic_calendar():
    async with asyncio.timeout(10):
        async with httpx.AsyncClient(timeout=5, follow_redirects=False, trust_env=False) as client:
            async with client.stream("GET", SOURCE_URL, headers={"Accept": "text/html"}) as response:
                response.raise_for_status()
                if response.headers.get("content-type", "").split(";")[0].strip().lower() != "text/html":
                    raise ValueError("Unexpected academic calendar content type")
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=8192):
                    if len(body) + len(chunk) > _BODY_LIMIT:
                        raise ValueError("Academic calendar response too large")
                    body.extend(chunk)
    return parse_academic_calendar(body.decode("utf-8-sig"))


class AcademicCalendarCache:
    def __init__(self, *, fetch=fetch_academic_calendar, clock=monotonic):
        self._fetch = fetch
        self._clock = clock
        self._lock = asyncio.Lock()
        self._snapshot = None
        self._fetched_at = None
        self._next_attempt = 0
        self._stale = False

    async def get(self):
        async with self._lock:
            now = self._clock()
            if now >= self._next_attempt:
                try:
                    result = await self._fetch()
                except (TimeoutError, httpx.HTTPError, ValueError):
                    self._next_attempt = self._clock() + _RETRY_SECONDS
                    self._stale = True
                else:
                    self._snapshot = dict(
                        result,
                        fetchedAt=datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
                    )
                    self._fetched_at = self._clock()
                    self._next_attempt = self._fetched_at + _FRESH_SECONDS
                    self._stale = False
            if self._snapshot is None or self._clock() - self._fetched_at >= _STALE_SECONDS:
                return {
                    "status": "unavailable", "month": None, "fetchedAt": None,
                    "sourceUrl": SOURCE_URL, "items": [],
                }
            return {
                "status": "stale" if self._stale else "ready",
                "sourceUrl": SOURCE_URL, **self._snapshot,
            }


def add_academic_calendar_routes(app, *, cache=None):
    source = cache if cache is not None else AcademicCalendarCache()

    @app.get("/api/v1/academic-calendar")
    async def academic_calendar():
        return await source.get()
