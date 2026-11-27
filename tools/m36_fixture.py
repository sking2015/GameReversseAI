"""Prepare an original Creator baseline and write two equivalent import maps."""

import argparse
import json
from pathlib import Path
from shutil import copy2, copytree
from uuid import NAMESPACE_URL, uuid5

from PIL import Image, ImageDraw

from cocos_project_generator.analysis import read, write


GLYPHS = {
    "L": ("100", "100", "100", "100", "111"),
    "A": ("010", "101", "111", "101", "101"),
    "B": ("110", "101", "110", "101", "110"),
}


def identifier(kind):
    return str(uuid5(NAMESPACE_URL, "GameReverseAI/original/M3.6/" + kind))


def font(folder, role):
    folder.mkdir(parents=True, exist_ok=True)
    atlas = Image.new("RGBA", (64, 32))
    draw = ImageDraw.Draw(atlas)
    lines = ['info face="Pixel Lab" size=24 bold=0 italic=0 charset="" unicode=1 stretchH=100 smooth=0 '
             'aa=1 padding=0,0,0,0 spacing=0,0',
             "common lineHeight=24 base=20 scaleW=64 scaleH=32 pages=1 packed=0",
             'page id=0 file="PixelLab.png"', "chars count=3"]
    for index, (letter, pixels) in enumerate(GLYPHS.items()):
        offset = 1 + index * 20
        for y, row in enumerate(pixels):
            for x, pixel in enumerate(row):
                if pixel == "1":
                    px, py = offset + x * 4, y * 4
                    draw.rectangle((px, py, px + 3, py + 3), fill=(243, 174, 69, 255))
        lines.append(f"char id={ord(letter)} x={offset} y=0 width=12 height=20 "
                     "xoffset=0 yoffset=0 xadvance=16 page=0 chnl=15")
    atlas.save(folder / "PixelLab.png")
    (folder / "PixelLab.fnt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write(folder / "PixelLab.fnt.meta", {"ver": "1.0.0", "importer": "bitmap-font", "imported": False,
                                         "uuid": identifier(role + "/font"), "files": [],
                                         "subMetas": {}, "userData": {}})


def ref(index):
    return {"__id__": index}


def add(document, kind, **properties):
    index = len(document)
    document.append({"__type__": kind, **properties})
    return ref(index)


def find_node(document, name):
    return next(index for index, obj in enumerate(document) if obj.get("__type__") == "cc.Node" and obj.get("_name") == name)


def nested(document, panel, owner, prefab_uuid, original_file_id):
    node = add(document, "cc.Node", _name="NestedBadge", _parent=ref(panel), _children=[], _components=[])
    target = add(document, "cc.TargetInfo", localID=[original_file_id])
    value = {"__type__": "cc.Vec3", "x": 145, "y": 30, "z": 0}
    override = add(document, "CCPropertyOverrideInfo", targetInfo=target, propertyPath=["_lpos"], value=value)
    instance = add(document, "cc.PrefabInstance", fileId="m36BadgeInstance", prefabRootNode=None,
                   mountedChildren=[], mountedComponents=[], removedComponents=[], propertyOverrides=[override])
    info = add(document, "cc.PrefabInfo", root=node, asset={"__uuid__": prefab_uuid, "__expectedType__": "cc.Prefab"},
               fileId=original_file_id, instance=instance, targetOverrides=None, nestedPrefabInstanceRoots=None)
    document[node["__id__"]]["_prefab"] = info
    document[panel]["_children"].append(node)
    owner_prefab = document[owner].get("_prefab")
    if owner_prefab:
        document[owner_prefab["__id__"]]["nestedPrefabInstanceRoots"] = [node]
    return node


def start(source, baseline):
    project = baseline.parent.parent
    source.mkdir(parents=True, exist_ok=True)
    assets = source / "assets"
    resources = assets / "resources"
    resources.mkdir(parents=True, exist_ok=True)
    package = read(project / "package.json")
    package.update({"name": "Creator385PixelLab", "uuid": identifier("source/project"), "creator": {"version": "3.8.5"}})
    write(source / "package.json", package)
    copy2(project / "tsconfig.json", source)
    settings = source / "settings/v2/packages"
    settings.mkdir(parents=True, exist_ok=True)
    for item in (project / "settings/v2/packages").glob("*.json"):
        copy2(item, settings / item.name)
    for pattern in ("Geometry.png*", "RecoveryProbe.ts*"):
        for item in baseline.glob(pattern):
            copy2(item, assets / item.name)
    font(resources, "source")

    badge = read(baseline / "GeometryIcon.prefab")
    badge[0]["_name"] = "NestedBadge"
    root = badge[0]["data"]["__id__"]
    badge[root]["_name"] = "NestedBadge"
    badge_id = badge[badge[root]["_prefab"]["__id__"]]["fileId"]
    badge_uuid = identifier("source/badge")
    write(resources / "NestedBadge.prefab", badge)
    badge_meta = read(baseline / "GeometryIcon.prefab.meta")
    badge_meta.update(uuid=badge_uuid, imported=False)
    write(resources / "NestedBadge.prefab.meta", badge_meta)

    for filename, folder, role in (("Reference.scene", assets, "scene"), ("ReferencePanel.prefab", resources, "panel")):
        doc = read(baseline / filename)
        owner = doc[0]["scene" if role == "scene" else "data"]["__id__"]
        panel = find_node(doc, "ReferencePanel")
        icon = find_node(doc, "GeometryIcon")
        title = find_node(doc, "ReferenceTitle")
        action = find_node(doc, "Action")
        for item in doc:
            if item.get("node") == ref(title):
                if item["__type__"] == "cc.Label":
                    item.update(_string="LAB", _isSystemFontUsed=False,
                                _font={"__uuid__": identifier("source/font"), "__expectedType__": "cc.BitmapFont"})
                elif item["__type__"] == "cc.UIOpacity":
                    item["_enabled"] = False
            if item["__type__"] == "cc.Button" and item.get("node") == ref(action):
                item["_target"] = ref(icon)
        nested(doc, panel, owner, badge_uuid, badge_id)
        meta = read(baseline / (filename + ".meta"))
        meta.update(uuid=identifier("source/" + role), imported=False)
        if role == "scene":
            doc[owner]["_id"] = meta["uuid"]
        write(folder / filename, doc)
        write(folder / (filename + ".meta"), meta)


