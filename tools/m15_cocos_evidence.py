"""Targeted checks for the five Cocos bundles observed in the M1.5 capture."""

import argparse
from collections import Counter, defaultdict
from io import BytesIO
import json
import plistlib
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import uuid
import zipfile

from PIL import Image

from .m15_capture_analysis import GAME, digest, write_csv, write_json


ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def expanded_uuid(value):
    # Cocos v3.8.5 decode-uuid.ts stores the first byte as hex and ten 12-bit pairs as Base64.
    compact, separator, subasset = value.partition("@")
    if len(compact) != 22:
        return value
    bits = [ALPHABET.index(char) for char in compact[2:]]
    hex_value = compact[:2] + "".join(f"{(a << 6) | b:03x}" for a, b in zip(bits[::2], bits[1::2]))
    return str(uuid.UUID(hex_value)) + separator + subasset


def ccon_metadata(data):
    version, total, json_size = struct.unpack_from("<III", data, 4)
    if data[:4] != b"CCON" or version != 1 or total != len(data) or 16 + json_size > total:
        raise ValueError("inconsistent CCON header")
    doc = json.loads(data[16:16 + json_size])
    offset = 16 + json_size
    chunks = []
    while offset < total:
        offset = (offset + 7) & ~7
        length, = struct.unpack_from("<I", data, offset)
        offset += 4 + length
        if offset > total:
            raise ValueError("CCON chunk exceeds file")
        chunks.append(length)
    first = doc[0]
    return {"version": version, "declared_bytes": total, "json_bytes": json_size,
            "object_type": first.get("__type__"), "object_name": first.get("_name"), "chunk_lengths": chunks}


def spine_version(data):
    # Spine 3.8 stores two length-prefixed strings first: skeleton hash and export version.
    # The observed strings fit in one varint byte each.
    offset = data[0]
    if not 1 <= offset < 127 or offset >= len(data):
        return None
    length = data[offset]
    value = data[offset + 1:offset + length]
    return value.decode("ascii") if re.fullmatch(rb"3\.8\.\d+", value) else None


def relative(file, source):
    return file.relative_to(source).as_posix()


def class_name(definition):
    return definition if isinstance(definition, str) else definition[0]


def build_bundles(source):
    rows, zip_rows, details = [], [], {}
    root = source / GAME
    for config_file in sorted(root.rglob("config.*.json")):
        config = json.loads(config_file.read_bytes())
        if not {"uuids", "packs", "importBase", "nativeBase"} <= config.keys():
            continue
        name = config["name"]
        folder = config_file.parent
        pack_id, order = next(iter(config["packs"].items()))
        pack_file, = folder.glob(f"import/*/{pack_id}.*.json")
        pack = json.loads(pack_file.read_bytes())
        if len(pack[5]) != len(order):
            raise ValueError(f"section count mismatch in {pack_file}")
        assets = defaultdict(list)
        for file in sorted(folder.rglob("*")):
            if file.is_file() and file.parent.parent.name in {"import", "native"}:
                assets[relative(file, folder).rsplit(".", 1)[0]].append(relative(file, source))
        zip_paths = list(folder.glob(f"{name}.*.zip"))
        zip_entries = {}
        for zip_path in zip_paths:
            with zipfile.ZipFile(zip_path) as archive:
                if archive.testzip() is not None:
                    raise ValueError(f"CRC failed for {zip_path}")
                for item in archive.infolist():
                    if item.is_dir():
                        continue
                    data = archive.read(item)
                    member = item.filename
                    location = relative(zip_path, source) + "!" + member
                    assets[member.rsplit(".", 1)[0]].append(location)
                    zip_entries[location] = data
                    kind = PurePosixPath(member).suffix[1:]
                    extra = {}
                    if kind == "cconb":
                        extra = ccon_metadata(data)
                        kind = "ccon_animation" if extra["object_type"] == "cc.AnimationClip" else "ccon"
                    elif kind == "bin":
                        detected = spine_version(data) if data else None
                        kind = "spine_skeleton" if detected else "native_binary"
                        extra = {"spine_version": detected} if detected else {}
                    elif kind == "plist":
                        plist = plistlib.loads(data)
                        kind = "particle_plist" if {"maxParticles", "spriteFrameUuid"} <= plist.keys() else "plist"
                        extra = {"plist_keys": sorted(plist)}
                    zip_rows.append({"bundle": name, "location": location, "kind": kind,
                                     "bytes": len(data), "packed_bytes": item.compress_size,
                                     "compression": item.compress_type, "encrypted": bool(item.flag_bits & 1),
                                     "sha256": digest(data), **extra})
        versions = {}
        for role, pairs in config["versions"].items():
            versions[role] = dict(zip(pairs[::2], pairs[1::2]))
        ids = list(map(expanded_uuid, config["uuids"]))
        local_versions = []
        for role, indexed in versions.items():
            for index, version in indexed.items():
                asset_id = ids[index]
                key = f"{role}/{asset_id[:2]}/{asset_id}.{version}"
                label = config["paths"].get(str(index))
                asset_type = config["types"][label[1]] if label else None
                local_versions.append({
                    "bundle": name, "role": role, "uuid": asset_id, "version": version,
                    "logical_path": label[0] if label else None, "type": asset_type,
                    "local_matches": assets.get(key, []),
                })
        summary = {
            "bundle": name, "config": relative(config_file, source), "pack": relative(pack_file, source),
            "bundle_script": [relative(file, source) for file in folder.glob("index.*.js")],
            "archives": [relative(file, source) for file in zip_paths], "deps": config["deps"],
            "redirect_count": len(config["redirect"]) // 2, "scenes": config["scenes"],
            "uuids": len(ids), "paths": len(config["paths"]),
            "sections": len(pack[5]), "unique_section_ids": len(set(order)),
            "classes": sorted({class_name(item) for item in pack[3]}),
            "type_counts": Counter(config["types"][item[1]] for item in config["paths"].values()),
            "extension_map_counts": {key: len(value) for key, value in config["extensionMap"].items()},
            "versions": {role: {"indexed": len(indexed), "matched": sum(
                bool(row["local_matches"]) and row["role"] == role for row in local_versions)}
                         for role, indexed in versions.items()},
        }
        rows.extend(local_versions)
        details[name] = {"summary": summary, "ids": ids, "order": order, "pack": pack, "assets": assets,
                         "versions": versions, "config": config, "zip_entries": zip_entries}
    return rows, zip_rows, details


