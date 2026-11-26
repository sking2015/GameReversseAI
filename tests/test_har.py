import base64
import hashlib
import json

from tests.local_site import PNG
from web_resource_inspector.__main__ import main


def write_har(path, entries):
    path.write_text(json.dumps({"log": {"version": "1.2", "entries": entries}}), encoding="utf-8")


def entry(url, mime="image/png", body=None, *, status=200, method="GET", headers=None):
    content = {"mimeType": mime}
    if isinstance(body, bytes):
        content.update(text=base64.b64encode(body).decode("ascii"), encoding="base64", size=len(body))
    elif body is not None:
        content["text"] = body
    return {
        "request": {"method": method, "url": url, "headers": [{"name": "Cookie", "value": "private-value"}]},
        "response": {"status": status, "content": content, "headers": headers or []},
    }


def manifest(output):
    return json.loads((output / "resource-manifest.json").read_text(encoding="utf-8"))


def test_import_har_inventories_without_network_or_writing_bodies(tmp_path, capsys):
    capture = tmp_path / "runtime.har"
    url = "https://assets.example.test/texture.png"
    write_har(capture, [entry(url, body=PNG), entry("https://example.test/action", method="POST")])
    output = tmp_path / "out"
    assert main(["import-har", str(capture), "--out", str(output)]) == 0
    assert "1 indexed (discovered=1)" in capsys.readouterr().out
    data = manifest(output)
    resource, = data["resources"]
    assert (resource["url"], resource["resource_type"], resource["local_path"]) == (url, "image", None)
    assert data["documents"][0]["ignored_entries"] == 1
    assert data["documents"][0]["sha256"] == hashlib.sha256(capture.read_bytes()).hexdigest()
    assert not (output / "blobs").exists()
    assert "private-value" not in (output / "resource-manifest.json").read_text(encoding="utf-8")


def test_extract_har_preserves_media_bytes_and_reports_missing_bodies(tmp_path, capsys):
    capture = tmp_path / "runtime.har"
    host = "https://assets.example.test/"
    vector = '<svg xmlns="http://www.w3.org/2000/svg"><text>示例</text></svg>'
    write_har(capture, [
        entry(host + "texture.png", status=304),
        entry(host + "texture.png", body=PNG),
        entry(host + "mirror", "application/octet-stream", body=PNG),
        entry(host + "vector.svg", "image/svg+xml", vector),
        entry(host + "missing.png"),
        entry(host + "partial.png", body=PNG, status=206),
        entry(host + "blocked.png", body=PNG, status=403),
        entry(host + "auth", "text/html", "<html><title>Verify you are human</title></html>"),
        entry(host + "pack.wav", "audio/wav", "not a binary representation"),
        entry("https://outside.example.test/texture.png", body=PNG),
    ])
    output = tmp_path / "out"
    args = ["import-har", str(capture), "--out", str(output), "--extract"]
    assert main(args) == 2
    assert main([*args, "--allow-domain", "assets.example.test"]) == 1
    assert "captured=3" in capsys.readouterr().out
    indexed = {resource["url"]: resource for resource in manifest(output)["resources"]}
    texture = indexed[host + "texture.png"]
    assert texture["status"] == "captured"
    assert texture["http"]["status_code"] == 200
    assert len(texture["references"]) == 2
    assert texture["features"]["original_filename"] == "texture.png"
    assert texture["features"]["capture_representation"] == "base64"
    assert (output / texture["local_path"]).read_bytes() == PNG
    assert indexed[host + "mirror"]["duplicate_of"] == texture["id"]
    assert indexed[host + "mirror"]["resource_type"] == "image"
    svg = indexed[host + "vector.svg"]
    assert (output / svg["local_path"]).read_text(encoding="utf-8") == vector
    assert all(indexed[host + name]["status"] == "unavailable" for name in ("missing.png", "partial.png", "pack.wav"))
    assert all(indexed[host + name]["status"] == "blocked" for name in ("blocked.png", "auth"))
    assert indexed["https://outside.example.test/texture.png"]["status"] == "blocked"
    assert len(list((output / "blobs").glob("*/*"))) == 2
    report = json.loads((output / "download-report.json").read_text(encoding="utf-8"))
    assert report["executed"] is False
    assert report["capture_extraction"] == {"captured": 3, "unavailable": 3, "blocked": 3}


def test_har_reports_corrupt_inputs(tmp_path):
    capture = tmp_path / "runtime.har"
    output = tmp_path / "out"
    capture.write_text("{}", encoding="utf-8")
    args = ["import-har", str(capture), "--extract", "--allow-domain", "assets.example.test", "--out", str(output)]
    assert main(args) == 2
    bad = entry("https://assets.example.test/bad.png", body=PNG)
    bad["response"]["content"]["text"] = "!!=="
    truncated = entry("https://assets.example.test/truncated.png", body=PNG)
    truncated["response"]["content"]["size"] += 1
    write_har(capture, [bad, truncated])
    assert main(args) == 1
    errors = {item["reason"] for item in manifest(output)["resources"]}
    assert "invalid base64 response body" in errors
    assert any("HAR content size mismatch" in reason for reason in errors)
