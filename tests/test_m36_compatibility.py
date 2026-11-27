from uuid import uuid4

import pytest

from cocos_project_generator.analysis import write
from cocos_project_generator.compatibility import VersionCompatibility, main as compatibility_cli
from cocos_project_generator.resource_mapping import ResourceBindings, ResourceMappingAdapter, main as mapping_cli
from cocos_project_generator.analysis import read
from cocos_project_generator.serialization import Serializer


def test_version_pair_reports_unverified_fields():
    compat = VersionCompatibility("3.8.5", "3.8.8")
    compat.check("cc.Label", {"_string": "LAB", "_experimental": 47}, ("root",))
    report = compat.report()
    assert (report["source_engine"], report["target_editor"]) == ("3.8.5", "3.8.8")
    assert [row["property"] for row in report["unverified_properties"]] == ["_experimental"]
    with pytest.raises(ValueError, match="unsupported Creator version pair"):
        VersionCompatibility("3.7.4", "3.8.8")


def test_standalone_version_cli_inspects_m2_and_rejects_unknown_pair(tmp_path):
    model = tmp_path / "structure.json"
    out = tmp_path / "compatibility.json"
    write(model, {"objects": [{"__type__": "cc.Label", "_experimental": 47}]})
    args = ["--input", str(model), "--source-engine", "3.8.5", "--out", str(out)]
    assert compatibility_cli([*args, "--target-editor", "3.8.8"]) == 0
    assert read(out)["unverified_properties"][0]["property"] == "_experimental"
    with pytest.raises(SystemExit, match="2"):
        compatibility_cli([*args, "--target-editor", "3.7.4"])


def test_standalone_mapping_cli_reports_missing_reference_and_keeps_valid_mapping(tmp_path):
    source_uuid, target_uuid, missing_uuid = (str(uuid4()) for _ in range(3))
    project = tmp_path / "project"
    assets = project / "assets"
    assets.mkdir(parents=True)
    (assets / "Icon.png").touch()
    write(assets / "Icon.png.meta", {"uuid": target_uuid, "imported": True, "importer": "image"})
    files, structure, out, report = (tmp_path / name for name in ("files.json", "structure.json", "out.json", "audit.json"))
    key = "test:bundle:" + source_uuid
    write(files, {"files": [{"asset": key, "path": "Icon.png", "editor_uuid": target_uuid}]})
    write(structure, {"references": [{"property": "_spriteFrame", "uuid": missing_uuid}]})
    args = ["normalize", "--mapping", str(files), "--project", str(project), "--input", str(structure),
            "--out", str(out), "--report", str(report)]
    assert mapping_cli(args) == 1
    assert read(out)["assets"][key]["reference_uuid"] == target_uuid
    assert read(report)["unresolved_references"][0]["reason"] == "no mapping for source UUID"


def test_mapping_formats_deduplicate_and_report_conflicts(tmp_path):
    original = f"{uuid4()}@f9941"
    asset_key = f"bundle:test:{original}"

    def image(name):
        uid = str(uuid4())
        frame = uid + "@f9941"
        (tmp_path / name).touch()
        write(tmp_path / (name + ".meta"), {"imported": True, "uuid": uid, "importer": "image",
              "subMetas": {"f9941": {"uuid": frame, "importer": "sprite-frame"}}})
        return {"asset": asset_key, "path": name, "editor_uuid": uid, "subassets": {"f9941": frame}}

    first, second = image("a.png"), image("b.png")
    frame = first["subassets"]["f9941"]
    assets = {"assets": {asset_key: {**first, "original_uuid": original, "reference_uuid": frame}}}
    for mapping in (assets, {"files": [first, first]}):
        bindings = ResourceBindings([], ResourceMappingAdapter(mapping, tmp_path))
        assert bindings.resolve(None, original, ("_spriteFrame",), "cc.SpriteFrame") == frame
    conflict = ResourceBindings([], ResourceMappingAdapter({"files": [first, second]}, tmp_path))
    assert conflict.resolve(None, original, ("_spriteFrame",), "cc.SpriteFrame") is None
    assert conflict.rejected[0]["reason"] == "ambiguous imported resources"
    assert conflict.resolve(None, str(uuid4()), ("_spriteFrame",), "cc.SpriteFrame") is None
    assert conflict.rejected[1]["reason"] == "no mapping for source UUID"
    incompatible = ResourceBindings([], ResourceMappingAdapter(assets, tmp_path))
    assert incompatible.resolve(None, original, ("_font",), "cc.Font") is None
    assert "imported as sprite-frame" in incompatible.rejected[0]["errors"][0]["reason"]


def test_bitmap_atlas_validation_and_system_font_fallback(tmp_path):
    source, font, image = (str(uuid4()) for _ in range(3))
    for name, data in (("Glyph.png", {"uuid": image, "importer": "image"}),
                       ("Glyph.fnt", {"uuid": font, "importer": "bitmap-font", "userData": {
                           "textureUuid": image, "_fntConfig": {"atlasName": "Glyph.png", "fontDefDictionary": {"65": {}}},
                       }})):
        (tmp_path / name).touch()
        write(tmp_path / (name + ".meta"), {**data, "imported": True})
    mapping = {"files": [{"asset": f"x:y:{source}", "path": "Glyph.fnt", "editor_uuid": font}]}
    bindings = ResourceBindings([], ResourceMappingAdapter(mapping, tmp_path))
    warnings = []
    serializer = Serializer({"objects": []}, "label", bindings.mapping, bindings.resolve, warnings, None)
    label = {"__type__": "cc.Label", "_font": {"__uuid__": source}, "_isSystemFontUsed": False, "_string": "LAB"}
    assert serializer.convert_object(label, ())["_font"]["__uuid__"] == font
    write(tmp_path / "Glyph.png.meta", {"uuid": str(uuid4()), "importer": "image", "imported": True})
    output = serializer.convert_object(label, ())
    assert output["_font"] is None and output["_isSystemFontUsed"]
    assert output["_fontFamily"] == "Arial" and output["_string"] == "LAB"
    assert warnings[-1]["reason"] == "system font fallback"
    assert "atlas metadata" in bindings.rejected[-1]["errors"][0]["reason"]
