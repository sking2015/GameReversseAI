from collections.abc import Iterable
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from .identify import SAMPLE_BYTES


@dataclass(frozen=True)
class Fingerprint:
    sha256: str
    size: int
    sample: bytes


def fingerprint(chunks: Iterable[bytes], destination=None) -> Fingerprint:
    digest = hashlib.sha256()
    size = 0
    sample = bytearray()
    for chunk in chunks:
        size += len(chunk)
        digest.update(chunk)
        sample.extend(chunk[:SAMPLE_BYTES - len(sample)])
        if destination is not None:
            destination.write(chunk)
    return Fingerprint(digest.hexdigest(), size, bytes(sample))


def file_fingerprint(path: Path) -> Fingerprint:
    with path.open("rb") as file:
        return fingerprint(iter(lambda: file.read(128 * 1024), b""))


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content.encode("utf-8"))
            file.close()
            os.replace(temporary, path)
        finally:
            file.close()
            temporary.unlink(missing_ok=True)


def write_json(path: Path, data) -> None:
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


class BlobStore:
    def __init__(self, root: Path):
        self.root = root
        self.publish_lock = Lock()

    def blob(self, digest: str) -> Path:
        return self.root / "blobs" / digest[:2] / digest

    def store(self, chunks: Iterable[bytes]) -> tuple[str, Fingerprint]:
        staging = self.root / ".staging"
        staging.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=staging, delete=False) as file:
            temporary = Path(file.name)
            try:
                result = fingerprint(chunks, destination=file)
                file.close()
                target = self.blob(result.sha256)
                target.parent.mkdir(parents=True, exist_ok=True)
                with self.publish_lock:
                    try:
                        existing = file_fingerprint(target)
                    except FileNotFoundError:
                        existing = None
                    if existing is None or existing.sha256 != result.sha256:
                        os.replace(temporary, target)
                return target.relative_to(self.root).as_posix(), result
            finally:
                file.close()
                temporary.unlink(missing_ok=True)


class ReceiptStore:
    def __init__(self, root: Path):
        self.root = root / "receipts"

    def read(self, resource_id: str) -> dict | None:
        try:
            data = json.loads((self.root / f"{resource_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def save(self, resource_id: str, data: dict) -> None:
        write_json(self.root / f"{resource_id}.json", data)
