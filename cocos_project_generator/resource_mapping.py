"""Normalize and verify resource mappings against imported Creator metadata."""

import argparse
from collections import defaultdict
from pathlib import Path, PurePosixPath
from uuid import UUID
import base64

from .analysis import read, write


IMPORTERS = {
    "cc.SpriteFrame": {"sprite-frame"}, "cc.Texture2D": {"texture"},
    "cc.ImageAsset": {"image"}, "cc.BitmapFont": {"bitmap-font"},
    "cc.Font": {"bitmap-font", "ttf-font"}, "cc.TTFFont": {"ttf-font"},
    "cc.AudioClip": {"audio-clip"}, "sp.SkeletonData": {"spine-data"},
    "cc.Prefab": {"prefab"}, "cc.SceneAsset": {"scene"},
}
SUBASSETS = {"sprite_frame": "sprite-frame", "texture": "texture", "f9941": "sprite-frame", "6c48a": "texture"}


def expanded(value):
    core, separator, suffix = value.partition("@")
    if len(core) == 22:
        try:
            core = str(UUID(bytes=bytes.fromhex(core[:2]) + base64.b64decode(core[2:] + "==", validate=True)))
        except ValueError:
            pass
    elif len(core) == 36:
        try:
            core = str(UUID(core))
        except ValueError:
            pass
    return core + separator + suffix


def relative_asset(root, path):
    if not isinstance(path, str) or "\\" in path or ":" in path or not path:
        raise ValueError("asset path must be relative to the project assets directory")
    relative = PurePosixPath(path)
    target = (root / relative).resolve()
    if relative.is_absolute() or ".." in relative.parts or not target.is_relative_to(root):
        raise ValueError(f"asset path escapes project: {path}")
    return target


class ResourceMappingAdapter:
    def __init__(self, source, root):
        self.root = root.resolve()
        if not isinstance(source, dict):
            raise ValueError("resource mapping must be an object")
        if isinstance(source.get("assets"), dict):
            rows = source["assets"].items()
        elif isinstance(source.get("files"), list):
            rows = ((row.get("asset") if isinstance(row, dict) else None, row) for row in source["files"])
        else:
            raise ValueError("resource mapping must contain an assets object or a files array")
        self.entries = defaultdict(list)
        self.index = defaultdict(set)
        self.invalid = []
        for key, row in rows:
            if not key or not isinstance(row, dict):
                self.invalid.append({"asset": key, "reason": "mapping row has no asset ID"})
                continue
            try:
                original = expanded(row.get("original_uuid") or key.rsplit(":", 1)[-1])
                UUID(original.partition("@")[0])
                path = row["path"]
                relative_asset(self.root, path)
                entry = (original, path, row)
                if entry not in self.entries[key]:
                    self.entries[key].append(entry)
                self.index[original].add(key)
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                self.invalid.append({"asset": key, "reason": str(exc)})

    def target(self, row, expected):
        original, path, entry = row
        file = relative_asset(self.root, path)
        if not file.is_file():
            raise ValueError("mapped asset file is missing")
        meta = read(file.with_name(file.name + ".meta"))
        main = entry.get("editor_uuid") or entry.get("uuid") or meta.get("uuid")
        if not main or not meta.get("imported") or expanded(meta.get("uuid", "")) != expanded(main):
            raise ValueError("mapped asset is not imported with the expected main UUID")
        expected_importers = IMPORTERS.get(expected)
        subassets = entry.get("subassets", {})
        target = entry.get("reference_uuid")
        if target is None:
            suffix = original.partition("@")[2]
            preferred = SUBASSETS.get(suffix) or ("sprite-frame" if entry.get("kind") == "sprite_frame" else None)
            preferred = next(iter(expected_importers)) if expected_importers in ({"sprite-frame"}, {"texture"}) else preferred
            if preferred:
                choices = {uid for key, uid in subassets.items() if SUBASSETS.get(key) == preferred and uid}
                if len(choices) != 1:
                    raise ValueError(f"expected one {preferred} subasset, found {len(choices)}")
                target = choices.pop()
            else:
                target = main
        target = expanded(target)
        base, sep, sub_id = target.partition("@")
        UUID(base)
        if base != expanded(main):
            raise ValueError("mapped reference UUID belongs to a different main asset")
        desc = meta.get("subMetas", {}).get(sub_id, {}) if sep else meta
        if expanded(desc.get("uuid") or "") != target:
            raise ValueError("mapped subasset UUID does not exist")
        importer = desc.get("importer")
        if expected_importers and importer not in expected_importers:
            raise ValueError(f"expected {expected}, imported as {importer}")
        if importer == "bitmap-font":
            self.verify_bitmap_font(file, desc)
        return target, file.relative_to(self.root).as_posix()

    @staticmethod
    def verify_bitmap_font(file, meta):
        user = meta.get("userData", {})
        config = user.get("_fntConfig", {})
        if not config.get("fontDefDictionary") or not user.get("textureUuid"):
            raise ValueError("bitmap font metadata lacks glyphs or a linked texture")
        atlas = relative_asset(file.parent, config.get("atlasName"))
        if not atlas.is_file():
            raise ValueError("bitmap font atlas file is missing")
        atlas_meta = read(atlas.with_name(atlas.name + ".meta"))
        texture = user["textureUuid"]
        base, sep, sub = texture.partition("@")
        texture_meta = atlas_meta.get("subMetas", {}).get(sub, {}) if sep else atlas_meta
        valid_texture = (texture_meta.get("importer") == ("texture" if sep else "image")
                         and texture_meta.get("uuid") == texture)
        if not atlas_meta.get("imported") or atlas_meta.get("uuid") != base or not valid_texture:
            raise ValueError("bitmap font atlas metadata does not match its texture UUID")
        return {"atlas": config["atlasName"], "texture_uuid": texture,
                "glyphs": sorted(config["fontDefDictionary"])}


