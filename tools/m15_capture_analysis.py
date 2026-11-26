"""Offline M1.5 Fiddler inventories. Run as a module from the project root."""

import argparse
import base64
from collections import Counter, defaultdict
import csv
from datetime import datetime
import gzip
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree
import zipfile
import zlib

from PIL import Image, ImageDraw, ImageFont, ImageOps

from web_resource_inspector.identify import identify


GAME = "casino-wbgame.jiligames.com"
SITE = {"jiligames.com", "wbgame.jlfafafa3.com"}
SERVICES = {"uat-fish.jlfafafa1.com", "uat-wb-api.jiligames.com", "uat-wbwebapi.jlfafafa2.com"}


def group(host, path):
    if host == GAME:
        if path.startswith("/197/"):
            return "game_197"
        if path.startswith("/annin/"):
            return "game_shared"
        return "game_support"
    if host in SITE:
        return "official_site"
    if host in SERVICES:
        return "game_service"
    return "background"


def report_path(path):
    # The WebSocket handshake includes a session-like identifier in a path segment.
    return re.sub(r"(/ws/)[^/]+", r"\1[omitted]", path, flags=re.I)


def digest(data):
    return sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_csv(path, rows):
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, columns)
        writer.writeheader()
        writer.writerows(rows)


def media_type(value):
    return (value or "").partition(";")[0].strip().lower()


def transport_state(method, status):
    if method == "CONNECT":
        return "proxy_tunnel" if 200 <= status < 300 else "proxy_failure"
    if status == 101:
        return "protocol_upgrade"
    if method == "HEAD" or status in {204, 205, 304}:
        return "no_body_expected"
    if status == 206:
        return "partial_by_http"
    if 300 <= status < 400:
        return "redirect"
    return "response"


def body_variants(content):
    value = content.get("text")
    if not isinstance(value, str):
        return "", {}
    if content.get("encoding") == "base64":
        return "base64", {"binary": base64.b64decode(value, validate=True)}
    if content.get("encoding"):
        raise ValueError("unsupported HAR encoding")
    mime = content.get("mimeType") or ""
    match = re.search(r"charset\s*=\s*[\"']?([\w.-]+)", mime, re.I)
    encodings = dict.fromkeys(["utf-8", match[1].lower()] if match else ["utf-8"])
    variants = {}
    for encoding in encodings:
        try:
            variants[encoding] = value.encode(encoding)
        except (LookupError, UnicodeError):
            continue
    return "text", variants


def decode_content_coding(data, encoding):
    if encoding == "gzip":
        return gzip.decompress(data)
    if encoding == "deflate":
        return zlib.decompress(data)
    if encoding == "br":
        command = ["node", "-e", "process.stdout.write(require('node:zlib').brotliDecompressSync(require('node:fs').readFileSync(0)))"]
        return subprocess.run(command, input=data, capture_output=True, check=True, timeout=15).stdout
    return None


def start_order(value):
    # Fiddler writes seven fractional digits. Python 3.10 accepts up to six.
    stamp, separator, rest = value.partition(".")
    if not separator:
        return datetime.fromisoformat(value), ""
    fraction = re.match(r"\d+", rest)[0]
    return datetime.fromisoformat(stamp + "." + fraction.ljust(6, "0")[:6] + rest[len(fraction):]), fraction[6:]


