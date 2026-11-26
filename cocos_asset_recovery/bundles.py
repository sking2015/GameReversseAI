from collections import defaultdict
from dataclasses import dataclass, field
import json
from pathlib import PurePosixPath
import re

from .serialization import Compiled, ccon, decode_document, indexed, uuid


CONFIG = re.compile(r"config(?:\.[^.]+)?\.json$", re.I)
SETTINGS = re.compile(r"settings(?:\.[^.]+)?\.json$", re.I)


def pairs(values):
    return zip(values[::2], values[1::2])


@dataclass
class Asset:
    id: str
    uuid: str
    bundle: str
    logical_path: str | None = None
    kind: str | None = None
    import_version: str | None = None
    native_version: str | None = None
    import_extension: str | None = None
    imports: list = field(default_factory=list)
    native: list = field(default_factory=list)
    packed: list = field(default_factory=list)
    dependencies: list = field(default_factory=list)
    redirect_bundle: str | None = None
    container: bool = False
    scene: str | None = None
    document: object = None
    document_file: object = None
    document_section: int | None = None
    issues: list = field(default_factory=list)


@dataclass
class Bundle:
    id: str
    name: str
    role: str
    configs: list
    roots: set
    deps: list
    assets: dict
    config: dict


class Catalog:
    def __init__(self, sources, primary):
        self.sources = sources
        self.assets = {}
        self.bundles = {}
        self.issues = []
        self.settings = []
        self.stems = defaultdict(list)
        self.uuids = defaultdict(list)
        configs = defaultdict(list)
        for file in sources.inventory():
            self.stems[file.path.rsplit(".", 1)[0]].append(file)
            name = PurePosixPath(file.path).name
            if SETTINGS.fullmatch(name):
                data = self.load_json(file)
                if isinstance(data, dict) and "CocosEngine" in data:
                    self.settings.append((str(PurePosixPath(file.path).parent.parent), file, data))
            if CONFIG.fullmatch(name):
                configs[file.sha256].append(file)
        for files in configs.values():
            data = self.load_json(files[0])
            if not isinstance(data, dict) or not {"name", "uuids", "importBase", "nativeBase"} <= data.keys():
                continue
            try:
                bundle = self.add_bundle(files, data, primary)
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                self.issues.append({"file": files[0].path, "reason": str(exc), "kind": "bundle_config"})
                continue
            self.bundles[bundle.id] = bundle
            for asset in bundle.assets.values():
                self.assets[asset.id] = asset
                self.uuids[asset.uuid].append(asset)

    def load_json(self, file):
        try:
            return json.loads(self.sources.read(file))
        except (ValueError, OSError, RecursionError) as exc:
            self.issues.append({"file": file.path, "reason": str(exc), "kind": "json"})
            return None

    def matching(self, parents, directory, uid, version):
        name = uid + ("." + version if version else "")
        relative = (PurePosixPath(directory) / uid[:2] / name).as_posix()
        found = sorted({file for parent in parents
                        for file in self.stems.get((PurePosixPath(parent) / relative).as_posix(), [])})
        return found

    def add_bundle(self, files, config, primary):
        parents = {str(PurePosixPath(file.path).parent) for file in files}
        roots = {str(PurePosixPath(parent).parent.parent) for parent in parents}
        name = config["name"]
        bundle_id = name + ":" + files[0].sha256[:16]
        declared = any(root in roots and name in setting.get("assets", {}).get("projectBundles", [])
                       for root, _, setting in self.settings)
        if name in primary:
            role = "primary"
        elif name in {"internal", "main", "resources", "start-scene"}:
            role = "builtin"
        else:
            role = "project" if declared else "shared_or_external"
        assets = {}

        def get(value):
            uid = indexed(config["uuids"], int(value) if isinstance(value, str) and value.isdecimal()
                          and len(value) < 8 else value)
            if uid not in assets:
                assets[uid] = Asset(bundle_id + ":" + uid, uid, bundle_id)
            return assets[uid]

        for uid in config["uuids"]:
            expanded = uuid(uid)
            assets.setdefault(expanded, Asset(bundle_id + ":" + expanded, expanded, bundle_id))
        for key, value in (config.get("paths") or {}).items():
            asset = get(key)
            asset.logical_path = value[0]
            asset.kind = config["types"][value[1]] if type(value[1]) is int else value[1]
        for scene, item in (config.get("scenes") or {}).items():
            asset = get(item)
            asset.scene = scene
            asset.kind = asset.kind or "cc.SceneAsset"
        deps = config.get("deps", [])
        for item, target in pairs(config.get("redirect", [])):
            get(item).redirect_bundle = deps[int(target)]
        versions = config.get("versions", {})
        for role_key in ("import", "native"):
            for item, version in pairs(versions.get(role_key, [])):
                setattr(get(item), role_key + "_version", version)
        for extension, ids in (config.get("extensionMap") or {}).items():
            for item in ids:
                get(item).import_extension = extension
        packs = {}
        for pack_id, indices in (config.get("packs") or {}).items():
            pack_asset = get(pack_id)
            pack_asset.container = True
            packs[pack_asset.uuid] = [get(index) for index in indices]
        for asset in assets.values():
            asset.imports = self.matching(parents, config["importBase"], asset.uuid, asset.import_version)
            asset.native = self.matching(parents, config["nativeBase"], asset.uuid, asset.native_version)
        for pack_id, members in packs.items():
            self.read_pack(assets[pack_id], members)
        for asset in assets.values():
            if not asset.container and asset.imports:
                self.read_import(asset)
        return Bundle(bundle_id, name, role, files, roots, deps, assets, config)

    def choice(self, files):
        if len({file.sha256 for file in files}) != 1:
            raise ValueError("conflicting file bodies for the same indexed location")
        return files[0]

    def read_pack(self, pack, members):
        if not pack.imports:
            return
        try:
            file = self.choice(pack.imports)
            data = self.load_json(file)
            if not isinstance(data, list) or len(data) != 6 or not isinstance(data[5], list):
                raise ValueError("unsupported packed import layout")
            if len(data[5]) != len(members):
                raise ValueError("packed section count differs from Bundle index")
        except (ValueError, IndexError, OSError, TypeError) as exc:
            pack.issues.append(str(exc))
            return
        for number, (asset, section) in enumerate(zip(members, data[5])):
            asset.packed.append({"pack": pack.id, "file": file, "section": number})
            try:
                if asset.document is None:
                    self.set_document(asset, Compiled(data[:5], section).decode(), file, number)
            except (ValueError, TypeError, IndexError, KeyError, RecursionError) as exc:
                asset.issues.append(f"packed deserialization: {exc}")

    def read_import(self, asset):
        try:
            file = self.choice(asset.imports)
            data = self.sources.read(file)
            if data.startswith(b"CCON"):
                document = ccon(data)
            else:
                document = decode_document(json.loads(data))
            self.set_document(asset, document, file)
        except (ValueError, IndexError, TypeError, OSError, KeyError, RecursionError) as exc:
            asset.issues.append(f"import deserialization: {exc}")

    def set_document(self, asset, document, file, section=None):
        root = document.root_object()
        asset.document, asset.document_file, asset.document_section = document, file, section
        if isinstance(root, dict):
            asset.kind = asset.kind or root.get("__type__")
        asset.dependencies = list(document.dependencies)
        custom = root.get("__custom__") if isinstance(root, dict) else None
        if asset.kind == "cc.Texture2D" and isinstance(custom, dict):
            asset.dependencies.extend({"uuid": uuid(item), "property": ["mipmaps", index]}
                                      for index, item in enumerate(custom.get("mipmaps", []))
                                      if isinstance(item, str) and item)

    def resolve(self, source, uid, target_bundle=None):
        bundle = self.bundles[source.bundle]
        if target_bundle is None and uid in bundle.assets:
            return bundle.assets[uid]
        candidates = self.uuids[uid]
        if target_bundle is not None:
            candidates = [asset for asset in candidates if self.bundles[asset.bundle].name == target_bundle]
        for shortlist in (
            [asset for asset in candidates if bundle.roots & self.bundles[asset.bundle].roots],
            [asset for asset in candidates if self.bundles[asset.bundle].name in bundle.deps],
            candidates,
        ):
            if shortlist:
                return shortlist[0] if len(shortlist) == 1 else None
        return None

    def edges(self):
        result = []
        for asset in self.assets.values():
            refs = list(asset.dependencies)
            if asset.redirect_bundle:
                refs.append({"uuid": asset.uuid, "redirect_bundle": asset.redirect_bundle})
            for ref in refs:
                destination = self.resolve(asset, ref["uuid"], ref.get("redirect_bundle"))
                result.append({"from": asset.id, "to": destination.id if destination else None,
                               "type": "redirect" if "redirect_bundle" in ref else "serialized_reference", **ref})
        return result
