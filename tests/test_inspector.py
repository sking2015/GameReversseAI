import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.local_site import APP, PNG, UNKNOWN
from web_resource_inspector.__main__ import main
from web_resource_inspector.config import load_settings
from web_resource_inspector.html import analyze_html
from web_resource_inspector.http import HTTPClient
from web_resource_inspector.identify import identify
from web_resource_inspector.manifest import ResourceManifest


REPORTS = {"resource-manifest.json", "domain-summary.json", "download-report.json", "analysis-report.md"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def resources(output):
    report = read_json(output / "resource-manifest.json")
    return {urlsplit(item["url"]).path if item["url"] else Path(item["local_path"]).name: item
            for item in report["resources"]}


def download(site, output, source="/go", extra=()):
    return main(["inspect", site.url + source, "--download", "--allow-domain", "127.0.0.1",
                 "--out", str(output), "--rate", "200", *extra])


def test_probe_get_redirect_and_headers(site):
    with HTTPClient(load_settings(requests_per_second=200)) as client:
        result = client.probe(site.url + "/go")
    assert result.status_code == 200
    assert result.final_url == site.url + "/site/index.html"
    assert result.headers["x-example"] == ["first", "second"]
    assert result.content_type == "text/html; charset=utf-8"
    assert result.content_length > 0
    assert result.elapsed_ms > 0
    assert result.error is None
    assert result.redirects[0]["location"] == "/site/index.html"


@pytest.mark.parametrize(("path", "code", "blocked", "message"), [
    ("/forbidden", 403, True, "HTTP 403"),
    ("/missing", 404, False, "HTTP 404"),
    ("/slow", None, False, "timeout"),
])
def test_probe_failures(site, path, code, blocked, message):
    with HTTPClient(load_settings(timeout=0.08, requests_per_second=200)) as client:
        result = client.probe(site.url + path)
    assert result.status_code == code
    assert result.blocked is blocked
    assert message in result.error


def test_html_relative_base_and_declared_relationships():
    body = b"""<base href="../files/">
    <script src="./app.js#ref"></script><link rel="modulepreload" href="app.js">
    <link rel="stylesheet" href="/style.css"><link rel="canonical" href="/ignore">
    <picture><source srcset="data:image/png;base64,AAAA 1x, //cdn.example/photo.avif 2x"></picture>
    <audio><source src="sound" type="audio/ogg"></audio>
    <video src="movie" poster="preview.png"><track src="subtitle.vtt"></video>
    <iframe src="frame"></iframe><object data="document.pdf"></object>
    <a download href="archive.zip">archive</a>
    <style>@import "more.css"; @font-face{src:url("font")} @media screen{p{background:url("bg.png")}}</style>
    <div style="background: url('image two.png')"></div>
    <meta property="og:image" content="social.png">
    """
    manifest = ResourceManifest("local.html", "inspect")
    base = analyze_html(body, "local.html", "https://example.test/a/b/page.html", manifest)
    assert base == "https://example.test/a/files/"
    found = {urlsplit(item.url).path.rsplit("/", 1)[-1]: item for item in manifest.resources.values()}
    assert {key: item.resource_type for key, item in found.items()} == {
        "app.js": "javascript", "style.css": "css", "photo.avif": "image", "sound": "audio",
        "movie": "video", "preview.png": "image", "subtitle.vtt": "text", "frame": "iframe",
        "document.pdf": "other", "archive.zip": "archive", "more.css": "css", "font": "font",
        "bg.png": "image", "image two.png": "image", "social.png": "image",
    }
    assert found["app.js"].url == "https://example.test/a/files/app.js"
    assert found["photo.avif"].domain == "cdn.example"
    assert [ref.relation for ref in found["app.js"].references] == ["script.src", "link.href[modulepreload]"]
    assert len(manifest.issues) == 1


def test_original_page_and_reports(tmp_path, capsys):
    page = Path(__file__).resolve().parents[1] / "page.html"
    assert main(["inspect", str(page), "--out", str(tmp_path)]) == 0
    assert "4 indexed (discovered=4, download disabled)" in capsys.readouterr().out
    assert REPORTS <= {path.name for path in tmp_path.iterdir()}
    manifest = read_json(tmp_path / "resource-manifest.json")
    document = manifest["documents"][0]
    assert (tmp_path / document["local_path"]).read_bytes() == page.read_bytes()
    summary = read_json(tmp_path / "domain-summary.json")
    assert summary["types"] == {"image": 2, "javascript": 1, "css": 1}
    assert len(summary["domains"]) == 1
    assert all(item["references"] for item in manifest["resources"])
    download_report = read_json(tmp_path / "download-report.json")
    assert download_report["executed"] is False
    assert download_report["indexed_resources"] == 4


def test_local_html_without_base_preserves_file_references(tmp_path):
    page = tmp_path / "offline.html"
    page.write_text('<base href="./assets/"><img src="my%20image.png">', encoding="utf-8")
    output = tmp_path / "reports"
    assert main(["inspect", str(page), "--out", str(output)]) == 0
    item, = read_json(output / "resource-manifest.json")["resources"]
    assert item["url"] == (tmp_path / "assets" / "my image.png").as_uri()
    assert Path(item["local_path"]) == tmp_path / "assets" / "my image.png"
    assert item["sha256"] is None


def test_download_deduplication_cache_and_repair(site, tmp_path):
    assert download(site, tmp_path) == 0
    first = resources(tmp_path)
    assert len(first) == 7
    assert all(item["status"] == "downloaded" for item in first.values())
    pixel = first["/site/assets/pixel.png"]
    assert pixel["sha256"] == hashlib.sha256(PNG).hexdigest()
    assert first["/site/assets/mirror.png"]["local_path"] == pixel["local_path"]
    assert first["/site/assets/mirror.png"]["duplicate_of"] == pixel["id"]
    assert first["/site/assets/redirect.png"]["duplicate_of"] == pixel["id"]
    script = first["/site/assets/app.js"]
    assert (tmp_path / script["local_path"]).read_bytes() == APP
    assert script["sha256"] == hashlib.sha256(APP).hexdigest()
    assert script["http"]["content_length"] != len(APP)
    assert first["/site/assets/unknown"]["resource_type"] == "unknown"
    assert "Unknown resources" in (tmp_path / "analysis-report.md").read_text(encoding="utf-8")
    assert download(site, tmp_path) == 0
    assert read_json(tmp_path / "download-report.json")["statuses"] == {"cached": 7}
    assert site.hits["/site/assets/app.js"] == 1
    (tmp_path / script["local_path"]).write_bytes(b"X" * len(APP))
    assert download(site, tmp_path) == 0
    assert read_json(tmp_path / "download-report.json")["statuses"] == {"downloaded": 1, "cached": 6}
    assert site.hits["/site/assets/app.js"] == 2
    assert (tmp_path / script["local_path"]).read_bytes() == APP


def test_download_blockers_and_interrupted_body(site, tmp_path):
    assert download(site, tmp_path, "/blockers.html", ["--timeout", "0.08"]) == 1
    jobs = resources(tmp_path)
    assert {name: item["status"] for name, item in jobs.items()} == {
        "/forbidden": "blocked", "/missing": "failed", "/slow": "failed",
        "/scope-redirect": "blocked", "/truncated": "failed", "/verification": "blocked",
        "/challenge-header": "blocked", "/unexpected-html": "blocked",
    }
    assert all(job["local_path"] is None for job in jobs.values())
    assert jobs["/scope-redirect"]["http"]["redirects"][0]["status_code"] == 302
    assert site.hits["/out-of-scope"] == 0
    assert len(list((tmp_path / "blobs").glob("*/*"))) == 1  # Only source HTML.
    assert not list((tmp_path / ".staging").iterdir())
    assert "hostname outside allowlist" in (tmp_path / "analysis-report.md").read_text(encoding="utf-8")


def test_allowlist_blocks_direct_requests_and_source_redirect(site, tmp_path):
    page = tmp_path / "local.html"
    page.write_text(f'<script src="http://localhost:{site.server_port}/out-of-scope"></script>', encoding="utf-8")
    out = tmp_path / "direct"
    assert main(["inspect", str(page), "--download", "--out", str(out)]) == 2
    assert main(["inspect", str(page), "--download", "--out", str(out), "--allow-domain", "127.0.0.1"]) == 1
    assert resources(out)["/out-of-scope"]["status"] == "blocked"
    assert download(site, tmp_path / "source", "/scope-redirect") == 1
    document, = read_json(tmp_path / "source" / "resource-manifest.json")["documents"]
    assert document["status"] == "blocked"
    assert site.hits["/out-of-scope"] == 0


def test_refresh_block_invalidates_previous_receipt(site, tmp_path):
    assert download(site, tmp_path) == 0
    site.deny_app = True
    assert download(site, tmp_path, extra=["--refresh"]) == 1
    assert download(site, tmp_path) == 1
    assert resources(tmp_path)["/site/assets/app.js"]["status"] == "blocked"


def test_cached_redirect_must_still_fit_current_allowlist(site, tmp_path):
    page = tmp_path / "local.html"
    page.write_text(f'<script src="{site.url}/scope-redirect"></script>', encoding="utf-8")
    output = tmp_path / "output"
    args = ["inspect", str(page), "--download", "--allow-domain", "127.0.0.1",
            "--rate", "200", "--out", str(output)]
    assert main([*args, "--allow-domain", "localhost"]) == 0
    assert resources(output)["/scope-redirect"]["status"] == "downloaded"
    assert main(args) == 1
    assert resources(output)["/scope-redirect"]["status"] == "blocked"
    assert site.hits["/out-of-scope"] == 1


def test_configured_body_and_redirect_limits(site, tmp_path):
    out = tmp_path / "output"
    config = tmp_path / "settings.json"
    config.write_text('{"max_redirects": 0, "max_download_bytes": 12}', encoding="utf-8")
    assert download(site, out, extra=["--config", str(config)]) == 1
    manifest = read_json(out / "resource-manifest.json")
    assert "redirect limit exceeded" in manifest["documents"][0]["reason"]
    assert site.hits["/site/index.html"] == 0
    assert download(site, out, "/site/index.html", ["--config", str(config)]) == 1
    assert "12 byte limit" in resources(out)["/site/assets/pixel.png"]["reason"]
    assert resources(out)["/site/assets/pixel.png"]["local_path"] is None


def test_rate_and_concurrency_bounds(site, tmp_path):
    page = tmp_path / "local.html"
    page.write_text("".join(f'<script src="{site.url}/delayed/{i}.js"></script>' for i in range(5)), encoding="utf-8")
    assert main(["inspect", str(page), "--download", "--allow-domain", "127.0.0.1",
                 "--rate", "20", "--concurrency", "2", "--out", str(tmp_path / "output")]) == 0
    assert len(site.starts) == 5
    assert 1 <= site.peak_active <= 2
    assert site.starts[-1] - site.starts[0] >= 0.18


@pytest.mark.parametrize(("payload", "filename", "kind"), [
    (PNG, "noext", "image"),
    (b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio.bin", "audio"),
    (b"\x00\x00\x00\x18ftypisom", "video.bin", "video"),
    (b"wOF2" + bytes(48), "font.bin", "font"),
    (b'{"fixture": true}', "config", "json"),
    ("自有测试文本".encode(), "readme", "text"),
    (APP, "script", "javascript"),
    (b"PK\x03\x04" + bytes(32), "archive", "archive"),
    (UNKNOWN, "opaque.bin", "unknown"),
])
def test_file_identification(payload, filename, kind):
    assert identify(payload, filename, len(payload)).resource_type == kind


def test_scan_keeps_sources_and_excludes_nested_output(tmp_path):
    (tmp_path / "a.bin").write_bytes(UNKNOWN)
    (tmp_path / "b.bin").write_bytes(UNKNOWN)
    (tmp_path / "data.json").write_text("{}", encoding="utf-8")
    out = tmp_path / "output"
    for _ in range(2):
        assert main(["scan", str(tmp_path), "--out", str(out)]) == 0
        items = resources(out)
        assert len(items) == 3
        assert items["b.bin"]["duplicate_of"] == items["a.bin"]["id"]
        assert items["a.bin"]["features"]["head_hex"] == UNKNOWN.hex()
        assert items["data.json"]["resource_type"] == "json"
    assert (tmp_path / "b.bin").read_bytes() == UNKNOWN
