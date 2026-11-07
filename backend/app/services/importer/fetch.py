"""Fetch web pages and images without letting a URL reach into the home network."""

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

MAX_PAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_REDIRECTS = 5
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
# Plenty of recipe sites refuse requests that don't look like a browser.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


class FetchError(Exception):
    pass


def _check_public(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("Only http:// and https:// links can be imported.")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except socket.gaierror:
        raise FetchError(f"Couldn't find the website {parts.hostname}.") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise FetchError("That address points inside a private network, so it can't be imported.")


def fetch(url: str, *, max_bytes: int = MAX_PAGE_BYTES) -> tuple[bytes, str, str]:
    """GET a public URL, following redirects one hop at a time so every hop is checked.
    Returns (body, content type, final URL)."""
    with httpx.Client(headers=HEADERS, timeout=TIMEOUT, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _check_public(url)
            try:
                with client.stream("GET", url) as resp:
                    if resp.is_redirect:
                        url = urljoin(url, resp.headers.get("location", ""))
                        continue
                    if resp.status_code >= 400:
                        raise FetchError(f"The website answered with an error ({resp.status_code}).")
                    body = bytearray()
                    for chunk in resp.iter_bytes():
                        body += chunk
                        if len(body) > max_bytes:
                            raise FetchError("That page is too large to import.")
                    return bytes(body), resp.headers.get("content-type", ""), str(resp.url)
            except httpx.HTTPError as e:
                raise FetchError(f"Couldn't load that page: {e.__class__.__name__}.") from None
    raise FetchError("That link redirects too many times.")
