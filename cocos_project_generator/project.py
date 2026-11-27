from collections import ChainMap, defaultdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import uuid

from PIL import Image, ImageDraw

from .analysis import read, write
from .compatibility import manifest_version
from .m2_node_tree import M2Document
from .resource_mapping import ResourceBindings, ResourceMappingAdapter, expanded, relative_asset
from .serialization import Serializer


def slug(value):
    return re.sub(r"[^\w.-]+", "-", value).strip(".-")[:50] or "Asset"


def digest(data):
    return sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


class Project:
    def __init__(self, source, project, namespace, replace_generated=False, resources=None,
                 resource_root=".", engine_version=None):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", namespace):
            raise ValueError("invalid generated directory name")
        self.source = source.resolve()
        self.project = project.resolve()
        if self.project.is_relative_to(self.source):
            raise ValueError("project must be outside source evidence")
        config = read(self.project / "package.json")
        if not (self.project / "assets").is_dir() or "creator" not in config:
            raise ValueError("expected an existing Cocos Creator project")
        self.project_uuid = uuid.UUID(config["uuid"])
        self.root = self.project / "assets" / namespace
        self.state = self.project / ".cocos-project-generator" / (namespace + ".json")
        self.namespace = namespace
        self.replace_generated = replace_generated
        self.manifest = read(self.source / "asset-manifest.json")
        self.target_version = config["creator"].get("version")
        self.source_version = manifest_version(self.manifest, engine_version)
        self.external = ResourceMappingAdapter(read(resources), relative_asset(self.project / "assets", resource_root)) if resources else None
        self.graph = read(self.source / "dependency-graph.json")
        self.assets = {row["id"]: row for row in self.manifest["assets"]}
        self.by_uuid = defaultdict(list)
        for row in self.assets.values():
            self.by_uuid[row["uuid"]].append(row["id"])
        self.recovered = defaultdict(list)
        for row in self.manifest["recovered"]:
            self.recovered[row.get("asset")].append(row)
        self.edges = defaultdict(list)
        for edge in self.graph["edges"]:
            self.edges[edge["from"]].append(edge)
        self.files = {}
        self.mapping = {}
        self.unresolved = []
        self.components = []
        self.media_cache = {}

    def allocate(self, value):
        return str(uuid.uuid5(self.project_uuid, self.namespace + ":" + value))

    def file(self, row):
        path = (self.source / row["path"]).resolve()
        if not path.is_relative_to(self.source):
            raise ValueError("path in recovery manifest escapes source")
        data = path.read_bytes()
        if digest(data) != row["sha256"]:
            raise ValueError(f"invalid source digest: {row['path']}")
        return data

    def select(self, selectors):
        roots = []
        for selector in selectors:
            choices = [key for key, row in self.assets.items()
                       if selector in {key, row.get("logical_path"), row.get("scene")}]
            if len(choices) != 1:
                raise ValueError(f"selector does not identify a unique asset: {selector}")
            roots.extend(choices)
        selected, todo = set(), list(roots)
        while todo:
            current = todo.pop()
            if current in selected:
                continue
            selected.add(current)
            todo.extend(edge["to"] for edge in self.edges[current] if edge["to"] in self.assets)
        return roots, sorted(selected)

    def resolve(self, owner, old, path, expected):
        old = expanded(old)
        candidates = {edge["to"] for edge in self.edges[owner] if edge["uuid"] == old and edge["to"]}
        if len(candidates) == 1:
            asset = self.follow(next(iter(candidates)))
        else:
            ids = self.by_uuid.get(old, [])
            same = [item for item in ids if self.assets[item]["bundle"] == self.assets[owner]["bundle"]]
            asset = self.follow(same[0]) if len(same) == 1 else self.follow(ids[0]) if len(ids) == 1 else None
        exact = {"cc.SpriteFrame", "cc.Texture2D", "cc.Prefab", "cc.SceneAsset", "sp.SkeletonData",
                 "cc.AudioClip", "cc.ImageAsset", "cc.BitmapFont", "cc.TTFFont"}
        if asset and expected in exact and self.assets[asset]["type"] != expected:
            return None
        if asset and expected == "cc.Font" and self.assets[asset]["type"] not in {"cc.Font", "cc.BitmapFont", "cc.TTFFont"}:
            return None
        return asset

    def follow(self, asset):
        seen = set()
        while asset not in seen:
            seen.add(asset)
            redirects = [edge["to"] for edge in self.edges[asset] if edge["type"] == "redirect"]
            if not redirects:
                return asset
            if len(redirects) != 1 or not redirects[0]:
                return None
            asset = redirects[0]
        return None

    def add(self, path, data):
        if Path(path).is_absolute() or ".." in Path(path).parts:
            raise ValueError("invalid generated path")
        old = self.files.setdefault(path, data)
        if old != data:
            raise ValueError(f"conflicting generated payload: {path}")

    def meta(self, path, importer, resource_uuid, user=None, sub=None, version="1.0.0"):
        self.add(path + ".meta", encoded({"ver": version, "importer": importer, "imported": False,
                                          "uuid": resource_uuid, "files": [], "userData": user or {},
                                          "subMetas": sub or {}}))

    def picture(self, data, label, props=None):
        with Image.open(BytesIO(data)) as img:
            rgba = img.convert("RGBA")
        buffer = BytesIO()
        rgba.save(buffer, format="PNG")
        data = buffer.getvalue()
        props = props or {}
        signature = digest(data + encoded(props))
        if signature in self.media_cache:
            return self.media_cache[signature]
        ident = self.allocate(signature)
        path = f"Media/{slug(label)}-{ident[:8]}.png"
        self.add(path, data)
        cap = list(props.get("capInsets") or [0, 0, 0, 0])
        cap = (cap + [0, 0, 0, 0])[:4]
        pivot = props.get("pivot") or {}
        x, y = props.get("placement", [0, 0])
        rect = props.get("rect") or {"width": rgba.width, "height": rgba.height}
        offset = props.get("offset") or {}
        texture_id, sprite_id = ident + "@6c48a", ident + "@f9941"
        texture = {"importer": "texture", "uuid": texture_id, "id": "6c48a", "name": "texture",
                   "displayName": slug(label), "ver": "1.0.22", "imported": False, "files": [], "subMetas": {},
                   "userData": {"imageUuidOrDatabaseUri": ident, "isUuid": True}}
        sprite = {"importer": "sprite-frame", "uuid": sprite_id, "id": "f9941", "name": "spriteFrame",
                  "displayName": slug(label), "ver": "1.0.12", "imported": False, "files": [], "subMetas": {},
                  "userData": {
                      "imageUuidOrDatabaseUri": texture_id, "isUuid": True, "trimType": "custom",
                      "rawWidth": rgba.width, "rawHeight": rgba.height, "rotated": False,
                      "trimX": x, "trimY": y, "width": rect["width"], "height": rect["height"],
                      "offsetX": offset.get("x", 0), "offsetY": offset.get("y", 0),
                      "borderLeft": cap[0], "borderTop": cap[1], "borderRight": cap[2], "borderBottom": cap[3],
                      "pivotX": pivot.get("x", .5), "pivotY": pivot.get("y", .5),
                      "pixelsToUnit": props.get("pixelsToUnit", 100), "packable": props.get("packable", True),
                  }}
        self.meta(path, "image", ident, {"type": "sprite-frame", "redirect": texture_id},
                  {"6c48a": texture, "f9941": sprite}, "1.0.27")
        result = {"path": path, "uuid": ident, "subassets": {"texture": texture_id, "sprite_frame": sprite_id}}
        self.media_cache[signature] = result
        return result

    def placeholder(self):
        image = Image.new("RGBA", (32, 32), "#49204e")
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, 15, 15), fill="#ff54bb")
        draw.rectangle((16, 16, 31, 31), fill="#ff54bb")
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return self.picture(buffer.getvalue(), "Missing-SpriteFrame")["subassets"]["sprite_frame"]

    def record_mapping(self, asset, entry, source, ref=None):
        self.mapping[asset] = {**entry, "original_uuid": self.assets[asset]["uuid"],
                               "source": source, "reference_uuid": ref or entry["uuid"]}

    def media(self, asset):
        row_asset = self.assets[asset]
        label = (row_asset.get("logical_path") or row_asset["uuid"]).split("/")[-1]
        for row in self.recovered[asset]:
            kind, files = row["kind"], row["files"]
            if kind in {"image", "sprite_frame"}:
                info = {}
                if kind == "sprite_frame":
                    meta = json.loads(self.file(files[2]))
                    info = {**meta["serialized"], "placement": meta["placement"]}
                entry = self.picture(self.file(files[0]), label, info)
                ref = entry["subassets"]["sprite_frame"] if kind == "sprite_frame" else entry["uuid"]
                self.record_mapping(asset, entry, files, ref)
                return
            if kind == "audio":
                self.standard(asset, label, files[0], "audio-clip", {".mp3", ".ogg", ".wav"})
                return
            if kind == "spine" and row.get("complete"):
                key = next((file for file in files if Path(file["path"]).suffix in {".skel", ".json"}), None)
                if not key:
                    return
                ident = self.allocate(asset)
                stem = f"Spine/{slug(label)}-{ident[:8]}"
                base = Path(key["path"]).parent
                for file in files:
                    relative = Path(file["path"]).relative_to(base).as_posix()
                    self.add(stem + "/" + relative, self.file(file))
                path = stem + "/" + Path(key["path"]).name
                self.meta(path, "spine-data", ident, version="1.2.7")
                self.record_mapping(asset, {"path": path, "uuid": ident}, files)
                return
        for file in row_asset.get("native_files", []):
            if Path(file["path"]).suffix.lower() in {".ttf", ".otf"}:
                stored = self.manifest["content"][file["sha256"]]["blob"]
                source = {"path": stored, "sha256": file["sha256"]}
                self.standard(asset, label, source, "ttf-font", {".ttf", ".otf"}, Path(file["path"]).suffix)
                return

    def standard(self, asset, label, source, importer, supported, suffix=None):
        suffix = (suffix or Path(source["path"]).suffix).lower()
        if suffix not in supported:
            return
        data = self.file(source)
        ident = self.allocate(importer + ":" + digest(data))
        entry = self.media_cache.get(ident)
        if entry is None:
            path = f"Media/{slug(label)}-{ident[:8]}{suffix}"
            self.add(path, data)
            self.meta(path, importer, ident, version="1.0.1" if importer == "ttf-font" else "1.0.0")
            entry = {"path": path, "uuid": ident}
            self.media_cache[ident] = entry
        self.record_mapping(asset, entry, [source])

    def generate(self, selectors):
        roots, selected = self.select(selectors)
        structures = {}
        for asset in selected:
            for row in self.recovered[asset]:
                if row["kind"] in {"prefab", "scene"}:
                    source = row["files"][0]
                    document = json.loads(self.file(source))
                    ident = self.allocate(asset)
                    original = document["tree"].get("name") or asset
                    name = slug(original)
                    path = f"Structures/{name}-{ident[:8]}.{row['kind']}"
                    if row["kind"] == "prefab" and "references" in document:
                        if (self.root / path).exists() and not self.replace_generated:
                            raise ValueError(f"legacy prefab path {path} requires --replace-generated or a new namespace")
                        # Creator renames a prefab's root on import to match its filename.
                        if not re.search(r'[<>:"/\\|?*\x00-\x1f]', original) and original[-1] not in ". ":
                            name = original
                        path = f"Structures/{ident[:8]}/{name}.prefab"
                    self.record_mapping(asset, {"path": path, "uuid": ident}, [source])
                    structures[asset] = (row["kind"], name, document, source["path"])
                    break
            if asset not in structures:
                self.media(asset)
        for owner in selected:
            if owner in self.mapping or self.assets[owner]["type"] != "cc.Texture2D":
                continue
            similar = {edge["to"] for edge in self.edges[owner] if edge["to"] in self.mapping
                       and self.mapping[edge["to"]].get("subassets")}
            if len(similar) == 1:
                media = self.mapping[similar.pop()]
                self.record_mapping(owner, media, media["source"], media["subassets"]["texture"])
        for owner in selected:
            if owner not in self.mapping and (target := self.follow(owner)) in self.mapping:
                entry = self.mapping[target]
                self.record_mapping(owner, {**entry, "redirect_target": target}, entry["source"], entry["reference_uuid"])
        placeholder = self.placeholder() if structures else None
        for asset, (kind, name, structure, source_path) in structures.items():
            entry = self.mapping[asset]
            document = None
            if "references" in structure:
                document = M2Document(self.source / source_path, structure, self.target_version, self.source_version)
                objects = {"objects": document.objects}
            else:
                objects = structure
            binding = ResourceBindings(structure.get("references", []), self.external) if self.external else None

            def resolve(owner, old, path, expected):
                key = self.resolve(owner, old, path, expected)
                if key not in self.mapping and binding:
                    return binding.resolve(owner, old, path, expected)
                return key

            mapping = ChainMap(self.mapping, binding.mapping) if binding else self.mapping
            serializer = Serializer(objects, asset, mapping, resolve, self.unresolved, placeholder,
                                    document.compatibility if document else None)
            output = serializer.serialize(kind, name, entry["uuid"])
            self.add(entry["path"], encoded(output))
            self.meta(entry["path"], kind, entry["uuid"], version="1.1.27" if kind == "scene" else "1.1.50")
            self.components.append({"asset": asset, "path": entry["path"], "nodes": len(serializer.nodes),
                                    "components": dict(serializer.component_counts), "unsupported": serializer.unsupported})
            if document:
                self.components[-1].update({"compatibility": document.compatibility.report(),
                                            "defaulted_properties": document.defaults})
            if binding:
                self.components[-1].update({"bindings": binding.applied, "missing_external_resources": binding.rejected})
        if not set(roots) <= self.mapping.keys():
            raise ValueError("each selected root must have a supported recovered asset")
        self.commit()
        return ({"assets": self.mapping, "missing_sprite_frame": placeholder},
                {"structures": self.components}, {"references": self.unresolved,
                                                 "invalid_mapping_rows": self.external.invalid if self.external else []})

    def commit(self):
        if not self.root.resolve().is_relative_to(self.project / "assets"):
            raise ValueError("output directory resolves outside project assets")
        previous = read(self.state) if self.state.exists() else {}
        preserve_meta = set()
        backups = {}
        for name, content in self.files.items():
            path = self.root / name
            if not path.resolve().is_relative_to(self.root.resolve()):
                raise ValueError(f"generated path resolves outside output: {name}")
            if path.is_file():
                existing = path.read_bytes()
                if existing == content or digest(existing) == previous.get(name):
                    continue
                if name.endswith(".meta") and name in previous:
                    if json.loads(existing).get("uuid") == json.loads(content).get("uuid"):
                        preserve_meta.add(name)
                        continue  # Creator may enrich metadata after import.
                if self.replace_generated and name in previous:
                    backups[name] = existing
                else:
                    raise ValueError(f"generated path contains edits or untracked data: {path}")
        stale = set(previous) - self.files.keys() if self.replace_generated else set()
        for name in stale:
            path = self.root / name
            if path.is_file() and path.resolve().is_relative_to(self.root.resolve()):
                backups[name] = path.read_bytes()
        for name, content in backups.items():
            backup = self.state.parent / "backups" / self.namespace / digest(content) / name
            if not backup.resolve().is_relative_to(self.state.parent.resolve()):
                raise ValueError("backup path escapes generator state")
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                backup.write_bytes(content)
        for name, content in self.files.items():
            path = self.root / name
            if name in preserve_meta or path.is_file() and path.read_bytes() == content:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        for name in stale & backups.keys():
            (self.root / name).unlink()
        managed = {name: digest(content) for name, content in self.files.items()}
        write(self.state, managed if self.replace_generated else {**previous, **managed})
