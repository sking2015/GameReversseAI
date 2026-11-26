import base64
import hashlib
import json
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urldefrag, urlsplit

from .config import Settings, web_domain
from .http import BLOCKED_STATUSES, is_html, is_verification_page
from .identify import extension_type, hinted_type, identify
from .manifest import Reference, Resource, ResourceManifest
from .storage import BlobStore


# Multiple observations of the same URL may include redirects or cache hits with no body.
PREFERENCE = {
    "skipped": 0, "redirected": 0, "discovered": 1,
    "unavailable": 2, "failed": 3, "blocked": 4, "captured": 5,
}


def read_capture(source: Path, limit: int) -> tuple[list, dict]:
    with source.open("rb") as file:
        raw = file.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"HAR exceeds {limit} byte limit")
    data = json.loads(raw)
    log = data.get("log") if isinstance(data, dict) else None
    entries = log.get("entries") if isinstance(log, dict) else None
    if not isinstance(entries, list):
        raise ValueError("HAR must contain a log.entries array")
    return entries, {
        "source": str(source), "status": "analyzed",
        "size_bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
    }


def response_body(content: dict, limit: int) -> tuple[bytes, str]:
    value = content.get("text")
    if not isinstance(value, str):
        raise ValueError("response body absent from HAR")
    encoding = content.get("encoding")
    if encoding == "base64":
        if len(value) > ((limit + 2) // 3) * 4:
            raise ValueError(f"response body exceeds {limit} byte limit")
        try:
            body = base64.b64decode(value, validate=True)
        except ValueError as exc:
            raise ValueError("invalid base64 response body") from exc
        size = content.get("size")
        if type(size) is int and size >= 0 and len(body) != size:
            raise ValueError(f"HAR content size mismatch: expected {size}, decoded {len(body)}")
        representation = "base64"
    elif encoding is None or encoding == "":
        body = value.encode("utf-8")
        representation = "utf-8 text"
    else:
        raise ValueError("unsupported HAR body encoding")
    if len(body) > limit:
        raise ValueError(f"response body exceeds {limit} byte limit")
    return body, representation


def classify_response(resource: Resource, status: int | None, response: dict,
                      content: dict, settings: Settings | None, store: BlobStore,
                      mime: str, filename: str) -> tuple[str, str | None]:
    if settings and not settings.allows(resource.url):
        return "blocked", "hostname outside allowlist"
    headers = response.get("headers")
    challenge = isinstance(headers, list) and any(
        isinstance(header, dict) and str(header.get("name", "")).lower() == "cf-mitigated"
        and str(header.get("value", "")).lower() == "challenge"
        for header in headers
    )
    if status in BLOCKED_STATUSES or challenge:
        return "blocked", "verification challenge" if challenge else f"HTTP {status}"
    if status in {None, 0, 206, 304}:
        return "unavailable", f"no complete response body for HTTP {status or 'unknown'}"
    if status in {204, 205}:
        return "skipped", f"HTTP {status} is a no-content response"
    if 300 <= status < 400:
        return "redirected", f"HTTP {status} redirected; destination is indexed separately if present"
    if not 200 <= status < 300:
        return "failed", f"HTTP {status}"
    if settings is None:
        return "discovered", None
    if content.get("text") is None:
        return "unavailable", "response body absent from HAR"
    try:
        body, representation = response_body(content, settings.max_download_bytes)
        expected_kind = extension_type(filename)
        binary_media = resource.resource_type in {"image", "audio", "video", "font", "archive"}
        is_svg = mime.partition(";")[0].strip().lower() == "image/svg+xml" or filename.lower().endswith(".svg")
        if representation == "utf-8 text" and binary_media and not is_svg:
            return "unavailable", "binary response body lacks base64 encoding in HAR"
        head = body[:32768]
        if is_html(mime, head):
            if is_verification_page(head):
                return "blocked", "access or verification page detected"
            if expected_kind not in {"html", "unknown"}:
                return "blocked", "unexpected HTML for a static asset"
        path, value = store.store([body])
    except (ValueError, OSError) as exc:
        return "failed", str(exc)
    detected = identify(value.sample, filename, value.size)
    resource.local_path = path
    resource.size_bytes = value.size
    resource.sha256 = value.sha256
    resource.detected_format = detected.format
    resource.features.update(detected.features, detected_type=detected.resource_type,
                             capture_representation=representation)
    if resource.resource_type == "unknown":
        resource.resource_type = detected.resource_type
    return "captured", None


def import_capture(source: Path, output: Path, settings: Settings, *, extract: bool) -> ResourceManifest:
    entries, document = read_capture(source, settings.max_har_bytes)
    manifest = ResourceManifest(str(source), "extract-har" if extract else "import-har")
    manifest.documents.append(document)
    store = BlobStore(output)
    ignored = 0
    for number, entry in enumerate(entries, 1):
        request = entry.get("request") if isinstance(entry, dict) else None
        response = entry.get("response") if isinstance(entry, dict) else None
        raw_url = request.get("url") if isinstance(request, dict) else None
        if (not isinstance(raw_url, str) or not web_domain(raw_url)
                or request.get("method") != "GET" or not isinstance(response, dict)):
            ignored += 1
            continue
        url, _ = urldefrag(raw_url)
        status = response.get("status")
        status = status if type(status) is int else None
        content = response.get("content")
        content = content if isinstance(content, dict) else {}
        mime = content.get("mimeType")
        mime = mime if isinstance(mime, str) else ""
        kind = hinted_type(url, mime)
        filename = unquote(PurePosixPath(urlsplit(url).path).name)
        reference = Reference(str(source), "har.response", f"log.entries[{number - 1}]", resource_type=kind)
        resource = manifest.add(url, kind, url=url, reference=reference)
        if resource.status == "captured":
            continue
        outcome, reason = classify_response(resource, status, response, content,
                                            settings if extract else None, store, mime, filename)
        if resource.http is None or PREFERENCE[outcome] >= PREFERENCE[resource.status]:
            resource.status, resource.reason = outcome, reason
            resource.http = {"requested_url": url, "status_code": status, "content_type": mime or None}
            if filename:
                resource.features["original_filename"] = filename
    document.update(entries=len(entries), ignored_entries=ignored)
    manifest.mark_duplicates()
    return manifest
