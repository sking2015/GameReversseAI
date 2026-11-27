import json
from pathlib import Path
from shutil import copy2

import pytest

from cocos_project_generator.node_tree_builder import build, read, snapshot_file, write_json


def test_regenerate_both_assets_and_keep_manual_edits(tmp_path):
    project = tmp_path / "project"
    image = project / "assets" / "local.png"
    image.parent.mkdir(parents=True)
    image.touch()
    uid = "44adad49-5e3c-448f-9f61-edb3898c39a8@f9941"
    write_json(project / "package.json", {"creator": {"version": "3.8.8"}, "uuid": uid.split("@")[0]})
    write_json(image.with_suffix(".png.meta"), {
        "imported": True, "subMetas": {"f9941": {"importer": "sprite-frame", "uuid": uid}},
    })
    source, mapping, report = (tmp_path / name for name in ("input.json", "resources.json", "report.json"))
    write_json(mapping, {"local": {"path": "local.png", "uuid": uid}})
    leaf = {"name": "Leaf", "position": [1, 2, 0], "components": {
        "FixtureUnsupported": {"ignored": True}, "Sprite": {"frame": "local"},
    }}
    spec = {"name": "Fixture", "root": {"name": "Original name", "children": [
        {"name": "Group", "children": [leaf, {"name": "MissingFrame", "components": {
            "Sprite": {"frame": "missing"},
        }}]},
    ]}}
    write_json(source, spec)
    first = build(project, source, mapping, "Generated", report)
    assert len(first["warnings"]) == 2

    prefab = Path(first["outputs"]["prefab"]["path"])
    prefab.write_text(json.dumps(read(prefab)), encoding="utf-8")
    leaf["position"] = [18, 24, 0]
    write_json(source, spec)
    second = build(project, source, mapping, "Generated/", report)
    assert second["outputs"]["prefab"]["uuid"] == first["outputs"]["prefab"]["uuid"]
    assert second["outputs"]["prefab"]["wrapped"]
    for mode, asset in second["outputs"].items():
        assert not asset["differences"]
        tree = snapshot_file(read(Path(asset["path"])), mode, asset["wrapped"])
        updated, unresolved = tree["children"][0]["children"]
        assert updated["position"] == [18, 24, 0]
        assert updated["components"]["Sprite"]["uuid"] == uid
        assert unresolved["components"]["Sprite"]["uuid"] is None

    edited = read(prefab)
    edited[0]["_name"] = "Manually changed"
    write_json(prefab, edited)
    one = build(project, source, mapping, "Generated", report, output_format="scene")
    assert list(one["outputs"]) == ["scene"]
    with pytest.raises(ValueError, match="generated asset has edits"):
        build(project, source, mapping, "Generated", report)
    assert read(prefab) == edited


RECOVERY = Path(__file__).resolve().parents[1] / "inspector-output"
REFERENCE = RECOVERY / "m3-reference-recovery"
M3_MAPPING = RECOVERY / "m3-generated" / "uuid-mapping.json"


@pytest.mark.skipif(not (REFERENCE / "asset-manifest.json").is_file() or not M3_MAPPING.is_file(),
                    reason="requires the local RecoveryTest Web Mobile round-trip artifacts")
def test_m2_recoverytest_keeps_structure_defaults_and_imported_frames(tmp_path):
    project = tmp_path / "RecoveryTest"
    sample = next((REFERENCE / "structures").rglob("ReferencePanel--*.json"))
    scene = next((REFERENCE / "structures").rglob("Reference--*.json"))
    native = RECOVERY.parent / "projects" / "RecoveryTest"
    write_json(project / "package.json", read(native / "package.json"))
    original_frame = read(sample)["references"][0]["uuid"]
    assets = read(M3_MAPPING)["assets"]
    mapping = next(entry for entry in assets.values() if entry["original_uuid"] == original_frame)
    imported = Path("assets/M3Generated") / mapping["path"]
    (project / imported).parent.mkdir(parents=True)
    for path in (imported, imported.with_name(imported.name + ".meta")):
        copy2(native / path, project / path)

    for source, mode, supported in ((sample, "prefab", 15), (scene, "scene", 19)):
        report = tmp_path / f"{mode}.json"
        result = build(project, source, M3_MAPPING, "Converted", report, resource_root="M3Generated")
        asset = result["outputs"][mode]
        assert not asset["differences"]
        assert result["creator_version"] == "3.8.8"
        assert sum(result["component_counts"].values()) == supported
        assert len(result["missing_components"]) == 1
        assert result["bindings"][0]["uuid"] == mapping["reference_uuid"]
        assert any(item.get("property") == "_lrot" and item["value"]["w"] == 1
                   for item in result["defaulted_properties"])
        objects = read(Path(asset["path"]))
        assert next(obj for obj in objects if obj["__type__"] == "cc.Sprite")["_spriteFrame"]["__uuid__"] == mapping["reference_uuid"]
        if mode == "prefab":
            assert objects[0]["persistent"] is False