def reported_native(bundle, asset_id):
    if asset_id not in bundle["ids"]:
        return []
    index = bundle["ids"].index(asset_id)
    version = bundle["versions"]["native"].get(index)
    return bundle["assets"].get(f"native/{asset_id[:2]}/{asset_id}.{version}", [])


def texture_refs(bundle, section):
    pack = bundle["pack"]
    dependencies = []
    if not isinstance(section[5], list):
        return dependencies
    for index in section[5]:
        if not isinstance(index, int) or not 0 <= index < len(pack[1]):
            continue
        compressed = pack[1][index]
        if not isinstance(compressed, str):
            continue
        full = expanded_uuid(compressed)
        base = full.partition("@")[0]
        found = [path for path in reported_native(bundle, base) if Path(path).suffix in {".webp", ".png", ".jpg"}]
        dependencies.append({"texture_uuid": full, "image_uuid": base, "native_images": found})
    return dependencies


def inspect_sections(details, source, out, zip_rows):
    sprite_rows, spine_rows, mesh_rows = [], [], []
    samples = out / "samples"
    samples.mkdir(exist_ok=True)
    for name, bundle in details.items():
        pack = bundle["pack"]
        for index, section in enumerate(pack[5]):
            asset_num = bundle["order"][index]
            asset_id = bundle["ids"][asset_num]
            native = reported_native(bundle, asset_id)
            label = bundle["config"]["paths"].get(str(asset_num))
            logical_path = label[0] if label else None
            raw_type = bundle["config"]["types"][label[1]] if label else None
            first = section[0][0]
            base = {"bundle": name, "section": index, "asset_uuid": asset_id, "logical_path": logical_path,
                    "pack": bundle["summary"]["pack"]}
            if isinstance(first, dict) and {"rect", "rotated", "name"} <= first.keys():
                refs = texture_refs(bundle, section)
                sprite_rows.append({**base, "frame": first["name"], "rect": first["rect"],
                                    "rotated": first["rotated"], "original_size": first.get("originalSize"),
                                    "offset": first.get("offset"), "texture_refs": refs})
            if raw_type == "sp.SkeletonData" and isinstance(first, list) and len(first) >= 4:
                native_skeletons = [path for path in native if path.endswith(".bin")]
                atlas = first[3]
                if not isinstance(atlas, str) or not atlas.lstrip():
                    continue
                refs = texture_refs(bundle, section)
                page = atlas.strip().splitlines()[0]
                spine_rows.append({**base, "skeleton_name": first[1], "atlas_page": page,
                                   "atlas_regions_by_xy": atlas.count("  xy:"), "atlas_sha256": digest(atlas.encode()),
                                   "native_skeletons": native_skeletons, "texture_refs": refs})
                if name == "game" and first[1] == "FX_Win":
                    raw_image, = refs[0]["native_images"]
                    skeleton, = native_skeletons
                    body = bundle["zip_entries"][skeleton]
                    assert spine_version(body) == "3.8.99"
                    image_path = samples / page
                    with Image.open(source / raw_image) as image:
                        size_match = re.search(r"^size:\s*(\d+),(\d+)", atlas, flags=re.M)
                        if not size_match or image.size != tuple(map(int, size_match.groups())):
                            raise ValueError("Spine atlas page dimensions disagree with native image")
                        image.save(image_path)
                    (samples / "FX_Win.skel").write_bytes(body)
                    (samples / "FX_Win.atlas").write_bytes(atlas.lstrip("\n").encode("utf-8"))
            if isinstance(first, list) and raw_type == "cc.Mesh":
                struct_data = next((item for item in first if isinstance(item, dict) and "vertexBundles" in item), None)
                if struct_data:
                    views = [item["view"] for item in struct_data["vertexBundles"]]
                    views.extend(item["indexView"] for item in struct_data["primitives"] if item.get("indexView"))
                    extent = max((view["offset"] + view["length"] for view in views), default=0)
                    mesh_rows.append({**base, "encoded": struct_data.get("encoded"),
                                      "quantized": struct_data.get("quantized"),
                                      "max_buffer_endpoint": extent, "native_files": native})
                    for path in native:
                        for row in zip_rows:
                            if row["location"] == path:
                                row.update(kind="cocos_mesh_buffer", logical_path=logical_path,
                                           mesh_extent_bytes=extent, mesh_extent_fits=extent <= row["bytes"])
    for row in sprite_rows:
        if row["bundle"] != "game" or row["frame"] not in {"JPlist_bg_black", "FNT_JPlist_data_0"}:
            continue
        refs = [path for ref in row["texture_refs"] for path in ref["native_images"]]
        if len(refs) != 1 or row["rotated"]:
            continue
        with Image.open(source / refs[0]) as image:
            box = row["rect"]
            x, y, width, height = (box[key] for key in ("x", "y", "width", "height"))
            if not (0 <= x < x + width <= image.width and 0 <= y < y + height <= image.height):
                raise ValueError("SpriteFrame rect is outside referenced image")
            sample_name = row["frame"] + ".png"
            image.crop((x, y, x + width, y + height)).save(samples / sample_name)
            row["sample_crop"] = "samples/" + sample_name
    return sprite_rows, spine_rows, mesh_rows


