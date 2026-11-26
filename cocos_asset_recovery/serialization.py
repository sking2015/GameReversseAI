from dataclasses import dataclass
import json
import struct

from tools.m15_cocos_evidence import expanded_uuid


def uuid(value):
    try:
        return expanded_uuid(value)
    except ValueError:
        return value


def indexed(table, value):
    return uuid(table[value] if type(value) is int else value)


def asset_refs(value, path=()):
    if isinstance(value, dict):
        if isinstance(value.get("__uuid__"), str):
            yield {"uuid": uuid(value["__uuid__"]), "property": list(path)}
            return
        for key, child in value.items():
            yield from asset_refs(child, (*path, key))
    elif isinstance(value, list):
        for key, child in enumerate(value):
            yield from asset_refs(child, (*path, key))


@dataclass
class Document:
    root: int
    objects: list
    dependencies: list
    has_native: bool = False
    chunks: tuple = ()

    def root_object(self):
        return self.objects[self.root]


def dynamic(value):
    objects = value if isinstance(value, list) else [value]
    if not objects or not isinstance(objects[0], dict):
        raise ValueError("unsupported JSON serialization layout")
    return Document(0, objects, list(asset_refs(objects)))


def builtin(value):
    types = [
        ("cc.Vec2", "xy"), ("cc.Vec3", "xyz"), ("cc.Vec4", "xyzw"),
        ("cc.Quat", "xyzw"), ("cc.Color", ()), ("cc.Size", ("width", "height")),
        ("cc.Rect", ("x", "y", "width", "height")), ("cc.Mat4", ()),
    ]
    kind, keys = types[value[0]]
    if kind == "cc.Color":
        return {"__type__": kind, **{key: value[1] >> (index * 8) & 255 for index, key in enumerate("rgba")}}
    if kind == "cc.Mat4":
        return {"__type__": kind, "values": value[1:]}
    return {"__type__": kind, **dict(zip(keys, value[1:]))}


class Compiled:
    def __init__(self, shared, section):
        version, self.uuids, self.strings, self.classes, self.masks = shared
        if version != 1:
            raise ValueError(f"unsupported compiled format version: {version}")
        self.instances, self.types, self.refs, self.owners, self.keys, self.indices = section
        self.dependencies = [{"uuid": indexed(self.uuids, value), "dependency_index": i,
                              "property": self.key(self.keys[i])}
                             for i, value in enumerate(self.indices or [])]

    def key(self, value):
        return self.strings[value] if type(value) is int and value >= 0 else ~value if type(value) is int else value

    def class_name(self, index):
        definition = self.classes[index]
        return definition[0] if isinstance(definition, list) else definition

    def custom(self, index, value):
        return {"__type__": self.class_name(index), "__custom__": value}

    def class_object(self, value):
        mask = self.masks[value[0]]
        definition = self.classes[mask[0]]
        result = {"__type__": self.class_name(mask[0])}
        for index, item in enumerate(value[1:], 1):
            prop = mask[index]
            kind = 0 if index < mask[-1] else definition[prop + definition[2]]
            result[definition[1][prop]] = self.field(kind, item)
        return result

    def field(self, kind, value):
        if kind in {0, 7}:
            return value
        if kind == 1:
            return {"__id__": value if value >= 0 else self.refs[(~value) * 3 + 2]}
        if kind in {2, 3, 9}:
            element_type = {2: 1, 3: 6, 9: 4}[kind]
            return [self.field(element_type, item) for item in value]
        if kind == 4:
            return self.class_object(value)
        if kind in {5, 8}:
            return builtin(value)
        if kind == 6:
            return {"__uuid__": self.dependencies[value]["uuid"]}
        if kind == 10:
            return self.custom(value[0], value[1])
        if kind == 11:
            result = dict(value[0])
            for key, field_type, item in zip(value[1::3], value[2::3], value[3::3]):
                result[key] = self.field(field_type, item)
            return result
        if kind == 12:
            return [self.field(field_type, item) for field_type, item in zip(value[1:], value[0])]
        raise ValueError(f"unsupported compiled property type: {kind}")

    def decode(self):
        if not self.instances:
            raise ValueError("compiled section has no instances")
        root_info = self.instances[-1]
        root = (root_info if root_info >= 0 else ~root_info) if type(root_info) is int else 0
        has_native = type(root_info) is int and root_info < 0
        objects = self.instances[:-1] if type(root_info) is int else self.instances
        types = self.types or []
        split = len(objects) - len(types)
        decoded = [self.class_object(item) for item in objects[:split]]
        decoded.extend(self.custom(kind, item) if kind >= 0 else self.field(~kind, item)
                       for kind, item in zip(types, objects[split:]))
        refs = self.refs or []
        if refs:
            for offset in range(refs[-1] * 3, len(refs) - 1, 3):
                owner, prop, target = refs[offset:offset + 3]
                decoded[owner][self.key(prop)] = {"__id__": target}
        for owner, ref in zip(self.owners or [], self.dependencies):
            if type(owner) is int and 0 <= owner < len(decoded):
                ref["object"] = owner
                target = decoded[owner]
                key = ref["property"]
                if isinstance(target, dict) and isinstance(key, str):
                    target.setdefault(key, {"__uuid__": ref["uuid"]})
        return Document(root, decoded, self.dependencies, has_native)


