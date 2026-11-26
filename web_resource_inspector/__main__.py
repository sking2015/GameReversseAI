"""Inspect declared web resources and inventory local files."""

import argparse
from collections import Counter
import json
import logging
from pathlib import Path
import re

from .config import load_settings, web_domain
from .download import DownloadManager
from .har import import_capture
from .html import analyze_html
from .http import HTTPClient, HTTPResult, checked_body
from .manifest import ResourceManifest
from .reports import make_reports
from .scan import scan_directory
from .storage import BlobStore


LOGGER = logging.getLogger("web_resource_inspector")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="web_resource_inspector", description=__doc__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", type=Path, help="JSON settings override")
    common.add_argument("--verbose", action="store_true")
    report = argparse.ArgumentParser(add_help=False, parents=[common])
    report.add_argument("--out", type=Path, default=Path("inspector-output"))
    network = argparse.ArgumentParser(add_help=False)
    network.add_argument("--timeout", type=float, help="HTTP connect/read/write/pool timeout in seconds")
    sub = root.add_subparsers(dest="command", required=True)
    probe = sub.add_parser("probe", parents=[common, network], help="report HTTP response metadata with GET")
    probe.add_argument("url")
    inspect = sub.add_parser("inspect", parents=[report, network], help="analyze a web URL or local HTML file")
    inspect.add_argument("source")
    inspect.add_argument("--base-url", help="original HTTP(S) document URL for a local HTML copy")
    inspect.add_argument("--download", action="store_true", help="download resources for which you have authorization")
    inspect.add_argument("--allow-domain", action="append", help="exact hostname, repeat for multiple hosts")
    inspect.add_argument("--concurrency", type=int)
    inspect.add_argument("--rate", type=float, help="maximum request starts per second")
    inspect.add_argument("--refresh", action="store_true", help="fetch again even if cached")
    har = sub.add_parser("import-har", parents=[report], help="index recorded HTTP resources from a local HAR")
    har.add_argument("capture", type=Path)
    har.add_argument("--extract", action="store_true", help="save response bodies already present in the HAR")
    har.add_argument("--allow-domain", action="append", help="exact authorized hostname for extraction")
    scan = sub.add_parser("scan", parents=[report], help="inventory a local directory")
    scan.add_argument("directory", type=Path)
    return root


def failed_document(manifest: ResourceManifest, document: dict, status: str, reason: str) -> None:
    LOGGER.warning("%s: %s", manifest.source, reason)
    document.update(status=status, reason=reason)
    manifest.issues.append({"source": manifest.source, "reason": reason, "status": status})


def inspect_source(args, settings, output: Path) -> ResourceManifest:
    manifest = ResourceManifest(args.source, "download" if args.download else "inspect")
    store = BlobStore(output)
    document = {"source": args.source}
    manifest.documents.append(document)
    encoding = None
    with HTTPClient(settings) as client:
        if re.match(r"^https?://", args.source, flags=re.I):
            result = HTTPResult(args.source)
            def read_document(response):
                chunks = checked_body(response, result, settings.max_html_bytes,
                                      expected_html=True, require_html=True)
                return b"".join(chunks), response.charset_encoding

            fetched = client.get(result, read_document, allows=settings.allows if args.download else None)
            document["http"] = result.to_dict()
            base = result.final_url
            if result.error:
                failed_document(manifest, document, "blocked" if result.blocked else "failed", result.error)
                return manifest
            body, encoding = fetched
        else:
            path = Path(args.source).resolve()
            base = args.base_url or path.as_uri()
            try:
                with path.open("rb") as file:
                    body = file.read(settings.max_html_bytes + 1)
                if len(body) > settings.max_html_bytes:
                    raise ValueError(f"HTML exceeds {settings.max_html_bytes} byte limit")
            except (ValueError, OSError) as exc:
                failed_document(manifest, document, "failed", str(exc))
                return manifest
        try:
            evidence, value = store.store([body])
        except OSError as exc:
            failed_document(manifest, document, "failed", str(exc))
            return manifest
        resolved_base = analyze_html(body, args.source, base, manifest, encoding)
        document.update(status="analyzed", base_url=resolved_base, local_path=evidence,
                        size_bytes=value.size, sha256=value.sha256)
        if args.download:
            DownloadManager(settings, client, store, refresh=args.refresh).run(manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    root = parser()
    args = root.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        settings = load_settings(args.config, timeout=getattr(args, "timeout", None),
                                 allowed_domains=getattr(args, "allow_domain", None),
                                 max_concurrent=getattr(args, "concurrency", None),
                                 requests_per_second=getattr(args, "rate", None))
        if args.command == "probe":
            with HTTPClient(settings) as client:
                result = client.probe(args.url)
            print(json.dumps(result.to_dict(), ensure_ascii=True, indent=2))
            return int(bool(result.error))
        output = args.out.resolve()
        if args.command == "inspect":
            if args.base_url and (not web_domain(args.base_url)
                                  or re.match(r"^https?://", args.source, flags=re.I)):
                raise ValueError("--base-url requires a local HTML source and a valid HTTP(S) URL")
            if args.download and not settings.allowed_domains:
                raise ValueError("--download requires an explicit hostname allowlist")
            if args.refresh and not args.download:
                raise ValueError("--refresh requires --download")
            manifest = inspect_source(args, settings, output)
        elif args.command == "import-har":
            if args.extract and not settings.allowed_domains:
                raise ValueError("--extract requires an explicit hostname allowlist")
            if args.allow_domain and not args.extract:
                raise ValueError("--allow-domain requires --extract for HAR input")
            manifest = import_capture(args.capture.resolve(), output, settings, extract=args.extract)
        else:
            source = args.directory.resolve()
            if source == output:
                raise ValueError("--out must differ from the scan directory")
            manifest = ResourceManifest(str(source), "scan")
            scan_directory(source, output, manifest)
        make_reports(manifest, output)
        statuses = Counter(resource.status for resource in manifest.resources.values())
        counts = ", ".join(f"{status}={count}" for status, count in sorted(statuses.items()))
        if manifest.operation == "inspect":
            counts = f"{counts}, download disabled" if counts else "download disabled"
        print(f"{len(manifest.resources)} indexed ({counts or 'none'}) | {output}")
        failures = {"blocked", "failed"}
        if manifest.operation == "extract-har":
            failures.add("unavailable")
        return int(any(issue.get("status") in failures for issue in manifest.issues)
                   or any(status in failures for status in statuses))
    except (ValueError, OSError) as exc:
        LOGGER.error("%s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
