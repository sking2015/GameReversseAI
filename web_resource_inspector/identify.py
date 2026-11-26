import codecs
from dataclasses import dataclass
import json
import mimetypes
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit


SAMPLE_BYTES = 65536
EXTENSIONS = {
    "javascript": "js mjs cjs jsx",
    "css": "css",
    "html": "htm html xhtml",
    "image": "png jpg jpeg gif webp svg avif bmp ico tif tiff",
    "audio": "mp3 wav ogg oga opus flac aac m4a",
    "video": "mp4 m4v webm mov mkv ogv avi",
    "font": "woff woff2 ttf otf ttc eot",
    "json": "json map",
    "text": "txt csv tsv xml md vtt srt",
    "archive": "zip gz tgz 7z rar tar bz2 xz",
    "other": "pdf wasm",
}
TYPES_BY_EXTENSION = {
    suffix: kind for kind, suffixes in EXTENSIONS.items() for suffix in suffixes.split()
}
SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", "image", "png"), (b"\xff\xd8\xff", "image", "jpeg"),
    (b"GIF87a", "image", "gif"), (b"GIF89a", "image", "gif"),
    (b"BM", "image", "bmp"), (b"\x00\x00\x01\x00", "image", "ico"),
    (b"II*\x00", "image", "tiff"), (b"MM\x00*", "image", "tiff"),
    (b"ID3", "audio", "mp3"), (b"fLaC", "audio", "flac"),
    (b"wOFF", "font", "woff"), (b"wOF2", "font", "woff2"),
    (b"OTTO", "font", "otf"), (b"\x00\x01\x00\x00", "font", "ttf"),
    (b"ttcf", "font", "ttc"), (b"PK\x03\x04", "archive", "zip"),
    (b"PK\x05\x06", "archive", "zip"), (b"\x1f\x8b", "archive", "gzip"),
    (b"7z\xbc\xaf\x27\x1c", "archive", "7z"), (b"Rar!\x1a\x07", "archive", "rar"),
    (b"BZh", "archive", "bzip2"), (b"\xfd7zXZ\x00", "archive", "xz"),
    (b"%PDF-", "other", "pdf"), (b"\x00asm", "other", "wasm"),
)


def extension_type(name: str) -> str:
    return TYPES_BY_EXTENSION.get(Path(name).suffix[1:].lower(), "unknown")


def hinted_type(url: str, media_type: str | None = None) -> str:
    media_type = (media_type or "").partition(";")[0].strip().lower()
    for kind in ("image", "audio", "video", "font"):
        if media_type.startswith(kind + "/"):
            return kind
    if "javascript" in media_type or "ecmascript" in media_type:
        return "javascript"
    if media_type in {"application/json", "text/css", "text/html", "application/xhtml+xml"}:
        return {"application/json": "json", "text/css": "css", "text/html": "html",
                "application/xhtml+xml": "html"}[media_type]
    return extension_type(unquote(urlsplit(url).path))


@dataclass(frozen=True)
class Identification:
    resource_type: str
    format: str
    features: dict


def signature(sample: bytes, name: str) -> tuple[str, str] | None:
    for prefix, kind, file_format in SIGNATURES:
        if sample.startswith(prefix):
            return kind, file_format
    if sample.startswith(b"RIFF"):
        return {b"WEBP": ("image", "webp"), b"WAVE": ("audio", "wav"),
                b"AVI ": ("video", "avi")}.get(sample[8:12])
    if sample.startswith(b"OggS"):
        kind = "video" if b"theora" in sample[:256] or name.lower().endswith(".ogv") else "audio"
        return kind, "ogg"
    if sample.startswith(b"\x1a\x45\xdf\xa3"):
        return "video", "webm" if b"webm" in sample[:256] else "matroska"
    if sample[4:8] == b"ftyp":
        brand = sample[8:12]
        if brand in {b"avif", b"avis"}:
            return "image", "avif"
        if brand in {b"M4A ", b"M4B "} or name.lower().endswith(".m4a"):
            return "audio", "mp4"
        return "video", "quicktime" if brand == b"qt  " else "mp4"
    if sample[257:262] == b"ustar":
        return "archive", "tar"
    return None


def decode_text(sample: bytes, complete: bool) -> str | None:
    encodings = ("utf-8-sig", "utf-16") if sample.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig",)
    for encoding in encodings:
        try:
            value = codecs.getincrementaldecoder(encoding)().decode(sample, final=complete)
        except UnicodeError:
            continue
        if all(char.isprintable() or char in "\r\n\t\f\v" for char in value):
            return value
    return None


def identify(sample: bytes, name: str, size: int) -> Identification:
    extension = Path(name).suffix.lower()
    features = {"extension": extension, "head_hex": sample[:32].hex(), "sample_bytes": len(sample),
                "extension_mime": mimetypes.guess_type(name)[0]}
    matched = signature(sample, name)
    if matched:
        return Identification(*matched, {**features, "method": "signature"})
    complete = len(sample) == size
    value = decode_text(sample, complete)
    if value is not None:
        head = value.lstrip()
        if re.match(r"(?:<\?xml[^>]*>\s*)?<svg[\s>]", head, re.I):
            return Identification("image", "svg", {**features, "method": "content"})
        if re.match(r"<!doctype\s+html|<(?:html|head|body)[\s>]", head, re.I):
            return Identification("html", "html", {**features, "method": "content"})
        if complete and (extension in {".json", ".map"} or head.startswith(("{", "["))):
            try:
                json.loads(value)
            except (ValueError, RecursionError):
                features["invalid_json"] = True
            else:
                return Identification("json", "json", {**features, "method": "content"})
        if re.search(r"(?:^|[;\n])\s*(?:import\s+|export\s+|(?:const|let|var|function)\s+[\w$]+)", head):
            return Identification("javascript", "javascript", {**features, "method": "content"})
    hinted = extension_type(name)
    if hinted != "unknown":
        return Identification(hinted, extension[1:], {**features, "method": "extension"})
    if value is not None:
        return Identification("text", "text", {**features, "method": "content"})
    return Identification("unknown", "binary", {**features, "method": "unidentified"})
