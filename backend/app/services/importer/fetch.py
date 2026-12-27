"""Fetch web pages and images without letting a URL reach into the home network."""

import ipaddress
import socket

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


def _public_address(url: httpx.URL) -> str:
    """Look the site up once and return the address to connect to, refusing private ones."""
    if url.scheme not in ("http", "https") or not url.host:
        raise FetchError("Only http:// and https:// links can be imported.")
    try:
        infos = socket.getaddrinfo(url.host, url.port or (443 if url.scheme == "https" else 80),
                                   type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise FetchError(f"Couldn't find the website {url.host}.") from None
    addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not all(a.is_global for a in addresses):
        raise FetchError("That address points inside a private network, so it can't be imported.")
    # many small hosts can't make IPv6 connections
    return str(min(addresses, key=lambda a: a.version))


def fetch(url: str, *, max_bytes: int = MAX_PAGE_BYTES) -> tuple[bytes, str, str]:
    """GET a public URL, following redirects one hop at a time so every hop is checked.
    Returns (body, content type, final URL)."""
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL:
        raise FetchError("That isn't a web address.") from None
    # trust_env=False: a proxy from the environment would do its own name lookup
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            address = _public_address(target)
            # Connect to the address just checked. Looking the name up again could give a
            # different, private one (DNS rebinding).
            request = client.build_request(
                "GET", target.copy_with(host=address),
                headers={**HEADERS, "Host": target.netloc.decode("ascii")},
                extensions={"sni_hostname": target.host},
            )
            try:
                resp = client.send(request, stream=True)
                try:
                    if resp.is_redirect:
                        target = target.join(resp.headers.get("location", ""))
                        continue
                    if resp.status_code >= 400:
                        raise FetchError(f"The website answered with an error ({resp.status_code}).")
                    body = bytearray()
                    for chunk in resp.iter_bytes():
                        body += chunk
                        if len(body) > max_bytes:
                            raise FetchError("That page is too large to import.")
                    return bytes(body), resp.headers.get("content-type", ""), str(target)
                finally:
                    resp.close()
            except (httpx.HTTPError, httpx.InvalidURL) as e:
                raise FetchError(f"Couldn't load that page: {e.__class__.__name__}.") from None
    raise FetchError("That link redirects too many times.")
