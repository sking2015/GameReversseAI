from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
import re
from threading import Lock
from time import monotonic, sleep
from typing import TypeVar
from urllib.parse import urljoin

import httpx

from .config import Settings, web_domain


REDIRECTS = {301, 302, 303, 307, 308}
BLOCKED_STATUSES = {401, 403, 407, 429, 451, 511}
T = TypeVar("T")


class RequestFailure(Exception):
    def __init__(self, reason: str, *, blocked: bool = False):
        super().__init__(reason)
        self.blocked = blocked


@dataclass
class HTTPResult:
    requested_url: str
    final_url: str | None = None
    status_code: int | None = None
    headers: dict[str, list[str]] = field(default_factory=dict)
    content_type: str | None = None
    content_length: int | None = None
    redirects: list[dict] = field(default_factory=list)
    elapsed_ms: float | None = None
    error: str | None = None
    blocked: bool = False

    def record(self, response: httpx.Response) -> None:
        self.final_url = str(response.url)
        self.status_code = response.status_code
        self.headers = {key: response.headers.get_list(key) for key in response.headers}
        self.content_type = response.headers.get("content-type")
        length = response.headers.get("content-length", "")
        self.content_length = int(length) if length.isascii() and length.isdecimal() and len(length) <= 20 else None

    def to_dict(self) -> dict:
        return asdict(self)

    def fail(self, error: Exception) -> None:
        self.error = f"timeout: {error}".rstrip(": ") if isinstance(error, httpx.TimeoutException) else str(error)
        self.error = self.error or type(error).__name__
        self.blocked = isinstance(error, RequestFailure) and error.blocked


class RateLimiter:
    def __init__(self, requests_per_second: float):
        self.interval = 1 / requests_per_second
        self.next_request = 0.0
        self.lock = Lock()

    def wait(self) -> None:
        with self.lock:
            remaining = self.next_request - monotonic()
            if remaining > 0:
                sleep(remaining)
            self.next_request = monotonic() + self.interval


class HTTPClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.limiter = RateLimiter(settings.requests_per_second)
        self.client = httpx.Client(
            timeout=settings.timeout, follow_redirects=False, trust_env=False,
            headers={"User-Agent": "WebResourceInspector/1.0"},
            limits=httpx.Limits(max_connections=settings.max_concurrent),
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.client.close()

    def get(self, result: HTTPResult, consume: Callable[[httpx.Response], T] | None = None,
            *, allows: Callable[[str], bool] | None = None) -> T | None:
        started = monotonic()
        url = result.requested_url
        try:
            for hop in range(self.settings.max_redirects + 1):
                if web_domain(url) is None:
                    raise RequestFailure("invalid HTTP(S) URL", blocked=bool(allows))
                target = httpx.URL(url).copy_with(fragment=None)
                if allows and (not allows(url) or not allows(str(target))):
                    raise RequestFailure(f"hostname outside allowlist: {url}", blocked=True)
                self.limiter.wait()
                # Resource jobs are independent even when the connection pool is shared.
                request = httpx.Request("GET", target, headers=self.client.headers)
                response = self.client.send(request, stream=True)
                try:
                    result.record(response)
                    if response.status_code in REDIRECTS:
                        location = response.headers.get("location")
                        result.redirects.append({
                            "url": str(response.url), "status_code": response.status_code,
                            "location": location, "headers": result.headers,
                        })
                        if not location:
                            raise RequestFailure("redirect lacks Location")
                        url = urljoin(str(response.url), location)
                        if hop == self.settings.max_redirects:
                            raise RequestFailure("redirect limit exceeded")
                        continue
                    check_status(response)
                    return consume(response) if consume else None
                finally:
                    response.close()
        except (RequestFailure, httpx.HTTPError, httpx.InvalidURL, ValueError, OSError) as error:
            result.fail(error)
        finally:
            result.elapsed_ms = round((monotonic() - started) * 1000, 3)

    def probe(self, url: str) -> HTTPResult:
        result = HTTPResult(url)
        self.get(result)
        return result


def check_status(response: httpx.Response) -> None:
    code = response.status_code
    if code in BLOCKED_STATUSES:
        raise RequestFailure(f"HTTP {code} {response.reason_phrase}", blocked=True)
    if response.headers.get("cf-mitigated", "").lower() == "challenge":
        raise RequestFailure("verification challenge indicated by response headers", blocked=True)
    if code == 206:
        raise RequestFailure("HTTP 206 partial response")
    if not 200 <= code < 300:
        raise RequestFailure(f"HTTP {code} {response.reason_phrase}")


def is_html(content_type: str | None, head: bytes) -> bool:
    mime = (content_type or "").partition(";")[0].strip().lower()
    if mime in {"text/html", "application/xhtml+xml"}:
        return True
    return bool(re.match(
        rb"\s*(?:<!--.*?-->\s*)*(?:<!doctype\s+html\b|<(?:html|head|body|title|meta)(?:\s|>))",
        head.removeprefix(b"\xef\xbb\xbf"), flags=re.I | re.S,
    ))


def is_verification_page(head: bytes) -> bool:
    lower = head[:32768].lower()
    title = re.search(rb"<title\b[^>]*>\s*(just a moment|access denied|verify you are human|captcha)", lower)
    challenge = re.search(rb"\bid\s*=\s*[\"']challenge-form[\"']", lower)
    return bool(title or challenge or b"/cdn-cgi/challenge-platform/" in lower)


def checked_body(response: httpx.Response, result: HTTPResult, limit: int,
                 *, expected_html: bool, require_html: bool = False) -> Iterable[bytes]:
    if response.status_code in {204, 205}:
        raise RequestFailure(f"HTTP {response.status_code} did not return a file body")
    encoding = response.headers.get("content-encoding", "identity").strip().lower()
    expected_size = result.content_length if encoding == "identity" else None
    if expected_size is not None and expected_size > limit:
        raise RequestFailure(f"response exceeds {limit} byte limit")
    chunks = response.iter_bytes(chunk_size=min(32768, limit + 1))
    head = next(chunks, b"")
    html = is_html(result.content_type, head)
    if html:
        if is_verification_page(head):
            raise RequestFailure("access or verification page detected", blocked=True)
        if not expected_html:
            raise RequestFailure("unexpected HTML for a static asset", blocked=True)
    elif require_html:
        raise RequestFailure("response is not HTML")

    size = len(head)
    if size > limit:
        raise RequestFailure(f"response exceeds {limit} byte limit")
    yield head
    for chunk in chunks:
        size += len(chunk)
        if size > limit:
            raise RequestFailure(f"response exceeds {limit} byte limit")
        yield chunk
    if expected_size is not None and size != expected_size:
        raise RequestFailure(f"Content-Length mismatch: expected {expected_size}, received {size}")
