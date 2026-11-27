"""Build a Creator 3.8 Scene and Prefab from an original JSON node tree."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
from uuid import UUID, uuid5

from web_resource_inspector.storage import write_json

from .analysis import read
from .m2_node_tree import M2Document
from .resource_mapping import ResourceBindings, ResourceMappingAdapter, relative_asset
from .project import encoded
from .serialization import Serializer


UI_LAYER = 1 << 25
SCENE_LAYER = 1 << 30
LABEL_CLAMP = 1
LABEL_ALIGN_CENTER = 1
COMPONENT_NAMES = {"UITransform": "cc.UITransform", "Sprite": "cc.Sprite",
                   "Label": "cc.Label", "UIOpacity": "cc.UIOpacity"}
TRANSFORMS = (("position", "_lpos", "cc.Vec3", "xyz", [0, 0, 0]),
              ("rotation", "_lrot", "cc.Quat", "xyzw", [0, 0, 0, 1]),
              ("scale", "_lscale", "cc.Vec3", "xyz", [1, 1, 1]))


def vector(kind, keys, data):
    return {"__type__": kind, **dict(zip(keys, data))}


def ref(index):
    return {"__id__": index}


def numbers(value, count, label):
    if not isinstance(value, list) or len(value) != count or any(
        type(item) not in {int, float} or not math.isfinite(item) for item in value
    ):
        raise ValueError(f"{label} must contain {count} finite numbers")
    return value


def color(value, label):
    values = numbers(value, 4, label)
    if any(type(item) is not int or not 0 <= item <= 255 for item in values):
        raise ValueError(f"{label} channels must be integers from 0 to 255")
    return vector("cc.Color", "rgba", values)


def sprite_frames(assets, source):
    frames, warnings = {}, []
    for alias, entry in source.items():
        try:
            target = relative_asset(assets, entry["path"])
            if not target.is_file():
                raise ValueError("source image is missing")
            meta = read(target.with_name(target.name + ".meta"))
            uid = entry["uuid"]
            base, separator, subid = uid.partition("@")
            UUID(base)
            sub = meta.get("subMetas", {}).get(subid, {})
            if not separator or sub.get("uuid") != uid or sub.get("importer") != "sprite-frame" or not meta.get("imported"):
                raise ValueError("Creator metadata does not contain the requested imported SpriteFrame UUID")
            frames[alias] = uid
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            warnings.append({"resource": alias, "reason": str(exc)})
    return frames, warnings


def normalize(node, frames, warnings, parent=""):
    name = node["name"]
    if not isinstance(name, str) or not name.strip():
        raise ValueError("each node needs a name")
    path = f"{parent}/{name}"
    active = node.get("active", True)
    if not isinstance(active, bool):
        raise ValueError(f"{path}.active must be a boolean")
    result = {"name": name, "active": active, "components": {}, "children": []}
    for key, _, _, keys, default in TRANSFORMS:
        result[key] = numbers(node.get(key, default), len(keys), f"{path}.{key}")
    rotation = result["rotation"]
    length = math.hypot(*rotation)
    if length == 0:
        raise ValueError(f"{path}.rotation cannot be a zero quaternion")
    result["rotation"] = [value / length for value in rotation]
    for key, spec in node.get("components", {}).items():
        if key not in COMPONENT_NAMES:
            warnings.append({"node": path, "component": key, "reason": "unsupported component", "input": spec})
            continue
        if not isinstance(spec, dict):
            raise ValueError(f"{path}.{key} must be a JSON object")
        if key == "UITransform":
            size = numbers(spec.get("size", [100, 100]), 2, f"{path}.size")
            if min(size) < 0:
                raise ValueError(f"{path}.size cannot be negative")
            props = {"size": size, "anchor": numbers(spec.get("anchor", [0.5, 0.5]), 2, f"{path}.anchor")}
        elif key == "Sprite":
            alias = spec.get("frame")
            uid = frames.get(alias) if isinstance(alias, str) else None
            if alias is not None and uid is None:
                warnings.append({"node": path, "component": key, "resource": alias, "reason": "SpriteFrame mapping unresolved"})
            props = {"uuid": uid}
        elif key == "Label":
            text = spec.get("text", "")
            if not isinstance(text, str):
                raise ValueError(f"{path}.text must be a string")
            size, line = numbers([spec.get("fontSize", 24), spec.get("lineHeight", 30)], 2, f"{path}.Label")
            if min(size, line) <= 0:
                raise ValueError(f"{path}.Label font size and line height must be positive")
            rgba = spec.get("color", [255, 255, 255, 255])
            color(rgba, f"{path}.Label.color")
            props = {"text": text, "fontSize": size, "lineHeight": line, "color": rgba}
        else:
            opacity = spec.get("opacity", 255)
            if type(opacity) is not int or not 0 <= opacity <= 255:
                raise ValueError(f"{path}.opacity must be an integer from 0 to 255")
            props = {"opacity": opacity}
        result["components"][key] = props
    if "UITransform" not in result["components"] and result["components"].keys() & {"Sprite", "Label"}:
        result["components"]["UITransform"] = {"size": [100, 100], "anchor": [0.5, 0.5]}
    result["children"] = [normalize(child, frames, warnings, path) for child in node.get("children", [])]
    return result


def component_data(kind, props):
    if kind == "UITransform":
        return {"_contentSize": vector("cc.Size", ("width", "height"), props["size"]),
                "_anchorPoint": vector("cc.Vec2", "xy", props["anchor"])}
    if kind == "Sprite":
        uid = props["uuid"]
        return {"_sizeMode": 0, "_spriteFrame": {"__uuid__": uid, "__expectedType__": "cc.SpriteFrame"} if uid else None}
    if kind == "Label":
        return {"_string": props["text"], "_fontSize": props["fontSize"], "_lineHeight": props["lineHeight"],
                "_color": color(props["color"], "Label color"), "_isSystemFontUsed": True,
                "_overflow": LABEL_CLAMP, "_horizontalAlign": LABEL_ALIGN_CENTER, "_verticalAlign": LABEL_ALIGN_CENTER}
    return {"_opacity": props["opacity"]}


class TreeDocument:
    def __init__(self, name):
        self.objects = []
        self.name = name

    def add(self, kind, **props):
        obj = {"__type__": kind, **props}
        self.objects.append(obj)
        return len(self.objects) - 1

    def component(self, node, kind, **props):
        index = self.add(kind, node=ref(node), _enabled=True, **props)
        self.objects[node]["_components"].append(ref(index))
        return index

    def node(self, name, parent=None, kind="cc.Node", layer=UI_LAYER, **props):
        index = self.add(kind, _name=name, _parent=ref(parent) if parent is not None else None,
                         _children=[], _components=[], _active=True, _layer=layer, **props)
        if parent is not None:
            self.objects[parent]["_children"].append(ref(index))
        return index

    def tree(self, node, parent):
        index = self.node(node["name"], parent)
        self.objects[index]["_active"] = node["active"]
        for key, prop, kind, keys, _ in TRANSFORMS:
            self.objects[index][prop] = vector(kind, keys, node[key])
        for kind, props in node["components"].items():
            self.component(index, COMPONENT_NAMES[kind], **component_data(kind, props))
        for child in node["children"]:
            self.tree(child, index)
        return index

    def create(self, tree, mode, uid, frames, size):
        self.add("cc.SceneAsset" if mode == "scene" else "cc.Prefab", _name=self.name)
        if mode == "scene":
            scene = self.node(self.name, kind="cc.Scene", layer=SCENE_LAYER)
            self.objects[0]["scene"] = ref(scene)
            w, h = size
            canvas = self.node("Canvas", scene, _lpos=vector("cc.Vec3", "xyz", [w / 2, h / 2, 0]))
            camera = self.node("Camera", canvas, layer=SCENE_LAYER, _lpos=vector("cc.Vec3", "xyz", [0, 0, 1000]))
            lens = self.component(camera, "cc.Camera", _projection=1, _orthoHeight=h / 2,
                                  _near=1, _far=2000, _visibility=UI_LAYER,
                                  _clearFlags=7, _color=color([15, 24, 39, 255], "background"))
            self.component(canvas, "cc.UITransform", **component_data("UITransform", {"size": size, "anchor": [.5, .5]}))
            self.component(canvas, "cc.Canvas", _cameraComponent=ref(lens), _alignCanvasWithScreen=True)
            self.tree(tree, canvas)
        else:
            # Creator renames the prefab root to match the asset filename on import.
            root = self.node(self.name) if tree["name"] != self.name else None
            authored = self.tree(tree, root)
            self.objects[0].update(data=ref(authored if root is None else root), persistent=False)
        mapper = {value: {"reference_uuid": value} for value in frames.values()}
        missing = []
        serializer = Serializer({"objects": self.objects}, uid, mapper, lambda owner, value, path, expected: value,
                                missing, None)
        result = serializer.serialize(mode, self.name, uid)
        if missing or serializer.unsupported:
            raise ValueError("generated object graph has unresolved internal references")
        return result


def snapshot_file(objects, mode, wrapped=False):
    def item(ref_value):
        return objects[ref_value["__id__"]]

    def values(data, keys):
        return [data[key] for key in keys]

    def node(record):
        result = {"name": record["_name"], "active": record["_active"],
                  "children": [node(item(child)) for child in record["_children"]], "components": {}}
        for key, prop, _, keys, _ in TRANSFORMS:
            result[key] = values(record[prop], keys)
        for component_ref in record["_components"]:
            component = item(component_ref)
            kind = component["__type__"].removeprefix("cc.")
            if kind == "UITransform":
                data = {"size": values(component["_contentSize"], ("width", "height")),
                        "anchor": values(component["_anchorPoint"], "xy")}
            elif kind == "Sprite":
                data = {"uuid": (component["_spriteFrame"] or {}).get("__uuid__")}
            elif kind == "Label":
                data = {"text": component["_string"], "fontSize": component["_fontSize"],
                        "lineHeight": component["_lineHeight"], "color": values(component["_color"], "rgba")}
            else:
                data = {"opacity": component["_opacity"]}
            result["components"][kind] = data
        return result

    asset = objects[0]
    if mode == "prefab":
        root = item(asset["data"])
        return node(item(root["_children"][0]) if wrapped else root)
    canvas = next(value for value in (item(x) for x in item(asset["scene"])["_children"]) if value["_name"] == "Canvas")
    return node(item(canvas["_children"][1]))


def difference(expected, observed, path="$"):
    if isinstance(expected, dict) and isinstance(observed, dict) and expected.keys() == observed.keys():
        return [entry for key in expected for entry in difference(expected[key], observed[key], f"{path}.{key}")]
    if isinstance(expected, list) and isinstance(observed, list) and len(expected) == len(observed):
        return [entry for index, value in enumerate(expected) for entry in difference(value, observed[index], f"{path}[{index}]")]
    if type(expected) in {int, float} and type(observed) in {int, float} and math.isclose(expected, observed, abs_tol=1e-5):
        return []
    if expected == observed and type(expected) is type(observed):
        return []
    return [{"path": path, "expected": expected, "actual": observed}]


def asset_digest(raw):
    # Ignore Creator's formatting-only import changes, including 0.0 becoming 0.
    document = json.loads(raw, parse_int=float)
    return sha256(json.dumps(document, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def build(project, source, resources, directory, report, replace_generated=False, output_format="auto",
          engine_version=None, resource_root="."):
    project = project.resolve()
    config = read(project / "package.json")
    assets = (project / "assets").resolve()
    if not assets.is_dir() or "creator" not in config:
        raise ValueError("expected an existing Cocos Creator project")
    project_uuid = UUID(config["uuid"])
    if report.resolve().is_relative_to(assets):
        raise ValueError("comparison report must be outside project assets")
    spec = read(source)
    m2 = M2Document(source, spec, config["creator"]["version"], engine_version) if "tree" in spec else None
    name = m2.name if m2 else spec["name"]
    if not name or name in {".", ".."} or name[-1] in ". " or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        raise ValueError("invalid scene and prefab filename")
    mapping = read(resources)
    if m2:
        if output_format not in ("auto", m2.mode):
            raise ValueError(f"this M2 input describes one {m2.mode}; use its corresponding output format")
        output_format = m2.mode
        adapter = ResourceMappingAdapter(mapping, relative_asset(assets, resource_root))
        bindings = ResourceBindings(m2.references, adapter)
        tree, warnings = m2.tree, []
    else:
        size = numbers(spec.get("canvasSize", [720, 720]), 2, "canvasSize")
        if min(size) <= 0:
            raise ValueError("canvasSize must be positive")
        frames, warnings = sprite_frames(assets, mapping)
        tree = normalize(spec["root"], frames, warnings)
        if output_format == "auto":
            output_format = "both"
    folder = relative_asset(assets, directory)
    directory_key = folder.relative_to(assets).as_posix()
    state = project / ".cocos-project-generator" / f"node-tree-{uuid5(project_uuid, directory_key + '/' + name)}.json"
    if report.resolve() in {source.resolve(), resources.resolve(), state.resolve(), project / "package.json"}:
        raise ValueError("comparison report would overwrite another builder file")
    previous = read(state) if state.exists() else {}
    output, hashes, assets_info = {}, dict(previous), {}
    for mode, version in (("scene", "1.1.27"), ("prefab", "1.1.50")):
        if output_format not in ("both", mode):
            continue
        path = folder / f"{name}.{mode}"
        meta = path.with_name(path.name + ".meta")
        file_name = path.relative_to(assets).as_posix()
        uid = str(uuid5(project_uuid, file_name))
        if m2:
            serializer = Serializer({"objects": m2.objects}, m2.asset, bindings.mapping, bindings.resolve,
                                    warnings, None, m2.compatibility)
            data = serializer.serialize(mode, name, uid)
        else:
            data = TreeDocument(name).create(tree, mode, uid, frames, size)
        hashes[mode] = asset_digest(encoded(data))
        if path.exists():
            if mode not in previous:
                raise ValueError(f"refusing to overwrite an unmanaged asset: {path}")
            existing = path.read_bytes()
            try:
                existing_digest = asset_digest(existing)
            except (ValueError, UnicodeError):
                existing_digest = None
            if (existing_digest != hashes[mode] and existing_digest != previous[mode]
                    and sha256(existing).hexdigest() != previous[mode]):
                if not replace_generated:
                    raise ValueError(f"generated asset has edits: {path}; use --replace-generated to back it up")
                backup = state.parent / "backups" / state.stem / sha256(existing).hexdigest() / path.name
                backup.parent.mkdir(parents=True, exist_ok=True)
                backup.write_bytes(existing)
        if meta.exists():
            if mode not in previous or read(meta).get("uuid") != uid:
                raise ValueError(f"refusing to overwrite unrelated asset metadata: {meta}")
        else:
            output[meta] = {"ver": version, "importer": mode, "imported": False, "uuid": uid,
                            "subMetas": {}, "files": [], "userData": {}}
        output[path] = data
        assets_info[mode] = {"path": str(path), "uri": "db://assets/" + file_name, "uuid": uid,
                             "wrapped": mode == "prefab" and tree["name"] != name}
    for path, data in output.items():
        if not path.exists() or path.read_bytes() != encoded(data):
            write_json(path, data)
    write_json(state, hashes)
    for mode, info in assets_info.items():
        path = Path(info["path"])
        info["sha256"] = sha256(path.read_bytes()).hexdigest()
        saved = read(path)
        expected, actual = ((output[path], saved) if m2 else
                            (tree, snapshot_file(saved, mode, info["wrapped"])))
        info["differences"] = difference(expected, actual)
    result = {"input": str(source), "resources": str(resources), "expected": tree,
              "outputs": assets_info, "warnings": warnings}
    if m2:
        result.update({"source_asset": m2.asset, "source_evidence": m2.source, "creator_version": m2.version,
                       "default_policy": "Explicit transform defaults come from the version profile. Other omitted fields use Creator constructors.",
                       "defaulted_properties": m2.defaults, "missing_components": serializer.unsupported,
                       "component_counts": dict(serializer.component_counts), "bindings": bindings.applied,
                       "missing_resources": bindings.rejected, "invalid_mapping_rows": adapter.invalid,
                       "compatibility": m2.compatibility.report()})
    write_json(report, result)
    if any(info["differences"] for info in assets_info.values()):
        raise ValueError(f"saved assets did not match input; details in {report}")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="NodeTreeBuilder", description=__doc__)
    for option in ("project", "input", "resources", "report"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--directory", default="NodeTreeGenerated")
    parser.add_argument("--format", choices=("auto", "scene", "prefab", "both"), default="auto")
    parser.add_argument("--engine-version", help="Source engine version for a standalone M2 structure report")
    parser.add_argument("--resource-root", default=".", help="Resource mapping path prefix relative to project assets")
    parser.add_argument("--replace-generated", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = build(args.project, args.input, args.resources, args.directory, args.report,
                       args.replace_generated, args.format, args.engine_version, args.resource_root)
    except (OSError, TypeError, ValueError, KeyError, RecursionError) as exc:
        print(f"NodeTreeBuilder: {exc}", file=sys.stderr)
        return 2
    for record in result["outputs"].values():
        print(record["path"])
    unverified = len(result.get("compatibility", {}).get("unverified_properties", []))
    print(f"{len(result['warnings'])} conversion warnings, {unverified} unverified properties, "
          f"{len(result.get('missing_components', []))} missing components | {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