def decode_document(value):
    if isinstance(value, list) and len(value) == 11 and type(value[0]) is int:
        return Compiled(value[:5], value[5:]).decode()
    return dynamic(value)


def ccon(data):
    if len(data) < 16:
        raise ValueError("truncated CCON header")
    magic, version, length, json_length = struct.unpack_from("<4sIII", data)
    offset = 16 + json_length
    if magic != b"CCON" or version != 1 or length != len(data) or offset > length:
        raise ValueError("invalid CCON framing")
    body = json.loads(data[16:offset])
    chunks = []
    while offset < length:
        offset = (offset + 7) & ~7
        if offset + 4 > length:
            raise ValueError("truncated CCON chunk size")
        size, = struct.unpack_from("<I", data, offset)
        offset += 4
        if offset + size > length:
            raise ValueError("truncated CCON chunk")
        chunks.append((offset, data[offset:offset + size]))
        offset += size
    document = decode_document(body)
    document.chunks = tuple(chunks)
    return document


def node_tree(doc):
    def lookup(value):
        if isinstance(value, dict) and type(value.get("__id__")) is int:
            return doc.objects[value["__id__"]]
        return value if isinstance(value, dict) else {}

    def node(raw, trail):
        object_id = raw.get("__id__")
        if object_id is not None and object_id in trail:
            return {"object": object_id, "cycle": True}
        value = lookup(raw)
        trail = (*trail, object_id) if object_id is not None else trail
        defaults = {"_lpos": {"x": 0, "y": 0, "z": 0},
                    "_lrot": {"x": 0, "y": 0, "z": 0, "w": 1},
                    "_lscale": {"x": 1, "y": 1, "z": 1}}
        transforms = {name: value.get(name, default) for name, default in defaults.items()}
        trs = value.get("_trs")
        if isinstance(trs, list) and len(trs) == 10:
            transforms = {"_lpos": dict(zip("xyz", trs[:3])), "_lrot": dict(zip("xyzw", trs[3:7])),
                          "_lscale": dict(zip("xyz", trs[7:]))}
        return {
            "object": object_id, "type": value.get("__type__"), "name": value.get("_name", ""),
            "position": transforms["_lpos"], "rotation": transforms["_lrot"],
            "scale": transforms["_lscale"], "euler": value.get("_euler"),
            "defaulted_transforms": [name for name in defaults if name not in value] if trs is None else [],
            "properties": {key: item for key, item in value.items() if key not in {"_children", "_components"}},
            "components": [{"object": item.get("__id__"), "properties": lookup(item)}
                           for item in value.get("_components", [])],
            "children": [node(item, trail) for item in value.get("_children", [])],
        }
    root = doc.root_object()
    if isinstance(root, dict):
        target = root.get("scene", root.get("data"))
        if isinstance(target, dict):
            return node(target, ())
        if root.get("__type__") in {"cc.Scene", "cc.Node"}:
            return node({"__id__": doc.root}, ())
    raise ValueError("scene or prefab root node could not be located")
