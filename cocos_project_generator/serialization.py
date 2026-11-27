from collections import Counter
from copy import deepcopy
import uuid


COMPONENTS = frozenset({
    "cc.Canvas", "cc.Camera", "cc.UITransform", "cc.Sprite", "cc.Label", "cc.UIOpacity",
    "cc.Widget", "cc.Layout", "cc.Button", "cc.Mask", "cc.Graphics", "sp.Skeleton", "cc.AudioSource",
})
OBJECTS = COMPONENTS | {
    "cc.SceneAsset", "cc.Scene", "cc.Node", "cc.Prefab", "cc.PrefabInfo", "cc.PrefabInstance",
    "cc.CompPrefabInfo", "cc.TargetInfo", "CCPropertyOverrideInfo", "cc.TargetOverrideInfo",
    "cc.MountedChildrenInfo", "cc.MountedComponentsInfo", "cc.SceneGlobals", "cc.AmbientInfo",
    "cc.ShadowsInfo", "cc.SkyboxInfo", "cc.FogInfo", "cc.OctreeInfo", "cc.SkinInfo",
    "cc.LightProbeInfo", "cc.PostSettingsInfo", "cc.Vec2", "cc.Vec3", "cc.Vec4", "cc.Quat",
    "cc.Color", "cc.Size", "cc.Rect", "cc.Mat4", "sp.SpineSocket",
}


def expected_asset_type(path):
    if not path:
        return None
    return {"_spriteFrame": "cc.SpriteFrame", "spriteFrame": "cc.SpriteFrame",
            "_skeletonData": "sp.SkeletonData", "_font": "cc.Font",
            "asset": "cc.Prefab" if "cc.PrefabInfo" in path else None}.get(path[-1])


