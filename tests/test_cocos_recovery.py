import base64
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
from types import SimpleNamespace
import zipfile

from PIL import Image
import pytest

from cocos_asset_recovery.__main__ import main
from cocos_asset_recovery.recovery import Recovery, frame_images
from cocos_asset_recovery.serialization import ccon


BUILD_FIXTURE = Path(__file__).parent / "fixtures" / "cocos-web"


def test_render_texture_is_reported_without_searching_for_native_image(tmp_path):
    frame = SimpleNamespace(id="frame", document_file=None)
    texture = SimpleNamespace(id="texture", kind="cc.RenderTexture", document_file=None)
    catalog = SimpleNamespace(assets={"frame": frame, "texture": texture}, sources=None)
    engine = Recovery(catalog, [{"from": "frame", "to": "texture", "property": "_textureSource"}], tmp_path)
    engine.sprite(frame, {"rect": {}})
    assert engine.failures == []
    assert engine.runtime_textures == [{
        "asset": "frame", "texture": "texture", "type": "cc.RenderTexture",
        "frame_source": None, "texture_source": None,
    }]


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_creator_web_build(tmp_path):
    assert main(["--raw", f"fixture={BUILD_FIXTURE}", "--out", str(tmp_path)]) == 0
    manifest = read(tmp_path / "asset-manifest.json")
    assert manifest["engine_settings"][0]["engine_version"] == "3.8.8"
    assert manifest["recovered_counts"] == {"scene": 1, "image": 1}
    scene = next(item for item in manifest["recovered"] if item["kind"] == "scene")
    tree = read(tmp_path / scene["files"][0]["path"])["tree"]
    assert tree["name"] == "Recovery"
    node, = tree["children"]
    assert node["name"] == "ProbeNode"
    assert (node["position"]["x"], node["position"]["y"], node["scale"]["y"]) == (12, -4, 3)
    assert node["components"][0]["properties"]["_contentSize"]["width"] == 32
    image = next(item for item in manifest["recovered"] if item["kind"] == "image")
    assert image["source"]["sha256"] == image["files"][0]["sha256"]
    with Image.open(tmp_path / image["files"][0]["path"]) as pixels:
        assert pixels.size == (3, 2)
        assert pixels.getpixel((2, 0)) == (0, 0, 255, 100)


def test_rotated_sprite_keeps_alpha_and_restores_offset():
    original = Image.new("RGBA", (3, 2))
    original.putdata([(255, 0, 0, 80), (0, 255, 0, 255), (0, 0, 255, 180),
                      (10, 20, 30, 1), (255, 255, 255, 100), (0, 0, 0, 0)])
    atlas = Image.new("RGBA", (7, 7))
    atlas.paste(original.transpose(Image.Transpose.ROTATE_270), (2, 3))
    cropped, canvas, placement = frame_images(atlas, {
        "rect": {"x": 2, "y": 3, "width": 3, "height": 2}, "rotated": True,
        "originalSize": {"width": 7, "height": 6}, "offset": {"x": 1, "y": -1},
    })
    assert cropped.tobytes() == original.tobytes()
    assert placement["placement"] == [3, 3]
    assert canvas.crop((3, 3, 6, 5)).tobytes() == original.tobytes()
    assert canvas.getpixel((2, 3))[3] == 0


def test_ccon_checks_chunk_framing_and_retains_animation_objects():
    payload = json.dumps([{"__type__": "cc.AnimationClip", "_name": "Test", "_duration": 1.25}]).encode()
    end = 16 + len(payload)
    padding = bytes(-end % 8)
    data = struct.pack("<4sIII", b"CCON", 1, end + len(padding) + 7, len(payload)) + payload + padding
    data += struct.pack("<I", 3) + b"abc"
    document = ccon(data)
    assert document.root_object()["_duration"] == 1.25
    assert document.chunks[0][1] == b"abc"
    with pytest.raises(ValueError, match="framing"):
        ccon(data[:-1])


def test_second_batch_resolves_scene_native_and_preserves_zip_metadata(tmp_path):
    root = tmp_path / "raw"
    bundle = root / "example.test/app/assets/main"
    ids = ["scene-uuid", "image-uuid"]
    config = {"name": "main", "importBase": "import", "nativeBase": "native", "uuids": ids,
              "paths": {"0": ["scene", 0], "1": ["sprite", 1]}, "scenes": {"db://assets/Probe.scene": 0},
              "types": ["cc.SceneAsset", "cc.ImageAsset"], "packs": {},
              "versions": {"import": [0, "a", 1, "b"], "native": [1, "c"]}}
    save(bundle / "config.abc.json", config)
    save(bundle / "import/sc/scene-uuid.a.json", [
        {"__type__": "cc.SceneAsset", "scene": {"__id__": 1}},
        {"__type__": "cc.Scene", "_name": "Probe", "_children": [], "_components": [{"__id__": 2}]},
        {"__type__": "ProbeComponent", "asset": {"__uuid__": "image-uuid"}},
    ])
    save(bundle / "import/im/image-uuid.b.json", {"__type__": "cc.ImageAsset"})
    image_bytes = BytesIO()
    Image.new("RGBA", (2, 2), (10, 20, 30, 70)).save(image_bytes, format="PNG")
    contents = image_bytes.getvalue()
    archive_bytes = BytesIO()
    with zipfile.ZipFile(archive_bytes, "w") as archive:
        archive.writestr("native/im/image-uuid.c.png", contents)
        archive.writestr("../escape.bin", b"escape")
    body = archive_bytes.getvalue()
    capture = tmp_path / "second.har"
    save(capture, {"log": {"entries": [{
        "request": {"method": "GET", "url": "https://example.test/app/assets/main/main.zip"},
        "response": {"status": 200, "content": {"size": len(body), "encoding": "base64",
                                                "text": base64.b64encode(body).decode("ascii")}},
    }]}})
    out = tmp_path / "out"
    assert main(["--raw", f"raw={root}", "--har", f"followup={capture}", "--har", f"repeat={capture}",
                 "--out", str(out)]) == 0
    rows = read(out / "batch-delta.json")["batches"]
    assert rows[0]["coverage"]["scenes"][0]["native"] == {"required": 1, "located": 0}
    assert rows[1]["coverage"]["scenes"][0]["native"] == {"required": 1, "located": 1}
    assert rows[2]["new_sha256"] == []
    manifest = read(out / "asset-manifest.json")
    media_sha = sha256(contents).hexdigest()
    assert {origin["batch"] for origin in manifest["content"][media_sha]["origins"]} == {"followup", "repeat"}
    assert read(out / "missing-assets.json")["input_issues"][0]["member"] == "../escape.bin"
    graph = read(out / "dependency-graph.json")
    assert graph["edges"][0]["property"] == [2, "asset"]


def test_cli_rejects_output_inside_evidence(tmp_path):
    root = tmp_path / "input"
    root.mkdir()
    target = root / "output"
    assert main(["--raw", f"scope={root}", "--out", str(target)]) == 2
    assert not target.exists()
