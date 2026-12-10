"""Fetch text from public Inha and administrator-approved notice boards."""

import asyncio
import ipaddress
import os
import re
import socket
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
import soupsieve
from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field

from .public_notices import SOURCES, _fetch_html, _published_at, parse_notices


_INHA_DOMAIN = "inha.ac.kr"
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_SIMPLE_SELECTOR = re.compile(r"[a-zA-Z0-9_#. >+~-]+")
_AUTO_LINK = (
    'a[href$="/artclView.do"], a[href*="/artclView.do?"], '
    'a[href*="/boardview/"], a[href*="/news/view/"], a[href*="vid="]'
)


class NoticeBoardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=1024)
    row: str = Field(default="", max_length=100)
    title: str = Field(default="", max_length=100)
    link: str = Field(default="", max_length=100)
    date: str = Field(default="", max_length=100)


def _https_url(value):
    if any(character.isspace() or ord(character) < 32 for character in value):
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme == "https" and parsed.hostname and not parsed.username
                and parsed.password is None and parsed.port in (None, 443)
                and parsed.netloc.lower() in {parsed.hostname, f"{parsed.hostname}:443"}):
            return parsed
    except ValueError:
        pass
    return None


class NonPublicBoardAddress(Exception):
    pass


def _allowed_host(host, extra_hosts):
    if len(host) > 253 or any(not _DNS_LABEL.fullmatch(label) for label in host.split(".")):
        return False
    return host == _INHA_DOMAIN or host.endswith("." + _INHA_DOMAIN) or host in extra_hosts


async def _fetch_public_board(url):
    host = urlsplit(url).hostname
    try:
        addresses = await asyncio.get_running_loop().getaddrinfo(
            host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP,
        )
    except OSError as error:
        raise httpx.ConnectError("Could not resolve the board address") from error
    ips = {ipaddress.ip_address(info[4][0]) for info in addresses}
    if not ips or any(
        not ip.is_global or ip.is_multicast or ip.is_reserved
        or (ip.version == 6 and ip.ipv4_mapped is not None)
        for ip in ips
    ):
        raise NonPublicBoardAddress()

    # Connect to the validated address without re-resolving DNS. TLS and the
    # HTTP Host header still use the original hostname.
    address = min(ips, key=lambda ip: (ip.version, int(ip)))
    target = httpx.URL(url).copy_with(host=address.compressed)
    return await _fetch_html(target, host=host)


def _parse_board(board, html, url, selectors):
    if selectors is None:
        for source in SOURCES.values():
            if source.url == board.url:
                return parse_notices(source, html)

    document = BeautifulSoup(html, "html.parser")
    items = {}
    if selectors is None:
        rows = document.select("tr, article", limit=300)
        title_selector = link_selector = soupsieve.compile(_AUTO_LINK)
        date_selector = None
    else:
        row_selector, title_selector, link_selector, date_selector = selectors
        rows = row_selector.select(document, limit=300)
    for row in rows:
        title_node = title_selector.select_one(row)
        link_node = link_selector.select_one(row)
        if title_node is None or link_node is None:
            continue
        href = link_node.get("href")
        title = title_node.get_text(" ", strip=True)
        if not title or not isinstance(href, str) or not href.strip() or href.startswith("#"):
            continue
        absolute = urljoin(board.url, href.strip())
        target = _https_url(absolute)
        if target is None or target.hostname != url.hostname:
            continue
        if selectors is None and "vid=" in href and not parse_qs(target.query).get("vid"):
            continue
        if (target.path, target.query) == (url.path, url.query):
            continue
        link = target._replace(fragment="").geturl()
        date_node = date_selector.select_one(row) if date_selector else None
        date_text = None
        if date_node is not None:
            date_text = date_node.get("datetime") or date_node.get_text(" ", strip=True)
        elif selectors is None:
            date_text = row.get_text(" ", strip=True)
        items.setdefault(link, {
            "title": title[:300],
            "url": link,
            "publishedOn": _published_at(date_text) if isinstance(date_text, str) else None,
        })
        if len(items) == 40:
            break
    return list(items.values())


def _selectors(board):
    fields = (board.row, board.title, board.link)
    if not any((*fields, board.date)):
        return None
    if not all(fields):
        raise ValueError("incomplete selectors")
    selectors = []
    for value in (*fields, board.date):
        if value and not _SIMPLE_SELECTOR.fullmatch(value):
            raise ValueError("unsupported selector")
        selectors.append(soupsieve.compile(value) if value else None)
    return selectors


def add_custom_notice_routes(app, *, fetch=_fetch_public_board, allowed_hosts=None):
    if allowed_hosts is None:
        configured = os.environ.get("INBBI_NOTICE_HOSTS", "").split(",")
        allowed_hosts = {host.strip().lower() for host in configured if host.strip()}
    slots = asyncio.Semaphore(4)

    @app.post("/api/v1/notices/custom")
    async def custom_notices(board: NoticeBoardRequest):
        url = _https_url(board.url)
        if url is None or url.fragment:
            return {"status": "invalid_url", "items": []}
        if not _allowed_host(url.hostname, allowed_hosts):
            return {"status": "unsupported_site", "items": []}
        try:
            selectors = _selectors(board)
        except (ValueError, soupsieve.SelectorSyntaxError):
            return {"status": "invalid_selectors", "items": []}
        try:
            async with asyncio.timeout(9):
                async with slots:
                    html = await fetch(board.url)
                    items = await asyncio.to_thread(_parse_board, board, html, url, selectors)
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            if status in {401, 403}:
                reason = "access_restricted"
            elif status in {404, 410}:
                reason = "not_found"
            elif 300 <= status < 400:
                reason = "redirected"
            else:
                reason = "unavailable"
            return {"status": reason, "items": []}
        except NonPublicBoardAddress:
            return {"status": "unsupported_site", "items": []}
        except ValueError:
            return {"status": "unsupported_page", "items": []}
        except (httpx.HTTPError, TimeoutError):
            return {"status": "unavailable", "items": []}
        return {"status": "ready" if items else "no_items", "items": items}
