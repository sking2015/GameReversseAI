from collections import Counter, defaultdict
import json
from pathlib import Path

from .serialization import COMPONENTS


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def walk(value):
    yield value
    if isinstance(value, dict):
        for sub in value.values():
            yield from walk(sub)
    elif isinstance(value, list):
        for sub in value:
            yield from walk(sub)


def tree_metrics(tree):
    stack = [(tree, 1)]
    count, depth = 0, 0
    builtin, custom = Counter(), Counter()
    while stack:
        node, level = stack.pop()
        if node.get("cycle"):
            continue
        count += 1
        depth = max(depth, level)
        stack.extend((child, level + 1) for child in node.get("children", []))
        for component in node.get("components", []):
            kind = component.get("properties", {}).get("__type__") or "(unknown)"
            target = builtin if kind.startswith(("cc.", "sp.", "dragonBones.")) else custom
            target[kind] += 1
    return count, depth, dict(builtin), dict(custom)


def sprite_evidence(tree, edges, exported, runtime):
    by_uuid = defaultdict(set)
    for edge in edges:
        if edge["to"]:
            by_uuid[edge["uuid"]].add(edge["to"])
    rows = []
    stack = [tree]
    while stack:
        node = stack.pop()
        stack.extend(reversed(node.get("children", [])))
        for component in node.get("components", []):
            props = component.get("properties", {})
            if props.get("__type__") != "cc.Sprite":
                continue
            frame = props.get("_spriteFrame")
            uid = frame.get("__uuid__") if isinstance(frame, dict) else None
            candidates = by_uuid[uid]
            asset = next(iter(candidates)) if len(candidates) == 1 else None
            if not uid:
                status = "no_serialized_frame"
            elif asset in exported:
                status = "exported_static_frame"
            elif asset in runtime:
                status = "runtime_render_texture"
            else:
                status = "unresolved_or_not_exported"
            rows.append({"node": node.get("name"), "node_object": node.get("object"),
                         "component_object": component.get("object"), "uuid": uid, "asset": asset,
                         "status": status})
    return {"counts": dict(Counter(row["status"] for row in rows)), "items": rows}


