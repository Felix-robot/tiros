"""Fetch public web pages without becoming an SSRF proxy.

Every hop (including redirects) is resolved, every resolved address must be a
public unicast address, and the connection is pinned to the checked address
(Host header + TLS SNI keep the original name), so DNS rebinding between the
check and the connection cannot reach internal services.
"""

import ipaddress
import re
import socket
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.core.config import settings

ALLOWED_PORTS = {80, 443, 8080, 8443}
TEXT_CONTENT_TYPES = ("text/html", "text/plain", "application/xhtml+xml")
USER_AGENT = "TirosResearchBot/1.0 (+public web research)"


class FetchBlockedError(Exception):
    """The URL points somewhere the fetcher must never go."""


class FetchFailedError(Exception):
    """The page could not be read (network, status, size, type)."""


@dataclass(frozen=True)
class FetchedPage:
    url: str
    title: str | None
    text: str


def _is_public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT)
    )


_CGNAT = ipaddress.ip_network("100.64.0.0/10")


def resolve_public_address(url: str) -> tuple[str, str, int, str]:
    """Return (scheme, host, port, ip) or raise FetchBlockedError."""

    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise FetchBlockedError("only http/https URLs are allowed")
    if parts.username or parts.password:
        raise FetchBlockedError("credentials in URLs are not allowed")
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise FetchBlockedError("missing host")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise FetchBlockedError("internal host names are not allowed")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise FetchBlockedError("invalid port") from exc
    if port not in ALLOWED_PORTS:
        raise FetchBlockedError("port not allowed")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise FetchFailedError("host does not resolve") from exc
    # IPv4 first: many containers have no IPv6 route, and plain string order
    # would put "240e:..." before "39.156...".
    addresses = sorted({str(info[4][0]) for info in infos}, key=lambda a: (":" in a, a))
    if not addresses:
        raise FetchFailedError("host does not resolve")
    for address in addresses:
        if not _is_public_ip(address.split("%")[0]):
            raise FetchBlockedError("host resolves to a non-public address")
    return scheme, host, port, addresses[0].split("%")[0]


def _pinned_url(url: str, ip: str, port: int) -> str:
    parts = urlsplit(url)
    host = f"[{ip}]" if ":" in ip else ip
    default = 443 if parts.scheme.lower() == "https" else 80
    netloc = host if port == default else f"{host}:{port}"
    return urlunsplit(
        (parts.scheme.lower(), netloc, parts.path or "/", parts.query, "")
    )


class _TextExtractor(HTMLParser):
    # textarea/select often carry stashed CSS/JS (e.g. baidu.com); nav and
    # footer are menus, not content.
    _SKIP = {
        "script",
        "style",
        "noscript",
        "svg",
        "template",
        "iframe",
        "head",
        "textarea",
        "select",
        "canvas",
        "object",
        "nav",
        "footer",
    }
    _BLOCK = {
        "p",
        "div",
        "br",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "tr",
        "section",
        "article",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title: str | None = None
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        if tag == "title":
            self._in_title = True
        if tag in self._SKIP:
            self._skip_depth += 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title and not self.title:
            self.title = data.strip() or None
            return
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str | None, str]:
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # malformed markup: keep what was parsed
        pass
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return parser.title, text


_META_CHARSET = re.compile(
    rb"""<meta[^>]+charset=["']?([A-Za-z0-9_-]+)""", re.IGNORECASE
)


def _decode(body: bytes, content_type: str) -> str:
    """Header charset, then <meta charset>, then UTF-8; GBK pages are common."""

    match = re.search(r"charset=([A-Za-z0-9_-]+)", content_type)
    candidates = [match.group(1)] if match else []
    meta = _META_CHARSET.search(body[:4096])
    if meta:
        candidates.append(meta.group(1).decode("ascii", errors="ignore"))
    candidates.append("utf-8")
    for encoding in candidates:
        normalized = encoding.lower()
        if normalized in {"gb2312", "gbk"}:
            normalized = "gb18030"
        try:
            return body.decode(normalized)
        except LookupError, UnicodeDecodeError:
            continue
    return body.decode("utf-8", errors="replace")


def fetch_page(url: str, *, client: httpx.Client | None = None) -> FetchedPage:
    """Fetch one public page; raises FetchBlockedError/FetchFailedError."""

    owns_client = client is None
    http = client or httpx.Client(
        timeout=settings.WEB_FETCH_TIMEOUT_SECONDS,
        follow_redirects=False,
        trust_env=False,
    )
    deadline = time.monotonic() + settings.WEB_FETCH_TIMEOUT_SECONDS * 2
    try:
        current = url
        for _ in range(settings.WEB_FETCH_MAX_REDIRECTS + 1):
            if time.monotonic() > deadline:
                raise FetchFailedError("page too slow")
            scheme, host, port, ip = resolve_public_address(current)
            pinned = _pinned_url(current, ip, port)
            default = 443 if scheme == "https" else 80
            host_header = host if port == default else f"{host}:{port}"
            request = http.build_request(
                "GET",
                pinned,
                headers={
                    "Host": host_header,
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1",
                },
                extensions={"sni_hostname": host} if scheme == "https" else {},
            )
            try:
                response = http.send(request, stream=True)
            except httpx.HTTPError as exc:
                raise FetchFailedError(type(exc).__name__) from exc
            try:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise FetchFailedError("redirect without location")
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise FetchFailedError(f"HTTP {response.status_code}")
                content_type = response.headers.get("content-type", "").lower()
                if not content_type.startswith(TEXT_CONTENT_TYPES):
                    raise FetchFailedError("not a text page")
                declared = response.headers.get("content-length")
                if (
                    declared
                    and declared.isdigit()
                    and int(declared) > settings.WEB_FETCH_MAX_BYTES
                ):
                    raise FetchFailedError("page too large")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > settings.WEB_FETCH_MAX_BYTES:
                        raise FetchFailedError("page too large")
                    # The httpx timeout is per read; a server dripping bytes
                    # must not hold the worker beyond the page budget.
                    if time.monotonic() > deadline:
                        raise FetchFailedError("page too slow")
                raw = _decode(bytes(body), content_type)
                if content_type.startswith("text/plain"):
                    return FetchedPage(url=current, title=None, text=raw.strip())
                title, text = html_to_text(raw)
                return FetchedPage(url=current, title=title, text=text)
            finally:
                response.close()
        raise FetchFailedError("too many redirects")
    finally:
        if owns_client:
            http.close()
