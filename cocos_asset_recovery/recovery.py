from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import math
import os
from pathlib import PurePosixPath
import plistlib
import re
from tempfile import NamedTemporaryFile

from PIL import Image, UnidentifiedImageError

from tools.m15_cocos_evidence import spine_version
from web_resource_inspector.identify import identify
from web_resource_inspector.storage import write_json

from .serialization import node_tree
from .sources import logical_name


def row_file(file):
    return {"path": file.path, "sha256": file.sha256}


def section_source(asset):
    if asset.document_file:
        return {**row_file(asset.document_file), "section": asset.document_section}
    return None


def png(image):
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def frame_images(texture, props):
    rect = props["rect"]
    x, y, width, height = (rect[key] for key in ("x", "y", "width", "height"))
    if not all(type(value) in {int, float} and math.isfinite(value) and value == int(value)
               for value in (x, y, width, height)):
        raise ValueError("SpriteFrame rectangle is not aligned to whole pixels")
    x, y, width, height = map(int, (x, y, width, height))
    rotated = props.get("rotated", False)
    packed_width, packed_height = (height, width) if rotated else (width, height)
    if min(x, y) < 0 or min(width, height) <= 0 or x + packed_width > texture.width or y + packed_height > texture.height:
        raise ValueError("SpriteFrame rectangle exceeds atlas dimensions")
    image = texture if texture.mode == "RGBA" else texture.convert("RGBA")
    trimmed = image.crop((x, y, x + packed_width, y + packed_height))
    if rotated:
        trimmed = trimmed.transpose(Image.Transpose.ROTATE_90)
    original = props.get("originalSize") or {}
    canvas_width, canvas_height = original.get("width", width), original.get("height", height)
    if not all(type(value) in {int, float} and math.isfinite(value) and value == int(value)
               for value in (canvas_width, canvas_height)):
        raise ValueError("original dimensions are not whole pixels")
    canvas_width, canvas_height = int(canvas_width), int(canvas_height)
    if canvas_width <= 0 or canvas_height <= 0 or canvas_width * canvas_height > 32_000_000:
        raise ValueError("invalid or oversized original canvas")
    offset = props.get("offset") or {}
    left = (canvas_width - width) / 2 + offset.get("x", 0)
    top = (canvas_height - height) / 2 - offset.get("y", 0)
    left_px, top_px = math.floor(left + 0.5), math.floor(top + 0.5)
    if min(left_px, top_px) < 0 or left_px + width > canvas_width or top_px + height > canvas_height:
        raise ValueError("trimmed image and offset exceed original canvas")
    canvas = Image.new("RGBA", (canvas_width, canvas_height))
    # Paste without a mask to preserve the original alpha values exactly.
    canvas.paste(trimmed, (left_px, top_px))
    return trimmed, canvas, {"placement": [left_px, top_px],
                             "fractional_placement": [left, top],
                             "offset_rounding_applied": [left, top] != [left_px, top_px]}


def atlas_pages(text):
    found = {}
    lines = text.splitlines()
    for index, line in enumerate(lines[:-1]):
        line = line.strip()
        if not re.search(r"\.(?:png|webp|jpe?g)$", line, re.I):
            continue
        following = lines[index + 1].strip()
        if following.partition(":")[0] not in {"size", "format", "filter", "repeat", "pma"}:
            continue
        size = re.fullmatch(r"size:\s*(\d+)\s*,\s*(\d+)", following)
        found[line] = tuple(map(int, size.groups())) if size else None
    return found


def safe_page(page):
    path = PurePosixPath(page)
    if path.is_absolute() or any(part in {".", ".."} for part in path.parts) or "\\" in page or ":" in page:
        raise ValueError("unsafe path in Spine atlas page")
    if any(logical_name(part) != [part] for part in path.parts):
        raise ValueError("unsupported Spine atlas page filename")
    return path


