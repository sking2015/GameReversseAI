import logging
import os
from pathlib import Path
import stat

from .identify import identify
from .manifest import Reference, ResourceManifest
from .storage import file_fingerprint


LOGGER = logging.getLogger(__name__)


def is_link(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def scan_directory(root: Path, output: Path, manifest: ResourceManifest) -> None:
    def record_error(exc: OSError) -> None:
        LOGGER.warning("could not scan %s", exc)
        manifest.issues.append({"source": exc.filename or str(root), "reason": str(exc), "status": "failed"})

    if not root.is_dir():
        record_error(NotADirectoryError(20, "not a readable directory", str(root)))
        return
    if root == output:
        manifest.issues.append({"source": str(root), "reason": "scan root equals output directory", "status": "failed"})
        return
    for current, dirs, files in os.walk(root, onerror=record_error):
        folder = Path(current)
        kept = []
        for name in sorted(dirs):
            path = folder / name
            try:
                if path != output and not is_link(path):
                    kept.append(name)
            except OSError as exc:
                record_error(exc)
        dirs[:] = kept
        for name in sorted(files):
            path = folder / name
            try:
                if is_link(path) or not path.is_file():
                    continue
                reference = Reference(str(root), "directory.contains", path.relative_to(root).as_posix())
                resource = manifest.add(path.as_uri(), "unknown", local_path=str(path), reference=reference)
                try:
                    value = file_fingerprint(path)
                except OSError as exc:
                    resource.status, resource.reason = "failed", str(exc)
                    LOGGER.warning("could not read %s", exc)
                    continue
                detected = identify(value.sample, name, value.size)
                resource.resource_type = detected.resource_type
                resource.detected_format = detected.format
                resource.features = detected.features
                resource.sha256 = value.sha256
                resource.size_bytes = value.size
                resource.status = "scanned"
            except OSError as exc:
                record_error(exc)
    manifest.mark_duplicates()
