"""Analyze Cocos recovery graphs and generate assets into an existing project."""

import argparse
from pathlib import Path
import sys

from .analysis import analyze, write
from .project import Project


def main(argv=None):
    parser = argparse.ArgumentParser(prog="CocosProjectGenerator", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    report = sub.add_parser("analyze", help="report static Prefab coverage")
    report.add_argument("--prefab", action="append", required=True)
    generate = sub.add_parser("generate", help="export editable assets from original project data")
    generate.add_argument("--asset", action="append", required=True)
    generate.add_argument("--project", type=Path, required=True)
    generate.add_argument("--namespace", default="M3Generated")
    generate.add_argument("--resources", type=Path, help="existing imported assets mapping")
    generate.add_argument("--resource-root", default=".", help="imported mapping path prefix under assets")
    generate.add_argument("--engine-version", help="source Creator version for a missing or mixed manifest")
    generate.add_argument("--replace-generated", action="store_true",
                          help="back up and replace previously generated files, including editor-resaved files")
    for command in (report, generate):
        command.add_argument("--source", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "analyze":
            result = analyze(args.source, args.out, args.prefab)
            print(f"{len(result['prefabs'])} Prefab graphs | {args.out}")
        else:
            project = Project(args.source, args.project, args.namespace, args.replace_generated,
                              args.resources, args.resource_root, args.engine_version)
            if args.out.resolve().is_relative_to(project.project / "assets"):
                raise ValueError("report output must be outside project assets")
            if args.out.resolve().is_relative_to(project.source):
                raise ValueError("report output must be outside source evidence")
            values = project.generate(args.asset)
            for name, value in zip(("uuid-mapping", "component-coverage", "unresolved-references"), values):
                write(args.out / (name + ".json"), value)
            structures = values[1]["structures"]
            unverified = sum(len(item.get("compatibility", {}).get("unverified_properties", [])) for item in structures)
            print(f"{len(values[0]['assets'])} mapped assets, {len(structures)} structures, "
                  f"{unverified} unverified properties | {project.root}")
        return 0
    except (OSError, ValueError, TypeError, KeyError, IndexError, StopIteration) as exc:
        print(f"CocosProjectGenerator: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