class Recovery:
    def __init__(self, catalog, edges, output):
        self.catalog = catalog
        self.sources = catalog.sources
        self.out = output
        self.assets = catalog.assets
        self.links = defaultdict(list)
        self.records = []
        self.failures = []
        self.runtime_textures = []
        self.feasibility = []
        self.verified = {}
        for edge in edges:
            self.links[edge["from"]].append(edge)

    def location(self, asset, area, name=None):
        bundle = self.catalog.bundles[asset.bundle]
        label = asset.logical_path or name or asset.uuid
        parts = logical_name(label)
        asset_hash = sha256(asset.id.encode()).hexdigest()[:12]
        parts[-1] += "--" + asset_hash
        return self.out.joinpath(area, *logical_name(bundle.name), *parts)

    def write(self, path, data):
        if not path.resolve().is_relative_to(self.out):
            raise ValueError("recovered file path escapes output")
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_bytes() != data:
            with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                temporary = stream.name
                try:
                    stream.write(data)
                    stream.close()
                    os.replace(temporary, path)
                finally:
                    stream.close()
                    if os.path.exists(temporary):
                        os.unlink(temporary)
        return {"path": path.relative_to(self.out).as_posix(), "sha256": sha256(data).hexdigest(),
                "bytes": len(data)}

    def write_structure(self, path, data):
        if not path.resolve().is_relative_to(self.out):
            raise ValueError("structure path escapes output")
        write_json(path, data)
        return {"path": path.relative_to(self.out).as_posix(), "sha256": sha256(path.read_bytes()).hexdigest(),
                "bytes": path.stat().st_size}

    def verified_kind(self, file):
        if file.sha256 in self.verified:
            return self.verified[file.sha256]
        data = self.sources.read(file)
        item = identify(data[:65536], file.path, len(data))
        if item.resource_type == "image" and item.format != "svg":
            with Image.open(BytesIO(data)) as image:
                image.verify()
            with Image.open(BytesIO(data)) as image:
                image.load()
                info = {"kind": "image", "format": image.format.lower(),
                        "width": image.width, "height": image.height,
                        "alpha": "A" in image.getbands() or "transparency" in image.info}
        else:
            info = {"kind": item.resource_type, "format": item.format}
        self.verified[file.sha256] = info
        return info

    @lru_cache(maxsize=8)
    def texture(self, file):
        with Image.open(BytesIO(self.sources.read(file))) as image:
            return image.convert("RGBA")

    def media(self, asset):
        seen = set()
        for file in asset.native:
            if file.sha256 in seen:
                continue
            seen.add(file.sha256)
            info = self.verified_kind(file)
            if info["kind"] not in {"image", "audio"}:
                continue
            stem = self.location(asset, "library", PurePosixPath(file.path).stem)
            extension = {"jpeg": ".jpg"}.get(info["format"], "." + info["format"])
            filename = stem.with_name(stem.name + (("-" + file.sha256[:10]) if len(asset.native) > 1 else "") + extension)
            output = self.write(filename, self.sources.read(file))
            self.records.append({"asset": asset.id, **info, "source": row_file(file), "files": [output]})

    def image_for(self, targets):
        queue = list(targets)
        seen = set()
        while queue:
            current = queue.pop(0)
            if current in seen or not current:
                continue
            seen.add(current)
            asset = self.assets[current]
            found = {}
            for file in asset.native:
                info = self.verified_kind(file)
                if info["kind"] == "image" and info["format"] != "svg":
                    found[file.sha256] = file
            if len(found) == 1:
                return next(iter(found.values()))
            if len(found) > 1:
                raise ValueError("multiple distinct native textures for a single dependency")
            queue.extend(edge["to"] for edge in self.links[current])
        return None

    def sprite(self, asset, root):
        props = root.get("__custom__", root)
        if not isinstance(props, dict) or "rect" not in props:
            raise ValueError("SpriteFrame rectangle not serialized in a supported form")
        targets = [edge["to"] for edge in self.links[asset.id]]
        preferred = [edge["to"] for edge in self.links[asset.id]
                     if edge.get("property") in ("_textureSource", "_texture", "texture")]
        selected = preferred or targets
        candidates = set(selected)
        if len(candidates) == 1:
            texture = self.assets.get(next(iter(candidates)))
            if texture and texture.kind == "cc.RenderTexture":
                self.runtime_textures.append({
                    "asset": asset.id, "texture": texture.id, "type": texture.kind,
                    "frame_source": section_source(asset), "texture_source": section_source(texture),
                })
                return
        source = self.image_for(selected)
        if source is None:
            raise ValueError("referenced native texture is missing")
        trimmed, canvas, placement = frame_images(self.texture(source), props)
        stem = self.location(asset, "library/sprite-frames", props.get("name"))
        metadata = {"asset": asset.id, "serialized": props, **placement,
                    "texture": row_file(source), "frame_source": section_source(asset)}
        results = [self.write(stem.with_name(stem.name + ".png"), png(canvas)),
                   self.write(stem.with_name(stem.name + ".trimmed.png"), png(trimmed)),
                   self.write_structure(stem.with_name(stem.name + ".json"), metadata)]
        self.records.append({"asset": asset.id, "kind": "sprite_frame", "rotated": props.get("rotated", False),
                             "frame_source": section_source(asset), "texture": row_file(source), "files": results})

    def spine(self, asset, root):
        atlas = root.get("_atlasText", root.get("atlasText", ""))
        if not isinstance(atlas, str) or not atlas.strip():
            raise ValueError("Spine atlas text is missing")
        pages = atlas_pages(atlas)
        if not pages:
            raise ValueError("no supported image pages in Spine atlas")
        stem = self.location(asset, "library/spine", root.get("_name"))
        candidates = {file.sha256: file for file in asset.native if file.path.endswith((".bin", ".skel"))}
        result, inputs, missing = [], [], []
        if len(candidates) == 1:
            binary = next(iter(candidates.values()))
            data = self.sources.read(binary)
            if not data:
                raise ValueError("Spine skeleton file is empty")
            result.append(self.write(stem / "skeleton.skel", data))
            inputs.append(row_file(binary))
            version = spine_version(data)
        elif isinstance(root.get("_skeletonJson"), dict):
            result.append(self.write_structure(stem / "skeleton.json", root["_skeletonJson"]))
            version = root["_skeletonJson"].get("skeleton", {}).get("spine")
        else:
            version = None
            missing.append("Spine skeleton is absent or ambiguous")
        mapped = {item.get("__uuid__") for item in root.get("textures", []) if isinstance(item, dict)}
        edges = self.links[asset.id]
        texture_edges = [edge for edge in edges if edge["uuid"] in mapped or type(edge.get("property")) is int]
        if not texture_edges:
            texture_edges = edges
        names = root.get("textureNames") or list(pages)
        for order, page in enumerate(pages):
            name = safe_page(page)
            index = names.index(page) if page in names else (order if len(pages) == len(texture_edges) else -1)
            target = texture_edges[index]["to"] if 0 <= index < len(texture_edges) else None
            file = self.image_for([target])
            if file is None:
                missing.append(f"native image missing for Spine atlas page {page}")
                continue
            data = self.sources.read(file)
            with Image.open(BytesIO(data)) as image:
                image.load()
                expected = pages[page]
                if expected and all(expected) and image.size != expected:
                    missing.append(f"native image dimensions disagree with Spine atlas page {page}")
                    continue
                suffix = name.suffix.lower()
                png_body = png(image.convert("RGBA")) if suffix == ".png" and image.format != "PNG" else data
                if suffix != ".png" and image.format.lower() not in {suffix[1:], "jpeg" if suffix == ".jpg" else suffix[1:]}:
                    raise ValueError("texture encoding does not match Spine atlas filename")
            result.append(self.write(stem / name, png_body))
            inputs.append(row_file(file))
        result.append(self.write(stem / "skeleton.atlas", atlas.encode("utf-8")))
        self.records.append({"asset": asset.id, "kind": "spine", "version": version, "complete": not missing,
                             "section_source": section_source(asset), "inputs": inputs, "files": result})
        for reason in missing:
            self.failures.append({"asset": asset.id, "stage": "spine", "reason": reason})

    def structures(self, asset, root):
        doc = asset.document
        if asset.kind in {"cc.SceneAsset", "cc.Prefab"}:
            value = {"asset": asset.id, "source": section_source(asset), "tree": node_tree(doc),
                     "objects": doc.objects, "references": self.links[asset.id]}
            kind = "scene" if asset.kind == "cc.SceneAsset" else "prefab"
        elif asset.kind == "cc.AnimationClip":
            value = {"asset": asset.id, "source": section_source(asset), "objects": doc.objects,
                     "references": self.links[asset.id],
                     "chunks": [{"offset": offset, "bytes": len(data), "sha256": sha256(data).hexdigest()}
                                for offset, data in doc.chunks]}
            kind = "animation"
        else:
            return
        stem = self.location(asset, "structures/" + kind, root.get("_name"))
        file = self.write_structure(stem.with_name(stem.name + ".json"), value)
        self.records.append({"asset": asset.id, "kind": kind, "source": section_source(asset), "files": [file]})

    def inspect_feasibility(self, asset, root):
        if asset.kind == "cc.Mesh" and isinstance(root.get("_struct"), dict):
            mesh = root["_struct"]
            views = [item["view"] for item in mesh.get("vertexBundles", [])]
            views.extend(item["indexView"] for item in mesh.get("primitives", []) if item.get("indexView"))
            endpoint = max((view["offset"] + view["length"] for view in views), default=0)
            self.feasibility.append({"asset": asset.id, "kind": asset.kind, "source": section_source(asset),
                                     "encoded": mesh.get("encoded"), "quantized": mesh.get("quantized"),
                                     "buffer_endpoint": endpoint, "buffers": [
                {**row_file(file), "extent_fits": endpoint <= self.sources.contents[file.sha256]["bytes"]}
                for file in asset.native], "properties": mesh})
        elif asset.kind == "cc.Material":
            self.feasibility.append({"asset": asset.id, "kind": asset.kind, "source": section_source(asset),
                                     "properties": root, "references": self.links[asset.id]})
        elif asset.kind == "cc.ParticleAsset":
            for file in asset.native:
                if file.path.endswith(".plist"):
                    properties = plistlib.loads(self.sources.read(file))
                    self.feasibility.append({"asset": asset.id, "kind": asset.kind, "source": row_file(file),
                                             "properties": properties, "references": self.links[asset.id]})

    def run(self):
        for asset in self.assets.values():
            root = asset.document.root_object() if asset.document else {}
            root = root if isinstance(root, dict) else {}
            steps = [("native_media", lambda: self.media(asset))]
            if asset.kind == "cc.SpriteFrame" and asset.document:
                steps.append(("sprite_frame", lambda: self.sprite(asset, root)))
            if asset.kind == "sp.SkeletonData" and asset.document:
                steps.append(("spine", lambda: self.spine(asset, root)))
            if asset.document:
                steps.extend([("structure", lambda: self.structures(asset, root)),
                              ("feasibility", lambda: self.inspect_feasibility(asset, root))])
            for stage, restore in steps:
                try:
                    restore()
                except (ValueError, KeyError, TypeError, IndexError, OSError, RecursionError,
                        UnidentifiedImageError, plistlib.InvalidFileException) as exc:
                    self.failures.append({"asset": asset.id, "stage": stage, "reason": str(exc)})
        self.texture.cache_clear()
        return self.counts()

    def counts(self):
        return dict(Counter(row["kind"] for row in self.records))

    def recover_unindexed(self):
        indexed = {file.sha256 for asset in self.assets.values() for file in asset.native}
        for file in sorted(self.sources.inventory()):
            if file.sha256 in indexed:
                continue
            try:
                info = self.verified_kind(file)
                if info["kind"] not in {"image", "audio"}:
                    continue
                pieces = logical_name(file.path)
                extension = {"jpeg": "jpg"}.get(info["format"], info["format"])
                name = PurePosixPath(pieces[-1]).stem + "--" + file.sha256[:12] + "." + extension
                target = self.out.joinpath("library/unindexed", *pieces[:-1], name)
                output = self.write(target, self.sources.read(file))
                self.records.append({"asset": None, "unindexed": True, **info, "source": row_file(file), "files": [output]})
                indexed.add(file.sha256)
            except (ValueError, OSError) as exc:
                self.failures.append({"source": row_file(file), "stage": "unindexed_media", "reason": str(exc)})
        return self.counts()
