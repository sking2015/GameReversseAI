from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
from pathlib import Path

from .config import web_domain


@dataclass(frozen=True)
class Reference:
    source: str
    relation: str
    declared_value: str
    line: int | None = None
    resource_type: str | None = None


@dataclass
class Resource:
    id: str
    url: str | None
    resource_type: str
    domain: str | None
    local_path: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None
    status: str = "discovered"
    reason: str | None = None
    references: list[Reference] = field(default_factory=list)
    detected_format: str | None = None
    features: dict = field(default_factory=dict)
    duplicate_of: str | None = None
    http: dict | None = None


@dataclass
class ResourceManifest:
    source: str
    operation: str
    resources: dict[str, Resource] = field(default_factory=dict)
    issues: list[dict] = field(default_factory=list)
    documents: list[dict] = field(default_factory=list)

    def add(self, identifier: str, resource_type: str, *, url: str | None = None,
            local_path: str | None = None, reference: Reference | None = None) -> Resource:
        key = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
        if key not in self.resources:
            self.resources[key] = Resource(
                key, url, resource_type, web_domain(url) if url else None, local_path,
            )
        resource = self.resources[key]
        if reference and reference not in resource.references:
            resource.references.append(reference)
        if resource.resource_type in {"unknown", "other"}:
            resource.resource_type = resource_type
        return resource

    def mark_duplicates(self) -> None:
        first = {}
        for resource in self.resources.values():
            resource.duplicate_of = None
            if resource.sha256:
                original = first.setdefault(resource.sha256, resource.id)
                if original != resource.id:
                    resource.duplicate_of = original

    def to_dict(self, output: Path) -> dict:
        return {
            "schema_version": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source": self.source,
            "operation": self.operation,
            "output_root": str(output),
            "documents": self.documents,
            "issues": self.issues,
            "resources": [asdict(resource) for resource in self.resources.values()],
        }
