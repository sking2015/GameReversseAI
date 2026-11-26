from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile
import zlib

from tools.m15_capture_analysis import body_variants, decode_content_coding, report_path
from web_resource_inspector.storage import BlobStore


LIMIT = 128 * 1024 * 1024


@dataclass(frozen=True, order=True)
class File:
    path: str
    sha256: str


class Sources:
    def __init__(self, output):
        self.store = BlobStore(output)
        self.files = defaultdict(dict)
        self.contents = {}
        self.issues = []
        self.archives_for_batch = set()
        self.har_documents = {}
        self.observations = []

    def read(self, file):
        return self.store.blob(file.sha256).read_bytes()

    def add(self, path, data, origin, depth=0):
        digest = sha256(data).hexdigest()
        if digest not in self.contents:
            stored, _ = self.store.store([data])
            self.contents[digest] = {"blob": stored, "bytes": len(data), "origins": []}
        self.contents[digest]["origins"].append(origin)
        file = File(path, digest)
        self.files[path][digest] = file
        archive_key = (file, origin["batch"])
        if data.startswith(b"PK\x03\x04") and path.lower().endswith(".zip") and archive_key not in self.archives_for_batch:
            self.archives_for_batch.add(archive_key)
            if depth >= 3:
                self.issues.append({"source": path, "reason": "nested ZIP depth exceeds limit"})
            else:
                self.archive(file, data, origin, depth)

    def archive(self, file, data, origin, depth):
        prefix = PurePosixPath(file.path).parent
        try:
            with ZipFile(BytesIO(data)) as archive:
                members = [item for item in archive.infolist() if not item.is_dir()]
                if sum(item.file_size for item in members) > LIMIT:
                    raise ValueError("ZIP expanded size exceeds limit")
                for item in members:
                    member = PurePosixPath(item.filename.replace("\\", "/"))
                    if member.is_absolute() or ".." in member.parts or ":" in str(member) or item.flag_bits & 1:
                        self.issues.append({"source": file.path, "member": str(member),
                                            "reason": "unsafe member path or encrypted ZIP entry"})
                        continue
                    self.add(str(prefix / member), archive.read(item), {
                        "batch": origin["batch"], "kind": "zip_member", "virtual_path": str(prefix / member),
                        "archive": file.path, "archive_sha256": file.sha256, "member": item.filename,
                    }, depth + 1)
        except (OSError, ValueError, BadZipFile, RuntimeError, NotImplementedError) as exc:
            self.issues.append({"source": file.path, "reason": str(exc)})

    def import_raw(self, batch, root, hosts=()):
        starts = (root / host for host in sorted(hosts)) if hosts else (root,)
        for path in sorted(path for start in starts if start.is_dir() for path in start.rglob("*")):
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
                continue
            virtual = path.relative_to(root).as_posix()
            try:
                if path.stat().st_size > LIMIT:
                    raise ValueError("file exceeds input size limit")
                content = path.read_bytes()
                self.add(virtual, content, {
                    "batch": batch, "kind": "raw", "source": str(root), "path": virtual,
                    "virtual_path": virtual,
                })
            except (OSError, ValueError) as exc:
                self.issues.append({"source": str(path), "reason": str(exc)})

    def import_har(self, batch, source, hosts):
        if source.stat().st_size > 512 * 1024 * 1024:
            raise ValueError("HAR exceeds input size limit")
        raw = source.read_bytes()
        self.har_documents[str(source)] = {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}
        entries = json.loads(raw)["log"]["entries"]
        for number, entry in enumerate(entries, 1):
            request = entry["request"]
            response = entry["response"]
            if request["method"] != "GET" or response["status"] != 200:
                continue
            url = urlsplit(request["url"])
            if url.scheme not in {"http", "https"} or not url.hostname or (hosts and url.hostname not in hosts):
                continue
            path = report_path(unquote(url.path))
            if not path.strip("/") or any(part in {".", ".."} for part in path.split("/")):
                continue
            virtual = url.hostname + "/" + path.lstrip("/")
            origin = {"batch": batch, "kind": "har", "source": str(source),
                      "entry": number, "virtual_path": virtual}
            observation = {**origin, "declared_bytes": response["content"].get("size")}
            self.observations.append(observation)
            try:
                data = har_body(response)
                if not data:
                    observation["status"] = "body_absent" if data is None else "empty"
                    continue
                observation.update(status="stored", sha256=sha256(data).hexdigest())
                self.add(virtual, data, origin)
            except (ValueError, OSError, EOFError, zlib.error, subprocess.SubprocessError) as exc:
                observation["status"] = "body_invalid"
                self.issues.append({"batch": batch, "source": str(source), "path": virtual,
                                    "entry": number, "reason": str(exc)})

    def inventory(self):
        return [file for variants in self.files.values() for file in variants.values()]


def har_body(response):
    content = response["content"]
    if "text" not in content:
        return None
    if len(content["text"]) > 2 * LIMIT:
        raise ValueError("encoded HAR body exceeds input size limit")
    encoding, variants = body_variants(content)
    expected = content.get("size")
    for value in variants.values():
        if len(value) == expected or (expected in {-1, None} and encoding == "base64"):
            if len(value) > LIMIT:
                raise ValueError("HAR body exceeds input size limit")
            return value
    wire = next(iter(variants.values()), b"")
    if wire and encoding == "base64" and len(wire) == response.get("bodySize"):
        enc = next((header["value"].lower() for header in response.get("headers", [])
                    if header["name"].lower() == "content-encoding"), "")
        decoded = decode_content_coding(wire, enc)
        if decoded is not None and len(decoded) == expected and len(decoded) <= LIMIT:
            return decoded
    raise ValueError("HAR body does not match declared decoded byte size")


def logical_name(text):
    result = []
    for token in text.replace("\\", "/").split("/"):
        name = re.sub(r'[\x00-\x1f<>:"|?*]', "_", token).strip(" .")
        if name and name not in {"db", "db_"}:
            if re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", name, re.I):
                name = "_" + name
            result.append(name[:48])
    return result[-6:] or ["unnamed"]
