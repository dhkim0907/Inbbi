"""Load verified I-Class course documents using bounded, read-only workers."""

import asyncio
import logging
import re
from weakref import WeakKeyDictionary

from .iclass_courses import SCHOOL_ORIGIN, _school_url


_PATHS = {"/course/view.php", "/mod/assign/index.php", "/mod/ubboard/view.php",
          "/report/ubcompletion/user_progress_a.php"}
_COURSE_QUERY = re.compile(r"id=[1-9][0-9]{0,17}")
_BOARD_QUERY = re.compile(r"id=[1-9][0-9]{0,17}(?:&page=[1-9][0-9]{0,5})?")
_REQUEST_TIMEOUT_MS = 8000
_CONTEXT_LOCKS = WeakKeyDictionary()
trace = logging.getLogger("inbbi.iclass.coursework")


async def collect_course_pages(page, targets, snapshot):
    targets = tuple(targets)
    results = [None] * len(targets)
    if _school_url(page.url) is None:
        return tuple(results)
    # Both collectors share one school session. Give each request and its
    # parse time to finish before another tab uses that session.
    lock = _CONTEXT_LOCKS.setdefault(page.context, asyncio.Lock())

    async def worker():
        try:
            async with asyncio.timeout(3):
                tab = await page.context.new_page()
        except Exception:
            trace.info("worker unavailable")
            return
        target = ""
        stage = "navigation"

        async def route_document(route):
            nonlocal stage
            req = route.request
            if not req.is_navigation_request() or req.method != "GET" or req.url != target:
                await route.abort()
                return
            try:
                response = await route.fetch(max_redirects=0, timeout=_REQUEST_TIMEOUT_MS)
                stage = f"http_{response.status}"
                if 200 <= response.status < 300:
                    await route.fulfill(response=response)
                    return
            except Exception:
                stage = "document_fetch_failed"
            await route.abort()

        try:
            await tab.route("**/*", route_document)
            for index, candidate in enumerate(targets):
                url = _school_url(candidate)
                if (url is None or url.path not in _PATHS or url.fragment
                        or not (_BOARD_QUERY if url.path == "/mod/ubboard/view.php"
                                else _COURSE_QUERY).fullmatch(url.query)
                        or candidate != f"{SCHOOL_ORIGIN}{url.path}?{url.query}"):
                    continue
                target = candidate
                for attempt in range(1, 3):
                    async with lock:
                        stage = "navigation"
                        try:
                            async with asyncio.timeout(9):
                                response = await tab.goto(target, wait_until="domcontentloaded")
                                if response is not None and response.ok and tab.url == target:
                                    stage = "snapshot_failed"
                                    raw = await tab.evaluate(snapshot)
                                    if tab.url == target and raw is not None:
                                        stage = "read"
                                        results[index] = raw
                                    elif tab.url == target:
                                        stage = "unrecognized_document"
                        except TimeoutError:
                            stage = "navigation_timeout"
                        except Exception:
                            pass
                    trace.info("%s course=%d attempt=%d stage=%s", url.path, index + 1, attempt, stage)
                    if results[index] is not None or stage in {"http_401", "http_403", "http_429"}:
                        break
        finally:
            try:
                async with asyncio.timeout(.5):
                    await tab.close()
            except Exception:
                pass

    if targets:
        await worker()
    return tuple(results)
