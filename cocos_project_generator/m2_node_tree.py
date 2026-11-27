"""Adapt CocosAssetRecovery structure reports to the editor serializer."""

from copy import deepcopy

from .compatibility import VersionCompatibility, engine_version
from .serialization import COMPONENTS


class M2Document:
    def __init__(self, source, spec, target_version, explicit_version):
        self.version = engine_version(source, explicit_version)
        self.compatibility = VersionCompatibility(self.version, target_version)
        self.source = spec["source"]
        self.asset = spec["asset"]
        self.objects = deepcopy(spec["objects"])
        self.tree = spec["tree"]
        self.references = spec["references"]
        self.defaults = []
        self.visited = set()
        self.mode = "scene" if self.tree["type"] == "cc.Scene" else "prefab"
        self.name = self.tree["name"]
        root_type, root_key = ("cc.SceneAsset", "scene") if self.mode == "scene" else ("cc.Prefab", "data")
        root = next((obj for obj in self.objects if isinstance(obj, dict) and obj.get("__type__") == root_type), {})
        if self.index(root.get(root_key, {}).get("__id__"), self.name) != self.tree["object"]:
            raise ValueError("M2 tree root and object table root disagree")
        if self.mode == "prefab" and "persistent" not in root:
            root["persistent"] = self.compatibility.profile["fields"]["cc.Prefab"]["persistent"]
            self.defaults.append({"type": root_type, "method": "explicit_editor_import_default",
                                  "property": "persistent", "value": root["persistent"]})
        self.node(self.tree, None, "")

    def index(self, index, path):
        if type(index) is not int or not 0 <= index < len(self.objects):
            raise ValueError(f"invalid M2 object index at {path}: {index}")
        return index

    def record_defaults(self, kind, properties, path):
        source = self.compatibility.profile["fields"].get(kind, {})
        target = self.compatibility.target_profile["fields"].get(kind, {})
        omitted = {key: value for key, value in source.items() if key not in properties and key != "_active"}
        for key, value in list(omitted.items()):
            if key in target and target[key] != value:
                properties[key] = deepcopy(value)
                self.defaults.append({"node": path, "type": kind, "method": "explicit_source_default",
                                      "property": key, "value": value})
                del omitted[key]
        if kind in COMPONENTS and "_enabled" not in properties:
            enabled = self.compatibility.profile["enabled"]
            if enabled == self.compatibility.target_profile["enabled"]:
                omitted["_enabled"] = enabled
            else:
                properties["_enabled"] = enabled
                self.defaults.append({"node": path, "type": kind, "method": "explicit_source_default",
                                      "property": "_enabled", "value": enabled})
        if omitted:
            self.defaults.append({"node": path, "type": kind, "method": "creator_constructor", "values": omitted})

    def node(self, entry, parent, path):
        path = f"{path}/{entry['name']}"
        index = self.index(entry["object"], path)
        if index in self.visited:
            raise ValueError(f"repeated node or cycle in M2 tree at {path}")
        self.visited.add(index)
        properties = {**self.objects[index], **entry["properties"], "_name": entry["name"]}
        if properties.get("__type__") != entry["type"] or entry["type"] not in {"cc.Node", "cc.Scene"}:
            raise ValueError(f"invalid node type at {path}")
        self.record_defaults(entry["type"], properties, path)
        if "_active" not in properties:
            active = self.compatibility.profile["fields"][entry["type"]]["_active"]
            properties["_active"] = active
            self.defaults.append({"node": path, "method": "explicit_engine_default", "property": "_active", "value": active})
        defaults = set(entry["defaulted_transforms"])
        properties.pop("_trs", None)
        for key, (display, kind, default) in self.compatibility.profile["transforms"].items():
            values = default if key in defaults else entry[display]
            properties[key] = {"__type__": kind, **{axis: values[axis] for axis in default}}
            if key in defaults:
                self.defaults.append({"node": path, "method": "explicit_engine_default", "property": key, "value": default})
        if parent is not None:
            properties["_parent"] = {"__id__": parent}
        properties["_components"] = [self.component(component, index, path) for component in entry["components"]]
        properties["_children"] = [{"__id__": self.node(child, index, path)} for child in entry["children"]]
        self.objects[index] = properties
        return index

    def component(self, entry, owner, path):
        index = entry["object"]
        props = deepcopy(entry["properties"])
        if index is not None:
            self.index(index, path)
            props = {**self.objects[index], **props}
        props["node"] = {"__id__": owner}
        self.record_defaults(props.get("__type__", ""), props, path)
        if index is None:
            return props
        self.objects[index] = props
        return {"__id__": index}