class ResourceBindings:
    def __init__(self, references, adapter):
        self.adapter = adapter
        self.edges = defaultdict(list)
        for edge in references:
            if edge.get("uuid"):
                self.edges[expanded(edge["uuid"])].append(edge)
        self.mapping = {}
        self.applied = []
        self.rejected = []

    def resolve(self, owner, original, path, expected):
        original = expanded(original)
        edges = self.edges[original]
        property_edges = [edge for edge in edges if edge.get("property") == path[-1]] if path else []
        direct = {edge["to"] for edge in (property_edges or edges) if edge.get("to") in self.adapter.entries}
        candidates = direct or self.adapter.index[original]
        targets, errors = set(), []
        for key in sorted(candidates):
            for row in self.adapter.entries[key]:
                try:
                    targets.add(self.adapter.target(row, expected))
                except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
                    errors.append({"asset": key, "path": row[1], "reason": str(exc)})
        if len(targets) != 1:
            reason = ("ambiguous imported resources" if targets else
                      "no valid imported resource" if candidates else "no mapping for source UUID")
            self.rejected.append({"uuid": original, "property": list(path), "reason": reason,
                                  "candidates": sorted(candidates), "errors": errors, "references": edges})
            return None
        target, file = targets.pop()
        self.mapping[target] = {"reference_uuid": target}
        self.applied.append({"original_uuid": original, "uuid": target, "path": file,
                             "property": list(path), "references": edges, "rejected_candidates": errors})
        return target


