from hashlib import sha256
from pathlib import Path
from uuid import UUID

from PIL import Image
import pytest

from cocos_project_generator.analysis import read, write
from cocos_project_generator.project import Project, expanded


def ref(i):
    return {"__id__": i}


def test_editor_format_uuid_redirect_component_report_and_regeneration(tmp_path):
    source, project = tmp_path / "source", tmp_path / "project"
    (project / "assets").mkdir(parents=True)
    write(project / "package.json", {"uuid": "5e40679c-32d4-4c18-9343-b032b7403f89", "creator": {"version": "3.8.8"}})
    source.mkdir()
    pix = source / "actual.png"
    Image.new("RGBA", (4, 6), (50, 70, 80, 120)).save(pix)

    def evidence(path):
        return {"path": path.name, "sha256": sha256(path.read_bytes()).hexdigest()}

    original_frame = "44adad49-5e3c-448f-9f61-edb3898c39a8@f9941"
    original_prefab = "b6e12015-4d67-43fd-9c3c-44bc4e463200"
    scene = source / "scene.json"
    write(scene, {"tree": {"name": "Probe"}, "objects": [
        {"__type__": "cc.SceneAsset", "scene": ref(1)},
        {"__type__": "cc.Scene", "_name": "Probe", "_children": [ref(2), ref(3)]},
        {"__type__": "cc.Node", "_name": "Group", "_parent": ref(1), "_components": [ref(4), ref(5)],
         "_trs": [1, 2, 3, 0, 0, 0, 1, 2, 3, 4], "_active": False},
        {"__type__": "cc.Node", "_parent": ref(1), "_prefab": ref(6)},
        {"__type__": "cc.Sprite", "node": ref(2), "_spriteFrame": {"__uuid__": original_frame}},
        {"__type__": "OriginalComponent", "node": ref(2), "message": "preserve me"},
        {"__type__": "cc.PrefabInfo", "root": ref(3),
         "asset": {"__uuid__": original_prefab, "__expectedType__": "cc.Prefab"}, "fileId": "nested", "instance": ref(7)},
        {"__type__": "cc.PrefabInstance", "fileId": "instance"},
    ]})
    prefab = source / "prefab.json"
    write(prefab, {"tree": {"name": "Nested"}, "objects": [
        {"__type__": "cc.Prefab", "data": ref(1)}, {"__type__": "cc.Node", "_name": "Nested"}]})
    metadata = source / "properties.json"
    write(metadata, {"serialized": {"capInsets": [1, 2, 3, 4]}, "placement": [0, 0]})
    write(source / "asset-manifest.json", {
        "assets": [{"id": key, "uuid": uid, "bundle": bundle, "type": kind, "logical_path": key}
                   for key, uid, bundle, kind in (
            ("scene", "original-scene", "main", "cc.SceneAsset"),
            ("alias", original_frame, "main", None),
            ("frame", original_frame, "resources", "cc.SpriteFrame"),
            ("prefab", original_prefab, "resources", "cc.Prefab"))],
        "recovered": [{"asset": "scene", "kind": "scene", "files": [evidence(scene)]},
                      {"asset": "prefab", "kind": "prefab", "files": [evidence(prefab)]},
                      {"asset": "frame", "kind": "sprite_frame", "files": [evidence(pix), evidence(pix), evidence(metadata)]}],
    })
    write(source / "dependency-graph.json", {"edges": [
        {"from": "scene", "to": "alias", "type": "serialized_reference", "uuid": original_frame},
        {"from": "alias", "to": "frame", "type": "redirect", "uuid": original_frame},
        {"from": "scene", "to": "prefab", "type": "serialized_reference", "uuid": original_prefab},
    ]})
    generator = Project(source, project, "Generated")
    mapping, components, unresolved = generator.generate(["scene"])
    assets = mapping["assets"]
    assert unresolved["references"] == []
    assert assets["alias"]["reference_uuid"] == assets["frame"]["subassets"]["sprite_frame"]
    assert assets["alias"]["reference_uuid"] != original_frame and assets["alias"]["redirect_target"] == "frame"
    assert Path(assets["frame"]["path"]).suffix == ".png"
    meta = read(generator.root / (assets["frame"]["path"] + ".meta"))
    assert meta["subMetas"]["f9941"]["userData"]["borderTop"] == 2
    out = read(generator.root / assets["scene"]["path"])
    assert next(item for item in out if item["__type__"] == "cc.Sprite")["_spriteFrame"]["__uuid__"] == assets["alias"]["reference_uuid"]
    group = next(item for item in out if item.get("_name") == "Group")
    assert group["_lpos"]["x"] == 1 and group["_lscale"]["z"] == 4 and group["_active"] is False
    nested = next(item for item in out if item["__type__"] == "cc.PrefabInfo")
    assert nested["asset"]["__uuid__"] == assets["prefab"]["uuid"]
    assert components["structures"][1]["unsupported"][0]["original"]["message"] == "preserve me"
    assert Project(source, project, "Generated").generate(["scene"])[0] == mapping
    scene_output = generator.root / assets["scene"]["path"]
    scene_output.write_text("user edit", encoding="utf-8")
    with pytest.raises(ValueError, match="contains edits"):
        Project(source, project, "Generated").generate(["scene"])
    assert Project(source, project, "Generated", True).generate(["scene"])[0] == mapping
    assert any(path.read_text(encoding="utf-8") == "user edit"
               for path in (project / ".cocos-project-generator/backups").rglob("*.scene"))


def test_decode_compact_uuid():
    assert UUID(expanded("fcmR3XADNLgJ1ByKhqcC5Z")) == UUID("fc991dd7-0033-4b80-9d41-c8a86a702e59")