def analyze(source: Path, output: Path, selectors):
    manifest = read(source / "asset-manifest.json")
    graph = read(source / "dependency-graph.json")
    coverage = read(source / "resource-coverage.json")
    missing = read(source / "missing-assets.json")
    assets = {item["id"]: item for item in manifest["assets"]}
    bundles = {item["id"]: item for item in manifest["bundles"]}
    rows = {item["asset"]: item for item in manifest["recovered"] if item["kind"] == "prefab"}
    exported = {item["asset"] for item in manifest["recovered"] if item["kind"] == "sprite_frame"}
    runtime = {item["asset"]: item for item in missing.get("runtime_textures", [])}
    links = defaultdict(list)
    for edge in graph["edges"]:
        links[edge["from"]].append(edge)

    def resolve_edge(edge):
        if edge["to"]:
            return {**edge, "classification": "resolved"}
        uid = edge["uuid"]
        target = edge.get("redirect_bundle")
        alternatives = [value for value in assets.values()
                        if value["uuid"].split("@")[0] == uid.split("@")[0]
                        and (not target or bundles[value["bundle"]]["name"] == target)]
        return {**edge, "source_asset": assets[edge["from"]]["logical_path"],
                "source_type": assets[edge["from"]]["type"],
                "target_bundles": [bundle for bundle in bundles.values() if bundle["name"] == target],
                "same_root_candidates": [{key: value[key] for key in ("id", "uuid", "type", "decoded_source")}
                                         for value in alternatives],
                "classification": "target_missing_exact_uuid_same_root_other_type" if alternatives else "target_unindexed"}

    findings = []
    for selector in selectors:
        matches = [asset for asset in assets.values() if selector in (asset["id"], asset["logical_path"])]
        if len(matches) != 1 or matches[0]["id"] not in rows:
            raise ValueError(f"selector must identify exactly one recovered Prefab: {selector}")
        root = matches[0]["id"]
        relative = rows[root]["files"][0]["path"]
        structure = read(source / relative)
        nodes, depth, builtin, custom = tree_metrics(structure["tree"])
        visited, todo, unresolved = set(), [root], []
        while todo:
            current = todo.pop()
            if current in visited:
                continue
            visited.add(current)
            for edge in links[current]:
                if edge["to"]:
                    todo.append(edge["to"])
                else:
                    unresolved.append(resolve_edge(edge))
        concrete = [assets[item] for item in sorted(visited)]
        categories = {"animation": {"cc.AnimationClip"}, "spine": {"sp.SkeletonData"},
                      "mesh": {"cc.Mesh"}, "material": {"cc.Material"}, "nested_prefab": {"cc.Prefab"}}
        direct = {edge["to"] for edge in links[root] if edge["to"]}
        findings.append({
            "selector": selector, "asset": root, "structure": relative, "source": matches[0]["decoded_source"],
            "nodes": nodes, "depth_root_one": depth, "builtin_components": builtin, "custom_components": custom,
            "components_outside_generator_allowlist": {
                name: count for name, count in {**builtin, **custom}.items() if name not in COMPONENTS},
            "direct_sprite_evidence": sprite_evidence(structure["tree"], links[root], exported, runtime),
            "reachable_sprite_frames": {
                "indexed": sum(item["type"] == "cc.SpriteFrame" for item in concrete),
                "exported_static": sum(item["id"] in exported for item in concrete),
                "runtime_render_targets": [runtime[item["id"]] for item in concrete if item["id"] in runtime],
            },
            "direct_dependencies": sorted(direct), "reachable_dependencies": sorted(visited - {root}),
            "reachable_by_bundle": dict(Counter(bundles[item["bundle"]]["name"] for item in concrete)),
            "missing_native": [{key: item[key] for key in ("id", "type", "logical_path", "native_version")}
                               for item in concrete if item["requires_native"] and not item["native_files"]
                               and not item["redirect_bundle"]],
            "unresolved_references": unresolved,
            "unparsed_imports": [item["id"] for item in concrete if not item["decoded_source"] and not item["redirect_bundle"]],
            "inline_prefab_instances": sum(isinstance(item, dict) and item.get("__type__") == "cc.PrefabInstance"
                                           for item in walk(structure["objects"])),
            "dependency_types": {name: [item["id"] for item in concrete
                                        if item["id"] != root and item["type"] in types]
                                 for name, types in categories.items()},
        })
    redirects = [resolve_edge(edge) for edge in missing["missing_references"]]
    result = {"schema_version": 1, "bundle_coverage": coverage["bundle_versions"],
              "scope": "static serialized asset closure; root depth is 1", "prefabs": findings,
              "unresolved_bundle_references": redirects}
    write(output / "main-prefab-coverage.json", result)
    lines = ["# Cocos 主 Prefab 静态覆盖", "",
             "统计来自 M2 的编译序列化、Bundle 索引和依赖边。层级根计为 1。静态传递闭包中的子 Prefab 单独计数，节点总数只计所在文件直接可读的树。", "",
             "| Prefab | 节点 | 深度 | 内建组件 | 自定义组件 | 直接依赖 | 传递依赖 | 缺 Native | 未定位引用 | Prefab 依赖 | 内嵌实例 | Animation | Spine | Mesh | 材质 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for item in findings:
        counts = [item["nodes"], item["depth_root_one"], sum(item["builtin_components"].values()),
                  sum(item["custom_components"].values()), len(item["direct_dependencies"]),
                  len(item["reachable_dependencies"]), len(item["missing_native"]), len(item["unresolved_references"])]
        counts.extend((len(item["dependency_types"]["nested_prefab"]), item["inline_prefab_instances"]))
        counts.extend(len(item["dependency_types"][key]) for key in ("animation", "spine", "mesh", "material"))
        lines.append(f"| `{item['selector']}` | " + " | ".join(map(str, counts)) + " |")
    lines.extend(["", "## Sprite 静态引用核对", "",
                  "| Prefab | 静态图已导出 | 运行时渲染目标 | 没有序列化 SpriteFrame | 未解析或未导出 |",
                  "| --- | ---: | ---: | ---: | ---: |"])
    for item in findings:
        counts = item["direct_sprite_evidence"]["counts"]
        values = [counts.get(key, 0) for key in ("exported_static_frame", "runtime_render_texture",
                                                "no_serialized_frame", "unresolved_or_not_exported")]
        lines.append(f"| `{item['selector']}` | " + " | ".join(map(str, values)) + " |")
    lines.extend(["", "上表统计各 Prefab 自身的 Sprite 组件。已导出表示 M2 有对应的静态图片，编辑器绑定次数需独立验收。"])
    lines.extend(["", "## 跨 Bundle 未定位引用", "",
                  "| 来源 | 预期类型 | 目标 Bundle | 同根 UUID 候选 |", "| --- | --- | --- | --- |"])
    for edge in redirects:
        sibling = ", ".join(f"`{item['uuid']}` ({item['type']})" for item in edge["same_root_candidates"]) or "无"
        lines.append(f"| `{edge['source_asset']}` | {edge['source_type']} | {edge.get('redirect_bundle')} | {sibling} |")
    lines.extend(["", "目标 Bundle 已存在。确切 UUID 和类型缺席的条目继续保留为未定位。"
                  "同根 SpriteFrame 候选可作为进一步调查线索，不能替代 ImageAsset 或 Texture2D。"
                  "未定位条目的原生文件成因需要继续对照构建器输出。", "",
                  "组件类型、缺失资源和逐条引用见 [覆盖明细](main-prefab-coverage.json)。"])
    (output / "main-prefab-analysis.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result
