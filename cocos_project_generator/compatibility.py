"""Check Creator version compatibility without writing project assets."""

import argparse
import json
from pathlib import Path

from .analysis import read, write


TRANSFORM_DEFAULTS = {
    "_lpos": ("position", "cc.Vec3", {"x": 0, "y": 0, "z": 0}),
    "_lrot": ("rotation", "cc.Quat", {"x": 0, "y": 0, "z": 0, "w": 1}),
    "_lscale": ("scale", "cc.Vec3", {"x": 1, "y": 1, "z": 1}),
}

CONSTRUCTOR_DEFAULTS_38 = {
    "cc.Node": {"_active": True, "_layer": 1 << 30},
    "cc.Scene": {"_active": True},
    "cc.UITransform": {"_contentSize": [100, 100], "_anchorPoint": [0.5, 0.5]},
    "cc.Sprite": {"_sizeMode": 1, "_spriteFrame": None},
    "cc.Label": {"_string": "", "_fontSize": 40, "_lineHeight": 40, "_isSystemFontUsed": True,
                 "_horizontalAlign": 1, "_verticalAlign": 1, "_overflow": 0},
    "cc.UIOpacity": {"_opacity": 255},
    "cc.Prefab": {"persistent": False},
}

# The profiles share values only for fields whose constructors agree.
PROFILES = {
    "3.8.5": {"transforms": TRANSFORM_DEFAULTS, "fields": CONSTRUCTOR_DEFAULTS_38, "enabled": True},
    "3.8.8": {"transforms": TRANSFORM_DEFAULTS, "fields": CONSTRUCTOR_DEFAULTS_38, "enabled": True},
}
PAIRS = {("3.8.5", "3.8.8"), ("3.8.8", "3.8.8")}
OBSERVED_DEFAULTS = PROFILES["3.8.8"]["fields"]


def manifest_version(manifest, explicit=None):
    versions = {row["engine_version"] for row in manifest.get("engine_settings", [])}
    if explicit:
        if versions and explicit not in versions:
            raise ValueError(f"source engine {explicit} conflicts with manifest versions {sorted(versions)}")
        return explicit
    return next(iter(versions)) if len(versions) == 1 else None


def engine_version(source, explicit):
    for parent in source.resolve().parents:
        if parent.name == "structures":
            manifest = parent.parent / "asset-manifest.json"
            if manifest.is_file():
                version = manifest_version(read(manifest), explicit)
                if version:
                    return version
    if explicit:
        return explicit
    raise ValueError("could not determine source engine version; supply --engine-version")


class VersionCompatibility:
    def __init__(self, source, target):
        if (source, target) not in PAIRS:
            supported = ", ".join(f"{start} -> {end}" for start, end in sorted(PAIRS))
            raise ValueError(f"unsupported Creator version pair {source} -> {target}; supported: {supported}")
        self.source, self.target = source, target
        self.profile = PROFILES[source]
        self.target_profile = PROFILES[target]
        self.warnings = {}

    def check(self, kind, props, path):
        if self.source == self.target:
            return
        known = self.profile["fields"].get(kind, {})
        structural = {"__type__", "_name", "_id", "_parent", "_children", "_components",
                      "_prefab", "__prefab", "node", "_enabled", "_trs", "_lpos", "_lrot", "_lscale"}
        for field in sorted(props.keys() - known.keys() - structural):
            key = kind, field
            self.warnings.setdefault(key, {"type": kind, "property": field, "first_path": list(path),
                                           "reason": "property has no cross-version verification; copied as serialized"})

    def report(self):
        return {"source_engine": self.source, "target_editor": self.target,
                "default_policy": "Known source defaults are compared with the target constructor profile. "
                                  "Omitted fields outside the profiles use target constructor defaults and are unverified.",
                "unverified_properties": list(self.warnings.values())}


def inspect_properties(value, policy, path=()):
    if isinstance(value, dict):
        if isinstance(value.get("__type__"), str):
            policy.check(value["__type__"], value, path)
        for key, item in value.items():
            inspect_properties(item, policy, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            inspect_properties(item, policy, (*path, index))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", type=Path, help="inspect a CocosAssetRecovery structures JSON")
    source.add_argument("--manifest", type=Path, help="read the source version from asset-manifest.json")
    parser.add_argument("--source-engine", help="source version or explicit choice for a mixed manifest")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--project", type=Path, help="read creator.version from target package.json")
    target.add_argument("--target-editor", help="target Creator version")
    parser.add_argument("--out", type=Path, help="JSON report path (default: stdout)")
    args = parser.parse_args(argv)
    try:
        source_version = (engine_version(args.input, args.source_engine) if args.input else
                          manifest_version(read(args.manifest), args.source_engine) if args.manifest else args.source_engine)
        if not source_version:
            raise ValueError("source version is missing or ambiguous; supply --source-engine")
        target_version = (read(args.project / "package.json")["creator"]["version"] if args.project else args.target_editor)
        policy = VersionCompatibility(source_version, target_version)
        if args.input:
            document = read(args.input)
            inspect_properties(document["objects"], policy, ("objects",))
        result = {"supported": True, "inspection_scope": "M2 object table" if args.input else "version pair",
                  **policy.report()}
        if args.out:
            protected = [args.input, args.manifest]
            if args.project:
                protected.append(args.project / "package.json")
                if args.out.resolve().is_relative_to((args.project / "assets").resolve()):
                    raise ValueError("report must be outside project assets")
            if any(path and args.out.resolve() == path.resolve() for path in protected):
                raise ValueError("report would overwrite an input file")
            write(args.out, result)
        else:
            print(json.dumps(result, indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