def load_har(source):
    capture = source.read_bytes()
    log = json.loads(capture)["log"]
    rows = []
    for number, entry in enumerate(log["entries"], 1):
        url = urlsplit(entry["request"]["url"])
        host, path = url.hostname or "", unquote(url.path)
        method = entry["request"]["method"]
        response = entry["response"]
        content = response["content"]
        status = response["status"]
        mime = content.get("mimeType") or ""
        headers = {item["name"].lower(): item["value"] for item in response.get("headers", [])}
        expected = content.get("size", -1)
        error = None
        try:
            encoding, variants = body_variants(content)
        except ValueError as exc:
            encoding, variants, error = content.get("encoding"), {}, str(exc)
        original = next(iter(variants.values()), None)
        transport_coding = headers.get("content-encoding", "")
        decoded = None
        if encoding == "base64" and original and len(original) == response.get("bodySize") and len(original) != expected:
            try:
                decoded = decode_content_coding(original, transport_coding)
            except (OSError, EOFError, zlib.error, subprocess.SubprocessError):
                pass
        candidates = {digest(data): (len(data), charset) for charset, data in variants.items()}
        size, charset = next(iter(candidates.values()), (None, None))
        if decoded is not None:
            normalized_digest = digest(decoded)
            size, charset = len(decoded), f"decoded_{transport_coding}"
            candidates[normalized_digest] = size, charset
        else:
            normalized_digest = next(iter(candidates), None)
        transport = transport_state(method, status)
        if error:
            body = "invalid_encoding"
        elif not variants:
            body = "absent_expected_nonempty" if isinstance(expected, int) and expected > 0 else "absent"
        elif expected in {length for length, _ in candidates.values()}:
            body = "length_matches_after_decode" if decoded is not None and len(decoded) == expected else "length_matches"
        elif expected is None or expected < 0:
            body = "size_unknown"
        elif encoding == "text":
            body = "text_length_differs"
        else:
            body = "binary_length_differs"
        rows.append({
            "entry": number, "started": entry["startedDateTime"], "method": method, "status": status,
            "host": host, "path": path, "has_query": bool(url.query), "scope": group(host, path),
            "mime": media_type(mime or headers.get("content-type")), "reported_mime": mime,
            "content_encoding": transport_coding,
            "content_size": expected, "wire_body_size": response.get("bodySize"),
            "duration_ms": entry.get("time"), "transport": transport,
            "har_encoding": encoding, "har_body_status": body, "har_bytes": size,
            "har_charset": charset, "har_sha256": normalized_digest,
            "har_export_bytes": len(original) if original is not None else None, "_candidates": candidates,
        })
    rows.sort(key=lambda row: (*start_order(row["started"]), row["entry"]))
    return rows, {"bytes": len(capture), "sha256": digest(capture), "creator": log.get("creator", {})}


def path_keys(path):
    translated = re.sub(r'[:*?<>"|]', "-", path)
    return {translated, translated.rstrip("/"), translated.rstrip("/") + "/index.html"}


def raw_records(root):
    rows = []
    for file in sorted(root.rglob("*")):
        if not file.is_file():
            continue
        relative = file.relative_to(root).as_posix()
        host, _, path = relative.partition("/")
        data = file.read_bytes()
        canonical = re.sub(r"\[\d+\](?=\.[^./]+$|$)", "", path)
        rows.append({"raw_path": relative, "host": host, "path": "/" + canonical,
                     "scope": group(host, "/" + path), "bytes": len(data), "sha256": digest(data),
                     "head_hex": data[:20].hex(), "_file": file})
    return rows


def map_records(har, raw):
    by_path, by_hash = defaultdict(list), defaultdict(list)
    used = Counter()
    for row in raw:
        by_path[row["host"], row["path"]].append(row)
        by_hash[row["host"], row["sha256"]].append(row)
    for h in har:
        if h["transport"] in {"proxy_tunnel", "proxy_failure", "no_body_expected", "protocol_upgrade"}:
            h["mapping"] = "not_applicable"
            continue
        if h["har_bytes"] == 0 and h["content_size"] == 0:
            h["mapping"] = "empty_response"
            continue
        candidate_paths = path_keys(h["path"])
        peers = sorted((row for path in candidate_paths for row in by_path[h["host"], path]),
                       key=lambda row: row["raw_path"])
        hashes = h["_candidates"]
        matching = [row for row in peers if row["sha256"] in hashes]
        sized = [row for row in peers if row["bytes"] == h["content_size"]]
        hash_only = {row["raw_path"]: row for hash_value in hashes if hashes[hash_value][0]
                     for row in by_hash[h["host"], hash_value]}
        match = None
        if matching:
            match = min(matching, key=lambda row: used[row["raw_path"]])
            method = "path_and_sha256"
        elif len(hash_only) == 1 and not peers:
            match, = hash_only.values()
            method = "unique_host_sha256"
        elif len(sized) == 1:
            match, = sized
            method = "path_and_size"
        elif len(peers) == 1:
            match, = peers
            method = "path_only"
        else:
            method = "ambiguous" if peers else "raw_missing"
        h["mapping"] = method
        if match:
            used[match["raw_path"]] += 1
            match.setdefault("_har", []).append(h)
            h.update(raw_path=match["raw_path"], raw_bytes=match["bytes"], raw_sha256=match["sha256"])
            if match["sha256"] in hashes:
                h["har_bytes"], h["har_charset"] = hashes[match["sha256"]]
                h["har_sha256"] = match["sha256"]
                h["body_comparison"] = "identical"
            elif h["har_body_status"].startswith("absent"):
                h["body_comparison"] = "har_body_missing"
            else:
                h["body_comparison"] = "body_differs"
            h["raw_size_check"] = "matches" if match["bytes"] == h["content_size"] else "differs"
        elif peers:
            h["raw_candidates"] = " | ".join(row["raw_path"] for row in peers)


