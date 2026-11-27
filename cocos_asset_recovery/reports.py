from collections import Counter, defaultdict

from .recovery import row_file, section_source


def requires_native(asset):
    if asset.native_version or asset.native:
        return True
    if asset.document:
        root = asset.document.root_object()
        return asset.document.has_native or (isinstance(root, dict) and bool(root.get("_native")))
    return False


def unique_body(files):
    return len({file.sha256 for file in files}) == 1


def bundle_coverage(catalog):
    rows = []
    for bundle in catalog.bundles.values():
        values = list(bundle.assets.values())
        roles = {}
        for role, property_name in (("import", "imports"), ("native", "native")):
            indexed = [asset for asset in values if getattr(asset, role + "_version")]
            roles[role] = {"indexed": len(indexed), "located": sum(
                unique_body(getattr(asset, property_name)) for asset in indexed)}
        rows.append({"id": bundle.id, "name": bundle.name, "role": bundle.role,
                     "assets": len(values), "decoded_assets": sum(asset.document is not None for asset in values),
                     "versions": roles})
    return rows


def scene_coverage(catalog, edges):
    adjacency = defaultdict(list)
    for edge in edges:
        adjacency[edge["from"]].append(edge)
    result = []
    for scene in catalog.assets.values():
        if not scene.scene:
            continue
        stack = [scene.id]
        visited = set()
        unresolved = set()
        redirected = set()
        unavailable = []
        parse_frontier = []
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            asset = catalog.assets[current]
            for edge in adjacency[current]:
                if edge["to"]:
                    stack.append(edge["to"])
                else:
                    unresolved.add((current, edge["uuid"], edge["type"]))
            if asset.redirect_bundle:
                redirected.add(current)
                continue
            if asset.document is None and not asset.container:
                unavailable.append({"asset": current, "role": "serialized_import"})
                parse_frontier.append(current)
            if requires_native(asset) and not unique_body(asset.native):
                unavailable.append({"asset": current, "role": "native"})
        concrete = visited - redirected
        counted = {"serialized_import": 0, "native": 0}
        for row in unavailable:
            counted[row["role"]] += 1
        imports = sum(not catalog.assets[asset_id].container for asset_id in concrete)
        native = sum(bool(requires_native(catalog.assets[asset_id])) for asset_id in concrete)
        result.append({
            "scene": scene.scene, "root": scene.id, "reachable_asset_ids": sorted(visited),
            "assets_by_bundle": dict(Counter(catalog.bundles[catalog.assets[item].bundle].name for item in visited)),
            "serialized_import": {"required": imports, "decoded": imports - counted["serialized_import"]},
            "native": {"required": native, "located": native - counted["native"]},
            "unavailable": unavailable, "unresolved_references": [
                {"from": owner, "uuid": uid, "type": kind} for owner, uid, kind in sorted(unresolved)],
            "unparsed_frontier": sorted(parse_frontier), "scope": "static serialization and Bundle redirects",
        })
    return result


def coverage(catalog, edges):
    bundles = bundle_coverage(catalog)
    total = {role: {key: sum(item["versions"][role][key] for item in bundles)
                    for key in ("indexed", "located")} for role in ("import", "native")}
    return {"bundle_versions": total, "bundles": bundles, "scenes": scene_coverage(catalog, edges)}


def asset_record(asset):
    return {
        "id": asset.id, "uuid": asset.uuid, "bundle": asset.bundle, "type": asset.kind,
        "logical_path": asset.logical_path, "scene": asset.scene, "redirect_bundle": asset.redirect_bundle,
        "pack_container": asset.container, "import_version": asset.import_version,
        "native_version": asset.native_version, "import_extension": asset.import_extension,
        "import_files": [row_file(file) for file in asset.imports],
        "native_files": [row_file(file) for file in asset.native],
        "packed_sections": [{**row, "file": row_file(row["file"])} for row in asset.packed],
        "decoded_source": section_source(asset), "requires_native": bool(requires_native(asset)),
        "issues": asset.issues,
    }


def missing_report(catalog, edges, recovery):
    versions = []
    claimed = set()
    for bundle in catalog.bundles.values():
        claimed.update(bundle.configs)
    claimed.update(file for _, file, _ in catalog.settings)
    for asset in catalog.assets.values():
        claimed.update(asset.imports + asset.native)
        for role, files in (("import", asset.imports), ("native", asset.native)):
            version = getattr(asset, role + "_version")
            if version and not unique_body(files):
                versions.append({"asset": asset.id, "role": role, "uuid": asset.uuid, "version": version,
                                 "reason": "conflicting bodies" if files else "indexed file was not collected"})
    return {
        "missing_versions": versions,
        "missing_references": [edge for edge in edges if edge["to"] is None],
        "har_without_body": [
            {**row, "alternate_sha256": sorted(catalog.sources.files.get(row["virtual_path"], {}))}
            for row in catalog.sources.observations if row["status"] in {"body_absent", "body_invalid"}
        ],
        "unmatched_files": [row_file(file) for file in catalog.sources.inventory() if file not in claimed],
        "recovery_failures": recovery.failures,
        "runtime_textures": recovery.runtime_textures,
        "parse_issues": [{"asset": asset.id, "issues": asset.issues}
                         for asset in catalog.assets.values() if asset.issues],
        "input_issues": catalog.sources.issues + catalog.issues,
    }
