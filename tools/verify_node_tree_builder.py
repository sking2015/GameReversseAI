"""Compare the generated tree with the asset currently open in Cocos Creator."""

import argparse
import json
from pathlib import Path

from cocos_project_generator.node_tree_builder import difference, read, write_json
from tools.m3_editor_verify import Editor


INSPECT = """
const {director, Canvas, Camera, UITransform, Sprite, Label, UIOpacity} = require('cc');
const scene = director.getScene();
const asset = ASSET_SELECTOR;
const container = asset.mode === 'scene'
    ? scene.children.find(node => node.getComponent(Canvas))
    : scene.children.find(node => node.name === 'should_hide_in_hierarchy');
const root = container?.children.find(node => node.name === asset.root && !node.getComponent(Camera));
const authored = asset.wrapped ? root?.children[0] : root;
function snapshot(node) {
    const components = {};
    const ui = node.getComponent(UITransform);
    if (ui) components.UITransform = {size: [ui.width, ui.height], anchor: [ui.anchorX, ui.anchorY]};
    const sprite = node.getComponent(Sprite);
    if (sprite) components.Sprite = {uuid: sprite.spriteFrame?.uuid ?? null};
    const label = node.getComponent(Label);
    if (label) {
        const {r, g, b, a} = label.color;
        components.Label = {text: label.string, fontSize: label.fontSize, lineHeight: label.lineHeight, color: [r, g, b, a]};
    }
    const opacity = node.getComponent(UIOpacity);
    if (opacity) components.UIOpacity = {opacity: opacity.opacity};
    const {position, rotation, scale} = node;
    return {name: node.name, active: node.active, components, children: node.children.map(snapshot),
        position: [position.x, position.y, position.z], rotation: [rotation.x, rotation.y, rotation.z, rotation.w],
        scale: [scale.x, scale.y, scale.z]};
}
return JSON.stringify({scene: scene.name, uuid: scene.uuid, tree: authored ? snapshot(authored) : null});
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=("scene", "prefab"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    report = read(args.report)
    asset = report["outputs"][args.mode]
    label = Path(asset["path"]).stem
    selector = {"mode": args.mode, "root": label if asset.get("wrapped") else report["expected"]["name"],
                "wrapped": asset.get("wrapped", False)}
    with Editor(args.port) as editor:
        response = editor.call("execute_editor_script", code=INSPECT.replace("ASSET_SELECTOR", json.dumps(selector)))
        observed = json.loads(response["result"])
        if args.mode == "scene":
            current = editor.call("scene_manage", action="current")
            if current.get("sceneUuid") != asset["uuid"]:
                raise SystemExit(f"Unexpected open scene: {current}")
        elif observed["scene"] != f"{label}-scene":
            raise SystemExit(f"Unexpected prefab editing scene: {observed['scene']}")
    differences = difference(report["expected"], observed["tree"])
    write_json(args.out, {"asset": asset, "editor": observed, "differences": differences})
    print(f"{len(differences)} editor differences | {args.out}")
    return int(bool(differences))


if __name__ == "__main__":
    raise SystemExit(main())
