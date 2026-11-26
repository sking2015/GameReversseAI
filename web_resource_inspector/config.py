from dataclasses import dataclass, replace
import ipaddress
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit


def normalize_domain(value: str) -> str:
    value = value.strip().rstrip(".").lower()
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        domain = value.encode("idna").decode("ascii")
        labels = domain.split(".")
        if len(domain) > 253 or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in labels
        ):
            raise ValueError(f"invalid allowlist hostname: {value!r}") from None
        return domain


def web_domain(url: str) -> str | None:
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or "\\" in parsed.netloc
            or any(ord(char) < 32 or ord(char) == 127 for char in url)
        ):
            return None
        port = parsed.port
        if port == 0:
            return None
        return normalize_domain(parsed.hostname)
    except ValueError:
        return None


@dataclass(frozen=True)
class Settings:
    timeout: float
    max_redirects: int
    max_concurrent: int
    requests_per_second: float
    max_html_bytes: int
    max_download_bytes: int
    max_har_bytes: int
    allowed_domains: tuple[str, ...]

    def allows(self, url: str) -> bool:
        return web_domain(url) in self.allowed_domains


def load_settings(path: Path | None = None, **overrides) -> Settings:
    values = json.loads(Path(__file__).with_name("settings.json").read_text(encoding="utf-8"))
    if path:
        custom = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(custom, dict) or custom.keys() - values.keys():
            raise ValueError("configuration must be an object with known settings")
        values.update(custom)
    values.update({key: value for key, value in overrides.items() if value is not None})
    for name in ("timeout", "requests_per_second"):
        value = values[name]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be a positive finite number")
    for name in ("max_redirects", "max_concurrent", "max_html_bytes", "max_download_bytes", "max_har_bytes"):
        minimum = 0 if name == "max_redirects" else 1
        if type(values[name]) is not int or values[name] < minimum:
            raise ValueError(f"{name} must be an integer >= {minimum}")
    domains = values["allowed_domains"]
    if not isinstance(domains, list) or not all(isinstance(value, str) for value in domains):
        raise ValueError("allowed_domains must be a list of hostnames")
    settings = Settings(**values)
    return replace(settings, allowed_domains=tuple(dict.fromkeys(map(normalize_domain, domains))))
