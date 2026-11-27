"""Copy already recovered media bytes into an existing Creator asset database."""

import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
from uuid import UUID

from PIL import Image

from cocos_project_generator.analysis import write
from cocos_project_generator.project import Project, slug
from tools.m3_editor_verify import Editor


def media_entries(project):
    bundles = {item["id"]: item["name"] for item in project.manifest["bundles"]}
    for item in project.manifest["recovered"]:
        kind = item["kind"]
        if kind not in {"image", "audio", "sprite_frame", "spine"}:
            continue
        asset_id = item.get("asset")
        asset = project.assets.get(asset_id, {})
        bundle = slug(bundles.get(asset.get("bundle"), "unindexed"))
        source = item["files"][0]
        name = asset.get("logical_path") or PurePosixPath(source["path"]).stem
        if name.endswith("/spriteFrame"):
            name = name.removesuffix("/spriteFrame")
        suffix = PurePosixPath(source["path"]).suffix
        key = sha256((asset_id or source["path"]).encode()).hexdigest()[:10]
        stem = f"{slug(name.rsplit('/', 1)[-1])}-{key}"
        if kind == "spine":
            if not item.get("complete"):
                yield {"asset": asset_id, "kind": kind, "status": "skipped_incomplete_package"}
                continue
            folder = PurePosixPath(source["path"]).parent
            for member in item["files"]:
                relative = PurePosixPath(member["path"]).relative_to(folder)
                yield {"asset": asset_id, "kind": kind, "source": member,
                       "path": f"Spine/{bundle}/{stem}/{relative.as_posix()}"}
        else:
            directory = {"image": "Images", "audio": "Audio", "sprite_frame": "SpriteFrames"}[kind]
            yield {"asset": asset_id, "kind": kind, "source": source,
                   "path": f"{directory}/{bundle}/{stem}{suffix}"}


def png_compatibility_copy(path):
    rgba = Image.open(path)
    with rgba:
        pixels = rgba.convert("RGBA")
    stream = BytesIO()
    pixels.save(stream, format="PNG")
    data = stream.getvalue()
    with Image.open(BytesIO(data)) as decoded:
        if decoded.size != pixels.size or decoded.tobytes() != pixels.tobytes():
            raise ValueError(f"PNG conversion changed decoded pixels: {path}")
    target = path.with_name(path.stem + "-compatible.png")
    if target.exists() and target.read_bytes() != data:
        raise ValueError(f"destination contains different data: {target}")
    if not target.exists():
        target.write_bytes(data)
    return target, sha256(data).hexdigest()


def import_media(source, destination, output, port):
    project = Project(source, destination, "M2RecoveredMedia")
    rows = list(media_entries(project))
    with Editor(port) as editor:
        status = editor.call("execute_editor_script", code="return {path: Editor.Project.path};")["result"]
        if Path(status["path"]).resolve() != project.project:
            raise ValueError(f"MCP belongs to a different project: {status['path']}")
        operations = {}
        for row in rows:
            if "path" not in row:
                continue
            data = project.file(row["source"])
            path = project.root / row["path"]
            if not path.resolve().is_relative_to(project.root.resolve()):
                raise ValueError(f"media path escapes destination: {path}")
            if path in operations and operations[path] != data:
                raise ValueError(f"multiple media bodies for destination: {path}")
            if path.exists() and path.read_bytes() != data:
                raise ValueError(f"destination contains different data: {path}")
            operations[path] = data
        for path, data in operations.items():
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        uri = f"db://assets/{project.namespace}"
        editor.call("execute_editor_script", code=(
            "return await Editor.Message.request('asset-db','refresh-asset','" + uri + "');"
        ), timeoutMs=25000)
        for row in rows:
            if "path" not in row:
                continue
            path = project.root / row["path"]
            assert sha256(path.read_bytes()).hexdigest() == row["source"]["sha256"], path
            meta_path = path.with_name(path.name + ".meta")
            if not meta_path.exists():
                row["status"] = "metadata_missing"
                continue
            meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
            uid = meta.get("uuid")
            if uid:
                UUID(uid)
            expected = {"image": "image", "sprite_frame": "image", "audio": "audio-clip"}.get(row["kind"])
            if row["kind"] == "spine":
                expected = {".skel": "spine-data", ".json": "spine-data", ".png": "image"}.get(path.suffix)
            if not uid or not meta.get("imported"):
                state = "import_unconfirmed"
            elif expected and meta.get("importer") != expected:
                state = "unexpected_importer"
            else:
                state = "imported"
            row.update(editor_uuid=uid, importer=meta.get("importer"),
                       subassets={key: sub.get("uuid") for key, sub in meta.get("subMetas", {}).items()},
                       status=state)
            if state != "unexpected_importer" or row["kind"] != "image" or path.suffix.lower() != ".avif":
                continue
            converted, digest = png_compatibility_copy(path)
            relative = converted.relative_to(project.root).as_posix()
            editor.call("execute_editor_script", code=(
                "return await Editor.Message.request('asset-db','refresh-asset',"
                + json.dumps(f"{uri}/{relative}") + ");"
            ))
            converted_meta = converted.with_name(converted.name + ".meta")
            info = json.loads(converted_meta.read_bytes()) if converted_meta.exists() else {}
            accepted = bool(info.get("imported") and info.get("importer") == "image" and info.get("uuid"))
            row["compatibility_copy"] = {"path": relative, "sha256": digest, "editor_uuid": info.get("uuid"),
                                         "importer": info.get("importer"), "decoded_rgba_equal": True,
                                         "status": "imported" if accepted else "import_unconfirmed"}
        summary = {"project": str(project.project), "asset_directory": uri,
                   "counts": {kind: dict(Counter(row["status"] for row in rows if row["kind"] == kind))
                              for kind in sorted({row["kind"] for row in rows})},
                   "files": rows}
        write(output, summary)
        return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", required=True, type=Path)
    cli.add_argument("--project", required=True, type=Path)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--port", type=int, default=3000)
    arguments = cli.parse_args()
    result = import_media(arguments.source, arguments.project, arguments.out, arguments.port)
    print(result["counts"])
