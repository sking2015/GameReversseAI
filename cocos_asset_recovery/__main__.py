"""Import local Cocos Web evidence and recover indexed assets without running the build."""

import argparse
from collections import OrderedDict
from pathlib import Path
import re
import sys

from web_resource_inspector.storage import write_json

from .bundles import Catalog
from .recovery import Recovery, row_file
from .reports import asset_record, coverage, missing_report
from .sources import Sources


class BatchSource(argparse.Action):
    def __call__(self, parser, namespace, value, option_string=None):
        batch, separator, path = value.partition("=")
        if not separator or not path or not re.fullmatch(r"[\w.-]+", batch):
            raise argparse.ArgumentError(self, "expected BATCH=PATH")
        collected = getattr(namespace, self.dest, None) or []
        setattr(namespace, self.dest, [*collected, (batch, option_string[2:], Path(path).resolve())])


def collect_plan(args):
    if not args.source:
        raise ValueError("supply at least one --raw or --har input")
    batches = OrderedDict()
    for batch, kind, source in args.source:
        if (kind == "raw" and not source.is_dir()) or (kind == "har" and not source.is_file()):
            raise ValueError(f"invalid {kind} input: {source}")
        if kind == "raw" and args.out.is_relative_to(source):
            raise ValueError("output must be outside each Raw source directory")
        entries = batches.setdefault(batch, [])
        if (kind, source) not in entries:
            entries.append((kind, source))
    return batches


def run(args):
    batches = collect_plan(args)
    sources = Sources(args.out)
    previous = {"bundle_versions": {role: {"indexed": 0, "located": 0} for role in ("import", "native")},
                "scenes": []}
    snapshots = []
    for batch, paths in batches.items():
        before = set(sources.contents)
        prior_files = set(sources.inventory())
        for kind, path in paths:
            if kind == "raw":
                sources.import_raw(batch, path, set(args.raw_host))
            else:
                sources.import_har(batch, path, set(args.har_host))
        catalog = Catalog(sources, set(args.primary_bundle))
        edges = catalog.edges()
        current = coverage(catalog, edges)
        new_hashes = sorted(sources.contents.keys() - before)
        new_paths = sorted(set(sources.inventory()) - prior_files)
        changes = {role: {key: total - previous["bundle_versions"][role][key]
                          for key, total in values.items()}
                   for role, values in current["bundle_versions"].items()}
        prior_scenes = {row["root"]: row for row in previous["scenes"]}
        scene_delta = []
        for scene in current["scenes"]:
            old = prior_scenes.get(scene["root"], {})
            scene_delta.append({"root": scene["root"], "scene": scene["scene"],
                                "serialized_import_decoded": scene["serialized_import"]["decoded"] -
                                old.get("serialized_import", {}).get("decoded", 0),
                                "native_located": scene["native"]["located"] - old.get("native", {}).get("located", 0)})
        snapshots.append({
            "batch": batch, "inputs": [{"kind": kind, "path": str(path)} for kind, path in paths],
            "new_sha256": new_hashes, "new_locations": [row_file(file) for file in new_paths],
            "delta_bundle_version_totals": changes, "delta_scene_counts": scene_delta, "coverage": current,
        })
        previous = current
    args.out.mkdir(parents=True, exist_ok=True)
    restoration = Recovery(catalog, edges, args.out)
    restored = restoration.run()
    if args.recover_unindexed:
        restored = restoration.recover_unindexed()
    bundles = [{"id": bundle.id, "name": bundle.name, "role": bundle.role,
                "dependencies": bundle.deps, "configs": [row_file(file) for file in bundle.configs],
                "roots": sorted(bundle.roots)} for bundle in catalog.bundles.values()]
    manifest = {
        "schema_version": 1, "engine_settings": [
            {"file": row_file(file), "engine_version": data["CocosEngine"], "launch": data.get("launch")}
            for _, file, data in catalog.settings],
        "batches": [{"id": row["batch"], "inputs": row["inputs"]} for row in snapshots],
        "har_documents": sources.har_documents, "har_observations": sources.observations,
        "content": sources.contents, "bundles": bundles,
        "assets": [asset_record(asset) for asset in catalog.assets.values()],
        "recovered": restoration.records, "recovered_counts": restored,
    }
    write_json(args.out / "asset-manifest.json", manifest)
    write_json(args.out / "dependency-graph.json", {
        "bundles": bundles, "assets": [{"id": asset.id, "uuid": asset.uuid, "bundle": asset.bundle,
                                       "type": asset.kind} for asset in catalog.assets.values()],
        "edges": edges, "scenes": current["scenes"],
    })
    write_json(args.out / "resource-coverage.json", current)
    write_json(args.out / "missing-assets.json", missing_report(catalog, edges, restoration))
    write_json(args.out / "batch-delta.json", {"batches": snapshots})
    write_json(args.out / "feasibility.json", restoration.feasibility)
    print(f"{len(bundles)} bundles, {len(catalog.assets)} indexed assets")
    print(f"{restored} | {args.out}")
    return 0 if bundles else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="CocosAssetRecovery", description=__doc__)
    parser.add_argument("--raw", action=BatchSource, dest="source", metavar="BATCH=DIR")
    parser.add_argument("--har", action=BatchSource, dest="source", metavar="BATCH=FILE")
    parser.add_argument("--har-host", action="append", default=[], help="include only this recorded host, repeatable")
    parser.add_argument("--raw-host", action="append", default=[], help="include only this top-level Raw hostname directory")
    parser.add_argument("--recover-unindexed", action="store_true", help="also recover media unlinked to any Bundle from the selected inputs")
    parser.add_argument("--primary-bundle", action="append", default=[], help="label this Bundle as game-specific")
    parser.add_argument("--out", type=lambda value: Path(value).resolve(), required=True)
    args = parser.parse_args(argv)
    try:
        if any(not re.fullmatch(r"[a-zA-Z0-9.-]+", host) or host in {".", ".."}
               for host in args.raw_host + args.har_host):
            raise ValueError("invalid capture hostname filter")
        args.har_host = [host.lower() for host in args.har_host]
        return run(args)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        print(f"CocosAssetRecovery: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