def main(source, out):
    out.mkdir(parents=True, exist_ok=True)
    versions, zip_rows, details = build_bundles(source)
    sprites, spine, meshes = inspect_sections(details, source, out, zip_rows)
    settings_file, = (source / GAME / "197/src").glob("settings.*.json")
    settings = json.loads(settings_file.read_bytes())
    engine_file, = (source / GAME / "197/cocos-js").glob("cc.*.js")
    engine_match = re.search(r'"VERSION","([\d.]+)"\);h\.CocosEngine', engine_file.read_text(encoding="utf-8"))
    evidence = {
        "settings": relative(settings_file, source), "settings_engine_version": settings["CocosEngine"],
        "engine_script": relative(engine_file, source), "engine_script_version": engine_match[1] if engine_match else None,
        "launch_scene": settings["launch"]["launchScene"],
        "settings_assets_keys": sorted(settings["assets"]),
        "bundles": [item["summary"] for item in details.values()],
        "zip_kinds": Counter(row["kind"] for row in zip_rows),
        "zip_entries": len(zip_rows), "zip_uncompressed_bytes": sum(row["bytes"] for row in zip_rows),
        "zip_encrypted_members": sum(row["encrypted"] for row in zip_rows),
        "zip_duplicates_beyond_first": len(zip_rows) - len({row["sha256"] for row in zip_rows}),
        "sprite_sections": len(sprites), "sprite_sections_with_local_texture": sum(
            any(ref["native_images"] for ref in row["texture_refs"]) for row in sprites),
        "spine_sections": len(spine), "mesh_sections": len(meshes),
        "spine_sections_with_complete_local_components": sum(
            bool(row["native_skeletons"]) and any(ref["native_images"] for ref in row["texture_refs"]) for row in spine),
    }
    write_json(out / "cocos-evidence.json", evidence)
    write_json(out / "bundle-version-coverage.json", versions)
    write_json(out / "zip-member-inventory.json", zip_rows)
    write_json(out / "spine-and-mesh-evidence.json", {"spine": spine, "mesh": meshes})
    write_csv(out / "sprite-frame-index.csv", [{**row, "rect": json.dumps(row["rect"]),
        "texture_refs": json.dumps(row["texture_refs"])} for row in sprites])
    sample_audio = source / GAME / "197/assets/game/native/08/0897d4c8-9817-4f0d-998c-6b0fbae3028b.6df61.mp3"
    if sample_audio.is_file():
        shutil.copyfile(sample_audio, out / "samples" / "Light_Close.mp3")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.raw, args.output)