def target_media(target, baseline):
    folder = target / "assets/M36Imported"
    font(folder, "target")
    copy2(baseline / "Geometry.png", folder)
    meta = read(baseline / "Geometry.png.meta")
    original = meta["uuid"]
    replacement = identifier("target/image")
    meta = json.loads(json.dumps(meta).replace(original, replacement))
    meta["imported"] = False
    write(folder / "Geometry.png.meta", meta)


def maps(recovery, target, output, generated_badge, baseline):
    manifest = read(recovery / "asset-manifest.json")
    folder = target / "assets/M36Imported"
    selection = {"cc.BitmapFont": "PixelLab.fnt", "cc.SpriteFrame": "Geometry.png",
                 "cc.Prefab": generated_badge}
    geometry = read(baseline / "Geometry.png.meta")["subMetas"]["f9941"]["uuid"]
    rows = {}
    for asset in manifest["assets"]:
        file = selection.get(asset["type"])
        original = asset["uuid"]
        if not file or (asset["type"] == "cc.BitmapFont" and original != identifier("source/font")):
            continue
        if asset["type"] == "cc.Prefab" and original != identifier("source/badge"):
            continue
        if asset["type"] == "cc.SpriteFrame" and original != geometry:
            continue
        full = (target / "assets" / file) if asset["type"] == "cc.Prefab" else folder / file
        meta = read(full.with_name(full.name + ".meta"))
        uuid = meta["uuid"]
        if not meta.get("imported"):
            raise ValueError(f"asset has not been imported by Creator: {full}")
        subassets = {key: value["uuid"] for key, value in meta.get("subMetas", {}).items()}
        path = full.relative_to(target / "assets").as_posix()
        rows[asset["id"]] = {"original_uuid": original, "path": path, "uuid": uuid, "subassets": subassets,
                             "reference_uuid": subassets["f9941"] if asset["type"] == "cc.SpriteFrame" else uuid}
    write(output / "assets-map.json", {"assets": rows})
    write(output / "files-map.json", {"files": [{"asset": key, "path": row["path"], "editor_uuid": row["uuid"],
                                                "subassets": row["subassets"]} for key, row in rows.items()]})


def stage(project, output, namespace):
    output.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "tsconfig.json"):
        copy2(project / name, output / name)
    copytree(project / "settings/v2", output / "settings/v2", dirs_exist_ok=True)
    copytree(project / "assets/M36Imported", output / "assets/M36Imported", dirs_exist_ok=True)
    generated = project / "assets" / namespace
    for asset in generated.rglob("*"):
        if not asset.is_file() or asset.name.endswith(".meta") and asset.with_suffix("").is_dir():
            continue
        group = "resources" if ".prefab" in asset.suffixes else namespace
        destination = output / "assets" / group / asset.relative_to(generated)
        destination.parent.mkdir(parents=True, exist_ok=True)
        copy2(asset, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("source", "target-media", "maps", "stage"))
    parser.add_argument("project", type=Path)
    parser.add_argument("--baseline", type=Path, default=Path("projects/RecoveryTest/assets/M3Baseline"))
    parser.add_argument("--recovery", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--badge")
    parser.add_argument("--namespace", default="M36NodeTree")
    args = parser.parse_args()
    if args.action == "maps" and not args.recovery:
        parser.error("maps requires --recovery")
    if args.action in {"maps", "stage"} and not args.output:
        parser.error(f"{args.action} requires --output")
    if args.action == "source":
        start(args.project, args.baseline)
    elif args.action == "target-media":
        target_media(args.project, args.baseline)
    elif args.action == "maps":
        maps(args.recovery, args.project, args.output, args.badge, args.baseline)
    else:
        stage(args.project, args.output, args.namespace)


if __name__ == "__main__":
    main()