def probe_audio(file):
    command = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
               "stream=codec_name,channels,sample_rate:format=duration", "-of", "json", str(file)]
    result = subprocess.run(command, capture_output=True, timeout=30)
    metadata = json.loads(result.stdout or b"{}")
    stream = next(iter(metadata.get("streams", [])), {})
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(file),
                              "-map", "0:a:0", "-f", "null", "-"], capture_output=True, timeout=30)
    return {"audio_codec": stream.get("codec_name"), "audio_channels": stream.get("channels"),
            "audio_sample_rate": stream.get("sample_rate"), "duration_seconds": metadata.get("format", {}).get("duration"),
            "validation": "full_audio_decode" if decoded.returncode == 0 and stream else "decode_failed"}


def raw_kind(data, filename, mime):
    if not data:
        return "empty", "empty", "zero_bytes"
    if data.startswith(b"Cr24"):
        return "archive", "crx", "magic"
    if data.startswith((b"\xabKTX 11", b"\xabKTX 20", b"\x13\xab\xa1\x5c", b"DDS ", b"PKM ", b"PVR\x03")):
        return "compressed_texture", "gpu_container", "magic"
    if data.startswith(b"glTF"):
        return "model_3d", "glb", "magic"
    if data.startswith(b"CCON"):
        return "cocos_serialization", "cconb", "magic"
    inferred = identify(data[:65536], filename, len(data))
    raw_json = re.sub(rb"^\)\]\}'\r?\n", b"", data, count=1)
    if raw_json.lstrip().startswith((b"{", b"[")) or "json" in mime:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict) and {"asset", "meshes"} <= parsed.keys() and isinstance(parsed["asset"], dict):
                return "model_3d", "gltf", "json_schema"
            return "json", "json", "whole_document"
        except (ValueError, RecursionError):
            pass
    if inferred.features["method"] == "signature":
        return inferred.resource_type, inferred.format, "magic"
    if mime in {"text/javascript", "application/javascript"} or data.startswith(b"System.register("):
        return "javascript", "javascript", "mime/content"
    if mime in {"text/html", "text/css", "image/svg+xml"}:
        kind, fmt = {"text/html": ("html", "html"), "text/css": ("css", "css"),
                     "image/svg+xml": ("image", "svg")}[mime]
        return kind, fmt, "mime/content"
    if mime in {"application/x-protobuf", "application/x-protobuffer"}:
        return "other", "protobuf", "reported_mime"
    return inferred.resource_type, inferred.format, inferred.features["method"]