def normalize(adapter):
    output = {}
    errors = list(adapter.invalid)
    for key, rows in sorted(adapter.entries.items()):
        candidates = defaultdict(set)
        for row in rows:
            try:
                original, _, data = row
                kind = data.get("type")
                expected = kind if kind in IMPORTERS else None
                reference, path = adapter.target(row, expected)
                candidates[original, path, reference].add(bool(data.get("reference_uuid")))
            except (ValueError, OSError, KeyError, AttributeError, TypeError) as exc:
                errors.append({"asset": key, "path": row[1], "reason": str(exc)})
        if len(candidates) > 1:
            errors.append({"asset": key, "reason": "ambiguous imported resources", "candidates": sorted(candidates)})
        elif candidates:
            (original, path, reference), explicit = next(iter(candidates.items()))
            base = reference.partition("@")[0]
            row = {"original_uuid": original, "path": path, "uuid": base, "reference_uuid": reference}
            file = relative_asset(adapter.root, path)
            meta = read(file.with_name(file.name + ".meta"))
            subassets = {key: sub["uuid"] for key, sub in meta.get("subMetas", {}).items()
                         if SUBASSETS.get(key) == sub.get("importer") and SUBASSETS.get(key)
                         and sub.get("uuid") == f"{base}@{key}"}
            if subassets:
                row["subassets"] = subassets
                if reference == base and explicit == {False}:
                    del row["reference_uuid"]  # Keep type-based subasset selection for implicit mappings.
            output[key] = row
    return {"assets": output}, errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("normalize", help="verify assets/files input and write canonical assets mapping")
    audit.add_argument("--mapping", type=Path, required=True)
    audit.add_argument("--input", type=Path, help="optional M2 structure for checking declared references")
    audit.add_argument("--report", type=Path, required=True)
    font = commands.add_parser("bitmap-font", help="verify an imported .fnt and its texture metadata")
    font.add_argument("--asset", required=True, help=".fnt path under the asset root")
    for command in (audit, font):
        command.add_argument("--project", type=Path, required=True)
        command.add_argument("--resource-root", default=".", help="mapping path prefix under project assets")
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        assets = (args.project / "assets").resolve()
        if not assets.is_dir():
            raise ValueError("project assets directory is missing")
        root = relative_asset(assets, args.resource_root)
        if args.command == "bitmap-font":
            paths = [args.out.resolve()]
            inputs = []
        else:
            paths = [args.out.resolve(), args.report.resolve()]
            inputs = [path.resolve() for path in (args.mapping, args.input) if path]
        inputs.append((args.project / "package.json").resolve())
        if len(paths) != len(set(paths)) or any(p in inputs or p.is_relative_to(assets) for p in paths):
            raise ValueError("output paths must be distinct, outside project assets and separate from inputs")
        if args.command == "bitmap-font":
            file = relative_asset(root, args.asset)
            if file.suffix.lower() != ".fnt" or not file.is_file():
                raise ValueError("expected an existing .fnt")
            meta = read(file.with_name(file.name + ".meta"))
            if not meta.get("imported") or meta.get("importer") != "bitmap-font":
                raise ValueError("asset is not an imported BitmapFont")
            UUID(meta["uuid"])
            write(args.out, {"asset": args.asset, "font_uuid": meta["uuid"],
                             **ResourceMappingAdapter.verify_bitmap_font(file, meta)})
            return 0
        normalized, rejected = normalize(ResourceMappingAdapter(read(args.mapping), root))
        report = {"valid_entries": len(normalized["assets"]), "rejected": rejected,
                  "bound_references": [], "unresolved_references": []}
        if args.input:
            from .serialization import expected_asset_type

            references = read(args.input)["references"]
            bindings = ResourceBindings(references, ResourceMappingAdapter(normalized, root))
            for entry in references:
                if entry.get("uuid"):
                    prop = entry.get("property")
                    path = (prop,) if prop is not None else ()
                    expected = entry.get("expected_type") or expected_asset_type(path)
                    bindings.resolve(entry.get("from"), entry["uuid"], path, expected)
            report.update(bound_references=bindings.applied, unresolved_references=bindings.rejected)
        write(args.out, normalized)
        write(args.report, report)
        return int(bool(rejected or report["unresolved_references"]))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
