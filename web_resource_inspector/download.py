from concurrent.futures import ThreadPoolExecutor
import logging
import re
from urllib.parse import unquote, urlsplit

from .config import Settings
from .http import HTTPClient, HTTPResult, checked_body, is_html
from .identify import identify
from .manifest import Resource, ResourceManifest
from .storage import BlobStore, Fingerprint, ReceiptStore, file_fingerprint


LOGGER = logging.getLogger(__name__)


class DownloadManager:
    def __init__(self, settings: Settings, client: HTTPClient, store: BlobStore, *, refresh: bool = False):
        self.settings = settings
        self.client = client
        self.store = store
        self.receipts = ReceiptStore(store.root)
        self.refresh = refresh

    def run(self, manifest: ResourceManifest) -> None:
        jobs = list(manifest.resources.values())
        with ThreadPoolExecutor(max_workers=self.settings.max_concurrent) as pool:
            for resource in pool.map(self.download, jobs):
                LOGGER.info("resource %s %s%s", resource.status, resource.url,
                            f" ({resource.reason})" if resource.reason else "")
        manifest.mark_duplicates()

    def from_cache(self, resource: Resource, expected_html: bool) -> bool:
        receipt = self.receipts.read(resource.id)
        if not receipt:
            return False
        digest = receipt.get("sha256")
        http = receipt.get("http")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or not isinstance(http, dict):
            return False
        if http.get("content_type") is not None and not isinstance(http["content_type"], str):
            return False
        redirects = http.get("redirects")
        if not isinstance(redirects, list) or not all(isinstance(hop, dict) for hop in redirects):
            return False
        visited = [http.get("requested_url"), http.get("final_url"), *(hop.get("url") for hop in redirects)]
        if (
            visited[0] != resource.url or len(redirects) > self.settings.max_redirects
            or not all(isinstance(url, str) and self.settings.allows(url) for url in visited)
        ):
            return False
        path = self.store.blob(digest)
        try:
            size = path.stat().st_size
            if size > self.settings.max_download_bytes or size != receipt.get("size_bytes"):
                return False
            value = file_fingerprint(path)
        except OSError:
            return False
        if value.sha256 != digest or value.size != size:
            return False
        if not expected_html and is_html(http.get("content_type"), value.sample):
            return False
        self.record(resource, path.relative_to(self.store.root).as_posix(), value, "cached", http)
        return True

    def download(self, resource: Resource) -> Resource:
        url = resource.url
        if not resource.domain:
            resource.status = "skipped"
            resource.reason = "local reference excluded from HTTP download"
            return resource
        if not self.settings.allows(url):
            resource.status = "blocked"
            resource.reason = "hostname outside allowlist"
            return resource
        expected_html = resource.resource_type in {"iframe", "html"}
        if not self.refresh and self.from_cache(resource, expected_html):
            return resource
        result = HTTPResult(url)
        def store_response(response):
            data = checked_body(response, result, self.settings.max_download_bytes, expected_html=expected_html)
            return self.store.store(data)

        artifact = self.client.get(result, store_response, allows=self.settings.allows)
        resource.http = result.to_dict()
        if result.error:
            resource.reason = result.error
            resource.status = "blocked" if result.blocked else "failed"
            if self.receipts.read(resource.id):
                try:
                    self.receipts.save(resource.id, {"status": resource.status, "http": resource.http})
                except OSError as exc:
                    LOGGER.warning("could not invalidate cache for %s: %s", resource.url, exc)
            return resource
        path, value = artifact
        self.record(resource, path, value, "downloaded", resource.http)
        try:
            self.receipts.save(resource.id, {"sha256": value.sha256, "size_bytes": value.size, "http": resource.http})
        except OSError as exc:
            resource.reason = f"downloaded and verified, cache receipt write failed: {exc}"
        return resource

    @staticmethod
    def record(resource: Resource, path: str, value: Fingerprint, status: str, http: dict) -> None:
        name = unquote(urlsplit(http["final_url"]).path)
        detected = identify(value.sample, name, value.size)
        resource.local_path = path
        resource.sha256 = value.sha256
        resource.size_bytes = value.size
        resource.status = status
        resource.http = http
        resource.detected_format = detected.format
        resource.features = {**detected.features, "detected_type": detected.resource_type}
        if resource.resource_type in {"other", "unknown"}:
            resource.resource_type = detected.resource_type
