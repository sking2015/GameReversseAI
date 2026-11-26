"""Write an original, disposable Creator project for a local Web build test."""

import argparse
import json
from pathlib import Path

from PIL import Image


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2), encoding="utf-8")


def main(root):
    if root.exists():
        raise ValueError(f"fixture destination already exists: {root}")
    save(root / "package.json", {
        "name": "recovery-geometry-fixture", "uuid": "ed827ed1-8224-4e46-a301-994f18b39eee",
        "version": "1.0.0", "creator": {"version": "3.8.8"},
    })
    scene = root / "assets" / "Recovery.scene"
    save(scene, [
        {"__type__": "cc.SceneAsset", "_name": "Recovery", "scene": {"__id__": 1}},
        {"__type__": "cc.Scene", "_name": "Recovery", "_children": [{"__id__": 2}], "_active": True,
         "_components": [], "_prefab": None, "_globals": {"__id__": 4},
         "_id": "c7d01e1b-0fed-415e-b185-94c356b54403"},
        {"__type__": "cc.Node", "_name": "ProbeNode", "_parent": {"__id__": 1}, "_children": [],
         "_components": [{"__id__": 3}], "_active": True, "_prefab": None,
         "_lpos": {"__type__": "cc.Vec3", "x": 12, "y": -4, "z": 2},
         "_lrot": {"__type__": "cc.Quat", "x": 0, "y": 0, "z": 0, "w": 1},
         "_lscale": {"__type__": "cc.Vec3", "x": 2, "y": 3, "z": 1},
         "_id": "26d68b46-7ee8-42b7-b5e0-3d927dea3251"},
        {"__type__": "cc.UITransform", "node": {"__id__": 2}, "_enabled": True,
         "_contentSize": {"__type__": "cc.Size", "width": 32, "height": 16}},
        {"__type__": "cc.SceneGlobals"},
    ])
    save(scene.with_suffix(".scene.meta"), {
        "ver": "1.1.27", "importer": "scene", "imported": True,
        "uuid": "c7d01e1b-0fed-415e-b185-94c356b54403", "files": [".json"],
        "subMetas": {}, "userData": {},
    })
    media = root / "assets" / "resources"
    media.mkdir()
    image = Image.new("RGBA", (3, 2))
    image.putdata([(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 100),
                   (255, 255, 0, 255), (0, 0, 0, 0), (255, 128, 0, 255)])
    image.save(media / "Pixels.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    main(parser.parse_args().project)