def classify_raw(raw):
    for row in raw:
        file = row["_file"]
        data = file.read_bytes()
        references = row.get("_har", [])
        mime = next((ref["mime"] for ref in references if ref["mime"]), "")
        kind, fmt, evidence = raw_kind(data, file.name, mime)
        row.update(kind=kind, format=fmt, evidence=evidence, mime=mime, validation="unverified",
                   har_entries=" ".join(str(ref["entry"]) for ref in references),
                   har_usable_body=any(ref.get("body_comparison") == "identical" for ref in references))
        try:
            if kind == "image" and fmt == "svg":
                svg = ElementTree.fromstring(data)
                if svg.tag.rsplit("}", 1)[-1] != "svg":
                    raise ValueError("root is not svg")
                row.update(validation="svg_xml", width=svg.get("width"), height=svg.get("height"),
                           view_box=svg.get("viewBox"))
            elif kind == "image":
                with Image.open(BytesIO(data)) as image:
                    image.verify()
                with Image.open(BytesIO(data)) as image:
                    image.load()
                    channel = "A" in image.getbands() or "transparency" in image.info
                    transparent = bool(channel and image.convert("RGBA").getchannel("A").getextrema()[0] < 255)
                    row.update(format=image.format.lower(), validation="image_verify_and_decode",
                               width=image.width, height=image.height, mode=image.mode,
                               alpha_channel=channel, transparent_pixels=transparent)
            elif kind == "audio":
                row.update(probe_audio(file))
            elif fmt == "zip":
                with zipfile.ZipFile(BytesIO(data)) as archive:
                    invalid = archive.testzip()
                    row.update(validation="zip_crc_ok" if invalid is None else "invalid",
                               zip_members=len(archive.infolist()))
            elif fmt == "gzip":
                row.update(validation="gzip_crc_ok", expanded_bytes=len(gzip.decompress(data)))
            elif fmt == "wasm":
                command = ["node", "-e", "process.exitCode=Number(!WebAssembly.validate(require('node:fs').readFileSync(0)))"]
                result = subprocess.run(command, input=data, capture_output=True, timeout=15)
                row.update(validation="wasm_validate" if result.returncode == 0 else "invalid")
            elif kind == "json":
                parsed = json.loads(re.sub(rb"^\)\]\}'\r?\n", b"", data, count=1))
                row.update(validation="whole_json_parse", json_root=type(parsed).__name__,
                           json_items=len(parsed) if isinstance(parsed, (list, dict)) else None)
        except (OSError, ValueError, SyntaxError, subprocess.TimeoutExpired, ElementTree.ParseError,
                zipfile.BadZipFile, EOFError) as exc:
            row.update(validation="invalid_or_unverified", validation_error=str(exc))


def by_bytes(rows, key, value):
    result = defaultdict(lambda: {"count": 0, "bytes": 0, "min_bytes": None, "max_bytes": None})
    for row in rows:
        bucket = result[row[key] or "(missing)"]
        bucket["count"] += 1
        length = row.get(value)
        if length is not None and length >= 0:
            bucket["bytes"] += length
            bucket["min_bytes"] = length if bucket["min_bytes"] is None else min(length, bucket["min_bytes"])
            bucket["max_bytes"] = length if bucket["max_bytes"] is None else max(length, bucket["max_bytes"])
    return dict(sorted(result.items()))


