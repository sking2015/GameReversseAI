"""Open a generated M2 asset and compare its live Creator tree to the M2 report."""

import argparse
import json
from pathlib import Path
import time

from cocos_project_generator.compatibility import OBSERVED_DEFAULTS, TRANSFORM_DEFAULTS
from cocos_project_generator.node_tree_builder import difference, read, write_json
from cocos_project_generator.serialization import COMPONENTS
from tools.m3_editor_verify import Editor


SNAPSHOT = """
const {director, js} = require('cc');
const {mode, name} = SELECTOR;
const scene = director.getScene();
const root = mode === 'scene' ? scene
    : scene.children.find(n => n.name === 'should_hide_in_hierarchy')?.getChildByName(name);
function snap(node) {
    const {position: {x, y, z}, rotation: q, scale: s} = node;
    function props(c, type) {
        switch (type) {
            case 'cc.UITransform': return {size: [c.width, c.height], anchor: [c.anchorX, c.anchorY]};
            case 'cc.Sprite': return {frame: c.spriteFrame?.uuid ?? null, sizeMode: c.sizeMode};
            case 'cc.Label': return {text: c.string, fontSize: c.fontSize, lineHeight: c.lineHeight,
                horizontal: c.horizontalAlign, vertical: c.verticalAlign, overflow: c.overflow};
            case 'cc.UIOpacity': return {opacity: c.opacity};
            default: return {};
        }
    }
    const components = node.components.map(c => {
        const type = js.getClassName(c);
        return {type, enabled: c.enabled, ...props(c, type)};
    });
    const children = node.children.filter(n => node !== scene || !['Editor Scene Foreground', 'Editor Scene Background'].includes(n.name));
    return {name: node.name, active: node.active, position: [x, y, z],
        rotation: [q.x, q.y, q.z, q.w], scale: [s.x, s.y, s.z], components, children: children.map(snap)};
}
return JSON.stringify({scene: scene.name, tree: root ? snap(root) : null});
"""


def component_value(entry, bindings):
    props = entry["properties"]
    kind = props["__type__"]
    defaults = OBSERVED_DEFAULTS.get(kind, {})
    result = {"type": kind, "enabled": props.get("_enabled", True)}
    if kind == "cc.UITransform":
        size, anchor = props.get("_contentSize"), props.get("_anchorPoint")
        result.update(size=[size["width"], size["height"]] if size else defaults["_contentSize"],
                      anchor=[anchor["x"], anchor["y"]] if anchor else defaults["_anchorPoint"])
    elif kind == "cc.Sprite":
        frame = props.get("_spriteFrame") or {}
        result.update(frame=bindings.get(frame.get("__uuid__")), sizeMode=props.get("_sizeMode", defaults["_sizeMode"]))
    elif kind == "cc.Label":
        for field, key in (("text", "_string"), ("fontSize", "_fontSize"), ("lineHeight", "_lineHeight"),
                           ("horizontal", "_horizontalAlign"), ("vertical", "_verticalAlign"), ("overflow", "_overflow")):
            result[field] = props.get(key, defaults[key])
    elif kind == "cc.UIOpacity":
        result["opacity"] = props.get("_opacity", defaults["_opacity"])
    return result


def expected_tree(node, bindings):
    result = {"name": node["name"], "active": node["properties"].get("_active", True)}
    for key, (label, _, default) in TRANSFORM_DEFAULTS.items():
        value = default if key in node["defaulted_transforms"] else node[label]
        result[label] = [value[axis] for axis in default]
    result["components"] = [component_value(entry, bindings) for entry in node["components"]
                            if entry["properties"]["__type__"] in COMPONENTS]
    result["children"] = [expected_tree(child, bindings) for child in node["children"]]
    return result


def verify(report, out, screenshot, port):
    mode, asset = next(iter(report["outputs"].items()))
    name = report["expected"]["name"]
    program = SNAPSHOT.replace("SELECTOR", json.dumps({"mode": mode, "name": name}))
    with Editor(port) as editor:
        project = editor.call("execute_editor_script", code="return Editor.Project.path;")["result"]
        if Path(project).resolve() not in Path(asset["path"]).resolve().parents:
            raise ValueError(f"wrong editor project: {project}")
        if mode == "scene":
            editor.call("scene_manage", action="open", scene=asset["uri"])
        else:
            editor.call("prefab_edit", action="open", uuid=asset["uuid"])
        for _ in range(30):
            observed = json.loads(editor.call("execute_editor_script", code=program)["result"])
            current = editor.call("scene_manage", action="current")
            if observed["tree"] and (current.get("sceneUuid") == asset["uuid"] if mode == "scene"
                                     else observed["scene"] == f"{name}-scene"):
                break
            time.sleep(0.2)
        else:
            raise ValueError(f"editor did not finish opening {asset['uri']}")
        if screenshot:
            editor.call("debug_screenshot", target="window", maxWidth=1400, savePath=str(screenshot.resolve()))
    bindings = {entry["original_uuid"]: entry["uuid"] for entry in report["bindings"]}
    expected = expected_tree(report["expected"], bindings)
    differences = difference(expected, observed["tree"])
    write_json(out, {"asset": asset, "project": project, "expected": expected, "actual": observed, "differences": differences})
    print(f"{len(differences)} editor differences | {out}")
    return int(bool(differences))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    return verify(read(args.report), args.out, args.screenshot, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
