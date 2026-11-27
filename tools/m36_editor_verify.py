"""Read the generated Pixel Lab scene and prefab back from Creator."""

import argparse
import json
from pathlib import Path
import time

from cocos_project_generator.analysis import read, write
from tools.m3_editor_verify import Editor
from tools.m36_fixture import identifier


def snapshot(editor, program, mode, name, uuid, uri):
    variables = json.dumps({"scene": mode == "scene", "name": name})
    for attempt in range(80):
        state = editor.call("execute_editor_script", code=program + """
        const cc = require('cc');
        const {scene: isScene, name} = SELECTOR;
        const root = cc.director.getScene();
        const panel = isScene ? root?.getChildByName('Canvas')?.getChildByName('ReferencePanel')
            : root?.getChildByName('should_hide_in_hierarchy')?.getChildByName(name);
        return JSON.stringify({scene: root?.name, panel: panel ? inspectPanel(cc, panel) : null});
        """.replace("SELECTOR", variables))
        details = json.loads(state["result"])
        current = editor.call("scene_manage", action="current")
        if details["panel"] and (current.get("sceneUuid") == uuid if mode == "scene"
                                 else details["scene"] == f"{name}-scene"):
            return details
        # Creator can consume the first open request by leaving prefab edit mode.
        if mode == "scene" and attempt == 12 and current.get("sceneUuid") != uuid:
            editor.call("scene_manage", action="open", scene=uri)
        time.sleep(0.25)
    raise ValueError(f"editor did not finish opening {name}")


def load_snapshot(editor, program, mode, uuid):
    descriptor = json.dumps({"scene": mode == "scene", "uuid": uuid})
    answer = editor.call("execute_editor_script", code=program + """
    const cc = require('cc');
    const {scene: isScene, uuid} = SELECTOR;
    const asset = await new Promise((resolve, reject) =>
        cc.assetManager.loadAny(uuid, (error, result) => error ? reject(error) : resolve(result)));
    if (isScene ? !(asset instanceof cc.SceneAsset) : !(asset instanceof cc.Prefab)) {
        throw new Error('Unexpected imported asset class for ' + uuid);
    }
    const root = isScene ? asset.scene : cc.instantiate(asset);
    if (isScene) root._load();
    try {
        const panel = isScene ? root.getChildByName('Canvas').getChildByName('ReferencePanel') : root;
        return JSON.stringify({scene: root.name, panel: inspectPanel(cc, panel)});
    } finally {
        if (!isScene) root.destroy();
    }
    """.replace("SELECTOR", descriptor))
    return json.loads(answer["result"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", type=Path, help="NodeTreeBuilder scene report")
    parser.add_argument("--prefab", type=Path, help="NodeTreeBuilder prefab report")
    parser.add_argument("--mapping", type=Path, help="CocosProjectGenerator output UUID mapping")
    parser.add_argument("--namespace", default="M36Project")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--port", type=int, default=3001)
    parser.add_argument("--open", action="store_true", help="also switch the editor's active scene and prefab tabs")
    args = parser.parse_args()
    if bool(args.mapping) == bool(args.scene or args.prefab) or (not args.mapping and not (args.scene and args.prefab)):
        parser.error("provide --mapping or both --scene and --prefab")
    script = Path(__file__).with_name("m36_preview.cjs").read_text(encoding="utf-8")
    inspection = script[script.index("function inspectPanel("):script.index("async function preview(")]
    results = {"read_mode": "active_tabs" if args.open else "asset_manager"}
    expected_font = identifier("target/font")
    expected_badge = {}
    with Editor(args.port) as editor:
        project = Path(editor.call("execute_editor_script", code="return Editor.Project.path;")["result"]).resolve()
        results["project"] = str(project)
        for mode, source in (("scene", args.scene), ("prefab", args.prefab)):
            if args.mapping:
                mapping = read(args.mapping)["assets"]
                source_id = identifier("source/" + ("panel" if mode == "prefab" else mode))
                asset = next(entry for entry in mapping.values() if entry["original_uuid"] == source_id)
                path = f"{args.namespace}/{asset['path']}"
                asset = {**asset, "path": str(project / "assets" / path), "uri": "db://assets/" + path}
                expected_badge[mode] = next(entry["reference_uuid"] for entry in mapping.values()
                                            if entry["original_uuid"] == identifier("source/badge"))
            else:
                report = read(source)
                asset = report["outputs"][mode]
                expected_badge[mode] = next(entry["uuid"] for entry in report["bindings"]
                                            if entry["original_uuid"] == identifier("source/badge"))
            if project not in Path(asset["path"]).resolve().parents:
                raise ValueError(f"editor is open in {project}, not the generated asset's project")
            if not args.open:
                results[mode] = load_snapshot(editor, inspection, mode, asset["uuid"])
            else:
                if mode == "scene":
                    editor.call("scene_manage", action="open", scene=asset["uri"])
                else:
                    editor.call("prefab_edit", action="open", uuid=asset["uuid"])
                results[mode] = snapshot(editor, inspection, mode, Path(asset["path"]).stem, asset["uuid"], asset["uri"])
    mismatches = []
    for mode in ("scene", "prefab"):
        panel = results[mode]["panel"]
        expected = {"children": ["ReferenceTitle", "Flow", "WidgetReference", "GeometryIcon", "NestedBadge"],
                    "text": "LAB", "font": expected_font, "bitmap": True, "glyphs": ["65", "66", "76"],
                    "textureSize": [64, 32], "systemFont": False, "anchor": [.5, .5], "opacityEnabled": False,
                    "buttonTargetIsIcon": True, "nestedPosition": [145, 30, 0], "nestedAsset": expected_badge[mode]}
        for key, value in expected.items():
            if panel.get(key) != value:
                mismatches.append({"mode": mode, "field": key, "expected": value, "actual": panel.get(key)})
        if not panel.get("spriteFrame") or panel.get("nestedSpriteFrame") != panel["spriteFrame"]:
            mismatches.append({"mode": mode, "field": "nestedSpriteFrame", "actual": panel.get("nestedSpriteFrame")})
    results["mismatches"] = mismatches
    write(args.out, results)
    print(f"{len(mismatches)} editor mismatches | {args.out}")
    return int(bool(mismatches))


if __name__ == "__main__":
    raise SystemExit(main())