def make_sheet(raw, destination):
    rows = [row for row in raw if row["scope"] in {"game_197", "game_shared", "game_support"}
            and row["validation"] == "image_verify_and_decode"]
    if not rows:
        return
    width, height, cols = 192, 168, 6
    canvas = Image.new("RGB", (cols * width, ((len(rows) + cols - 1) // cols) * height + 55), "#142236")
    draw = ImageDraw.Draw(canvas)
    title, label = ImageFont.load_default(size=21), ImageFont.load_default(size=13)
    draw.text((14, 14), "ColorGame runtime images  |  Raw Files", font=title, fill="#f2f6fd")
    for index, row in enumerate(rows, 1):
        left, top = ((index - 1) % cols) * width, ((index - 1) // cols) * height + 50
        draw.rounded_rectangle((left + 4, top + 3, left + width - 5, top + height - 5),
                               7, fill="#22344a")
        with Image.open(row["_file"]) as image:
            thumb = ImageOps.contain(image.convert("RGBA"), (176, 112), Image.Resampling.LANCZOS)
            origin = left + (width - thumb.width) // 2, top + 6 + (112 - thumb.height) // 2
            canvas.paste(thumb, origin, thumb)
        section = row["path"].split("/")
        bundle = section[section.index("assets") + 1] if "assets" in section and len(section) > section.index("assets")+1 else row["scope"]
        draw.text((left + 9, top + 122), f"{index:03d}  {bundle}  {row['width']}x{row['height']}",
                  font=label, fill="#f2f6fd")
        draw.text((left + 9, top + 140), f"{row['format'].upper()}  {'alpha' if row['transparent_pixels'] else 'opaque'}  {row['sha256'][:8]}",
                  font=label, fill="#c8dafa")
        row["contact_sheet_id"] = index
    canvas.save(destination)


def analyze(source, root, out):
    out.mkdir(parents=True, exist_ok=True)
    har, source_info = load_har(source)
    raw = raw_records(root)
    map_records(har, raw)
    classify_raw(raw)
    make_sheet(raw, out / "game-contact-sheet.png")
    groups = defaultdict(list)
    for row in raw:
        groups[row["sha256"]].append(row)
    duplicates = [{"sha256": sha, "bytes": rows[0]["bytes"], "paths": [row["raw_path"] for row in rows]}
                  for sha, rows in groups.items() if len(rows) > 1]
    scopes = sorted(set(row["scope"] for row in har + raw))
    coverage = {}
    for scope in scopes + ["all"]:
        network = [row for row in har if scope == "all" or row["scope"] == scope]
        disk = [row for row in raw if scope == "all" or row["scope"] == scope]
        resources = [row for row in network if row["method"] != "CONNECT"]
        coverage[scope] = {
            "har_entries": len(network), "asset_and_http_entries": len(resources),
            "status_http_without_connect": Counter(row["status"] for row in resources),
            "body_states_without_connect": Counter(row["har_body_status"] for row in resources),
            "body_encodings_without_connect": Counter(row["har_encoding"] or "(missing)" for row in resources),
            "har_body_bytes_without_connect": sum(row["har_bytes"] or 0 for row in resources),
            "har_export_represented_bytes_without_connect": sum(row["har_export_bytes"] or 0 for row in resources),
            "har_decoded_declared_bytes_without_connect": sum(max(row["content_size"] or 0, 0) for row in resources),
            "charged_missing_decoded_bytes": sum(max(row["content_size"] or 0, 0) for row in resources
                                                 if row["har_body_status"] == "absent_expected_nonempty"),
            "mappings": Counter(row["mapping"] for row in network),
            "comparisons": Counter(row.get("body_comparison", "not_compared") for row in resources),
            "raw_files": len(disk), "raw_bytes": sum(row["bytes"] for row in disk),
            "raw_without_har_mapping": sum(not row.get("_har") for row in disk),
            "raw_with_har_but_no_identical_body": sum(bool(row.get("_har")) and not row["har_usable_body"] for row in disk),
            "raw_kinds": by_bytes(disk, "kind", "bytes"),
        }
    summary = {
        "input_har": source_info, "input_raw": root.name,
        "status_all": Counter(row["status"] for row in har), "method": Counter(row["method"] for row in har),
        "observed_first": har[0]["started"], "observed_last": har[-1]["started"],
        "by_host_decoded_har": by_bytes(har, "host", "har_bytes"),
        "by_host_raw": by_bytes(raw, "host", "bytes"), "by_mime_decoded_har": by_bytes(har, "mime", "har_bytes"),
        "by_mime_no_connect": by_bytes([row for row in har if row["method"] != "CONNECT"], "mime", "har_bytes"),
        "scope_coverage": coverage, "validations": Counter(row["validation"] for row in raw),
        "raw_duplicate_groups": len(duplicates), "raw_duplicate_files_beyond_first": len(raw) - len(groups),
        "raw_duplicate_bytes_beyond_first": sum(item["bytes"] * (len(item["paths"]) - 1) for item in duplicates),
    }
    write_json(out / "capture-summary.json", summary)
    write_json(out / "raw-duplicates.json", duplicates)
    write_csv(out / "har-timeline.csv", [
        {**{key: value for key, value in row.items() if not key.startswith("_")}, "path": report_path(row["path"])}
        for row in har
    ])
    write_csv(out / "raw-inventory.csv", [{key: value for key, value in row.items() if not key.startswith("_")} for row in raw])
    write_csv(out / "game-image-index.csv", [{key: row[key] for key in (
        "contact_sheet_id", "raw_path", "width", "height", "format", "alpha_channel", "transparent_pixels", "sha256")}
        for row in raw if "contact_sheet_id" in row])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
    parser.add_argument("raw", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    analyze(args.har, args.raw, args.output)
