from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from .manifest import ResourceManifest
from .storage import atomic_write, write_json


def markdown_cell(value) -> str:
    result = str(value if value is not None else "—")
    return (result.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("|", "&#124;").replace("`", "&#96;").replace("[", "&#91;")
            .replace("]", "&#93;").replace("*", "&#42;").replace("_", "&#95;")
            .replace("\r", " ").replace("\n", " "))


def make_reports(manifest: ResourceManifest, output: Path) -> None:
    serialized = manifest.to_dict(output)
    write_json(output / "resource-manifest.json", serialized)
    types = Counter()
    statuses = Counter()
    domains = defaultdict(Counter)
    domain_statuses = defaultdict(Counter)
    unknown = []
    errors = []
    for resource in manifest.resources.values():
        domain = resource.domain or "(local)"
        types[resource.resource_type] += 1
        statuses[resource.status] += 1
        domains[domain][resource.resource_type] += 1
        domain_statuses[domain][resource.status] += 1
        if resource.resource_type == "unknown" or resource.detected_format == "binary":
            unknown.append(resource)
        if resource.reason or resource.status in {"failed", "blocked"}:
            errors.append(resource)
    write_json(output / "domain-summary.json", {
        "total": len(manifest.resources), "types": dict(types), "statuses": dict(statuses),
        "domains": {
            name: {"total": sum(counts.values()), "types": dict(counts), "statuses": dict(domain_statuses[name])}
            for name, counts in sorted(domains.items())
        },
    })
    jobs = [asdict(resource) for resource in manifest.resources.values()
            if resource.status in {"downloaded", "cached", "failed", "blocked", "skipped"}]
    if manifest.operation != "download":
        jobs = []
    write_json(output / "download-report.json", {
        "executed": manifest.operation == "download", "total": len(jobs),
        "statuses": dict(Counter(job["status"] for job in jobs)), "jobs": jobs,
        "operation": manifest.operation, "indexed_resources": len(manifest.resources),
        "capture_extraction": dict(statuses) if manifest.operation == "extract-har" else None,
        "documents": manifest.documents, "issues": manifest.issues,
    })
    lines = [
        "# Web Resource Inspector", "",
        f"- Operation: {markdown_cell(manifest.operation)}",
        f"- Source: {markdown_cell(manifest.source)}",
        f"- Resources: {len(manifest.resources)}",
        f"- Duplicate resources: {sum(bool(resource.duplicate_of) for resource in manifest.resources.values())}",
        "",
    ]
    if manifest.operation == "inspect":
        lines.extend(["Coverage: HTML declarations only. Asset download was disabled.", ""])
    elif manifest.operation == "download":
        lines.extend(["Coverage: HTML declarations only. Runtime requests require a separate capture.", ""])
    elif manifest.operation in {"import-har", "extract-har"}:
        lines.extend(["Coverage: recorded HTTP GET requests. Extracted resources require complete response bodies in the capture.", ""])
    for title, counts in (("Types", types), ("Domains", {k: sum(v.values()) for k, v in domains.items()}),
                          ("Statuses", statuses)):
        lines.extend([f"## {title}", "", "| Name | Count |", "| --- | ---: |"])
        lines.extend(f"| {markdown_cell(key)} | {value} |" for key, value in sorted(counts.items()))
        lines.append("")
    lines.extend(["## Document evidence", ""])
    for document in manifest.documents:
        http = document.get("http") or {}
        fields = (document.get("source"), document.get("status"), http.get("status_code"),
                  document.get("local_path"), document.get("sha256"))
        lines.append("- " + " · ".join(markdown_cell(field) for field in fields if field is not None))
    lines.extend(["", "## Successful resources", "", "| Status | Resource | Evidence |", "| --- | --- | --- |"])
    for resource in manifest.resources.values():
        if resource.status in {"downloaded", "cached", "scanned", "captured"}:
            lines.append(f"| {resource.status} | {markdown_cell(resource.url or resource.local_path)} | "
                         f"{markdown_cell(resource.local_path)} |")
    lines.extend(["", "## Failures and blockers", "",
                  "| Status | Resource or source | Reason |", "| --- | --- | --- |"])
    for resource in errors:
        lines.append(f"| {resource.status} | {markdown_cell(resource.url or resource.local_path)} | "
                     f"{markdown_cell(resource.reason)} |")
    for issue in manifest.issues:
        lines.append(f"| {markdown_cell(issue.get('status', 'unresolved'))} | "
                     f"{markdown_cell(issue.get('source'))} | {markdown_cell(issue.get('reason'))} |")
    lines.extend(["", "## Unknown resources", "", "| Resource | Header (hex) |", "| --- | --- |"])
    for resource in unknown:
        lines.append(f"| {markdown_cell(resource.url or resource.local_path)} | "
                     f"{markdown_cell(resource.features.get('head_hex'))} |")
    atomic_write(output / "analysis-report.md", "\n".join(lines) + "\n")