class Serializer:
    def __init__(self, structure, asset, mapping, resolve, unresolved, placeholder, compatibility=None):
        self.structure = structure
        self.asset = asset
        self.objects = structure["objects"]
        self.mapping = mapping
        self.resolve = resolve
        self.unresolved = unresolved
        self.placeholder = placeholder
        self.compatibility = compatibility
        self.component_counts = Counter()
        self.unsupported = []
        self.result = []
        self.ids = {}
        self.nodes = []

    def record(self, path, reason, **details):
        self.unresolved.append({"asset": self.asset, "property": list(path), "reason": reason, **details})

    def asset_ref(self, value, path):
        old = value["__uuid__"]
        expected = value.get("__expectedType__") or expected_asset_type(path)
        key = self.resolve(self.asset, old, path, expected)
        entry = self.mapping.get(key, {})
        target = entry.get("reference_uuid")
        if target:
            return {**value, "__uuid__": target}
        substitute = self.placeholder if expected == "cc.SpriteFrame" else None
        self.record(path, "no imported target", original_uuid=old, expected_type=expected,
                    target_asset=key, placeholder_uuid=substitute)
        return {"__uuid__": substitute, "__expectedType__": expected} if substitute else None

    def reference(self, source, path):
        if type(source) is not int or not 0 <= source < len(self.objects):
            self.record(path, "object index out of range", original_object=source)
            return None
        if source in self.ids:
            return {"__id__": self.ids[source]}
        value = self.objects[source]
        if not isinstance(value, dict) or value.get("__type__") not in OBJECTS:
            self.record(path, "referenced object type is unsupported", original_object=source,
                        original_type=value.get("__type__") if isinstance(value, dict) else None)
            return None
        index = len(self.result)
        self.ids[source] = index
        self.result.append(None)
        self.result[index] = self.convert_object(value, (*path, source), index)
        return {"__id__": index}

    def component(self, value, path, node):
        original = self.objects[value["__id__"]] if isinstance(value, dict) and "__id__" in value else value
        if not isinstance(original, dict):
            self.record(path, "invalid component record")
            return None
        kind = original.get("__type__", "(unknown)")
        if kind not in COMPONENTS:
            self.unsupported.append({"asset": self.asset, "node": node, "property": list(path),
                                     "type": kind, "original": deepcopy(original)})
            return None
        self.component_counts[kind] += 1
        if "__id__" in value:
            return self.reference(value["__id__"], path)
        index = len(self.result)
        self.result.append(None)
        self.result[index] = self.convert_object(original, path, index)
        return {"__id__": index}

    def value(self, value, path):
        if isinstance(value, dict):
            if "__uuid__" in value:
                return self.asset_ref(value, path)
            if "__id__" in value:
                return self.reference(value["__id__"], path)
            if "__type__" in value:
                if value["__type__"] not in OBJECTS:
                    self.record(path, "inline typed property unsupported", original=value)
                    return None
                return self.convert_object(value, path)
            return {key: self.value(item, (*path, key)) for key, item in value.items()}
        if isinstance(value, list):
            return [self.value(item, (*path, index)) for index, item in enumerate(value)]
        return value

    def convert_object(self, value, path, index=None):
        kind = value["__type__"]
        anchor = (*path, kind)
        if self.compatibility:
            self.compatibility.check(kind, value, anchor)
        result = {"__type__": kind}
        for key, item in value.items():
            if key == "__type__":
                continue
            if key == "_components" and kind in {"cc.Node", "cc.Scene"}:
                components = [self.component(comp, (*anchor, key, slot), value.get("_name"))
                              for slot, comp in enumerate(item)]
                result[key] = [comp for comp in components if comp is not None]
            elif kind == "cc.Button" and key in {"clickEvents", "_clickEvents"} and item:
                self.record((*anchor, key), "event handlers preserved in report", original=item)
                result[key] = []
            else:
                result[key] = self.value(item, (*anchor, key))
        if kind == "cc.Label" and value.get("_isSystemFontUsed") is False and not result.get("_font"):
            result["_font"] = None
            result["_isSystemFontUsed"] = True
            result["_fontFamily"] = value.get("_fontFamily") or "Arial"
            self.record((*anchor, "_font"), "system font fallback",
                        font_family=result["_fontFamily"], original=value.get("_font"))
        if kind in {"cc.Node", "cc.Scene"} and index is not None:
            trs = result.pop("_trs", None)
            if isinstance(trs, list) and len(trs) == 10:
                result["_lpos"] = {"__type__": "cc.Vec3", **dict(zip("xyz", trs[:3]))}
                result["_lrot"] = {"__type__": "cc.Quat", **dict(zip("xyzw", trs[3:7]))}
                result["_lscale"] = {"__type__": "cc.Vec3", **dict(zip("xyz", trs[7:]))}
            self.nodes.append(index)
            result.setdefault("_children", [])
            result["_children"] = [item for item in result["_children"] if item is not None]
            result.setdefault("_components", [])
            result.setdefault("_active", True)
            result.setdefault("_id", self.file_id(index))
        return result

    def file_id(self, index):
        return uuid.uuid5(uuid.NAMESPACE_URL, f"{self.asset}/object/{index}").hex[:22]

    def add_prefab_info(self, root):
        for index in self.nodes:
            node = self.result[index]
            if not node.get("_prefab"):
                node["_prefab"] = {"__id__": len(self.result)}
                self.result.append({"__type__": "cc.PrefabInfo", "root": root, "asset": {"__id__": 0},
                                    "fileId": self.file_id(index), "instance": None})
            for item in node["_components"]:
                component = self.result[item["__id__"]]
                if not component.get("__prefab"):
                    component["__prefab"] = {"__id__": len(self.result)}
                    self.result.append({"__type__": "cc.CompPrefabInfo", "fileId": self.file_id(item["__id__"])})

    def serialize(self, kind, name, new_uuid):
        root_type = "cc.SceneAsset" if kind == "scene" else "cc.Prefab"
        root_index = next(index for index, item in enumerate(self.objects)
                          if isinstance(item, dict) and item.get("__type__") == root_type)
        output = self.reference(root_index, ())
        if output != {"__id__": 0}:
            raise ValueError("failed to assemble root object")
        self.result[0]["_name"] = name
        key = "scene" if kind == "scene" else "data"
        node_ref = self.result[0].get(key)
        if not isinstance(node_ref, dict) or "__id__" not in node_ref:
            raise ValueError("root node is not an indexed editor object")
        node = self.result[node_ref["__id__"]]
        if kind == "prefab":
            self.add_prefab_info(node_ref)
        else:
            node["_id"] = new_uuid
            if not node.get("_globals"):
                node["_globals"] = {"__type__": "cc.SceneGlobals"}
        return self.result
