from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import url2pathname

from bs4 import BeautifulSoup
import tinycss2

from .config import web_domain
from .identify import hinted_type
from .manifest import Reference, ResourceManifest


TAG_ATTRIBUTES = {
    "script": {"src": "javascript"}, "img": {"src": "image"},
    "image": {"href": "image", "xlink:href": "image"},
    "use": {"href": "other", "xlink:href": "other"},
    "audio": {"src": "audio"}, "video": {"src": "video", "poster": "image"},
    "iframe": {"src": "iframe"}, "frame": {"src": "iframe"},
    "track": {"src": "text"}, "embed": {"src": "other"}, "object": {"data": "other"},
    "body": {"background": "image"}, "input": {"src": "image"},
}
LINK_TYPES = {
    "stylesheet": "css", "icon": "image", "apple-touch-icon": "image",
    "apple-touch-icon-precomposed": "image", "mask-icon": "image",
    "manifest": "json", "modulepreload": "javascript", "preload": "other", "prefetch": "other",
}
PRELOAD_TYPES = {
    "script": "javascript", "style": "css", "image": "image", "font": "font",
    "audio": "audio", "video": "video", "document": "html", "track": "text",
    "worker": "javascript",
}
META_TYPES = {
    "og:image": "image", "twitter:image": "image", "twitter:image:src": "image",
    "og:audio": "audio", "og:video": "video",
}


def srcset_urls(value: str):
    position = 0
    while position < len(value):
        while position < len(value) and value[position] in " \t\n\r\f,":
            position += 1
        start = position
        while position < len(value) and value[position] not in " \t\n\r\f":
            position += 1
        url = value[start:position]
        if not url:
            break
        yield url.rstrip(",")
        if url.endswith(","):
            continue
        depth = 0
        while position < len(value):
            char = value[position]
            position += 1
            if char == "," and depth == 0:
                break
            if char == "(":
                depth += 1
            elif char == ")" and depth:
                depth -= 1


def css_urls(tokens):
    for token in tokens:
        if token.type == "url":
            yield token.value
        elif token.type == "function":
            args = [item for item in token.arguments if item.type not in {"whitespace", "comment"}]
            if token.lower_name == "url" and len(args) == 1 and args[0].type == "string":
                yield args[0].value
            elif token.lower_name != "url":
                yield from css_urls(args)
        elif token.type.endswith(" block"):
            yield from css_urls(token.content)


def sheet_urls(rules, kind="other"):
    for rule in rules:
        if rule.type == "at-rule" and rule.lower_at_keyword == "import":
            values = [token for token in rule.prelude if token.type not in {"whitespace", "comment"}]
            if values:
                first = values[0]
                if first.type == "string":
                    yield first.value, "css"
                else:
                    yield from ((url, "css") for url in css_urls([first]))
        elif rule.type == "at-rule" and rule.content is not None:
            nested_kind = "font" if rule.lower_at_keyword == "font-face" else kind
            yield from sheet_urls(tinycss2.parse_blocks_contents(rule.content), nested_kind)
        elif rule.type == "qualified-rule":
            yield from sheet_urls(tinycss2.parse_blocks_contents(rule.content), kind)
        elif rule.type == "declaration":
            yield from ((url, kind) for url in css_urls(rule.value))


def declarations(tag):
    for attr, kind in TAG_ATTRIBUTES.get(tag.name, {}).items():
        yield tag.get(attr), attr, kind
    if tag.name == "source":
        parent = getattr(tag.parent, "name", None)
        yield tag.get("src"), "src", {"picture": "image", "audio": "audio", "video": "video"}.get(parent, "other")
    if tag.name in {"img", "source"}:
        yield from ((url, "srcset", "image") for url in srcset_urls(tag.get("srcset", "")))
    if tag.name == "link":
        for rel in tag.get("rel", []):
            rel = rel.lower()
            if rel in LINK_TYPES:
                kind = LINK_TYPES[rel]
                if kind == "other":
                    kind = PRELOAD_TYPES.get(tag.get("as", "").lower(), kind)
                yield tag.get("href"), f"href[{rel}]", kind
                if rel == "preload":
                    yield from ((url, "imagesrcset", "image") for url in srcset_urls(tag.get("imagesrcset", "")))
    if tag.name == "a" and tag.has_attr("download"):
        yield tag.get("href"), "href[download]", "other"
    if tag.name == "meta":
        key = (tag.get("property") or tag.get("name") or "").lower()
        kind = META_TYPES.get(key.removesuffix(":secure_url").removesuffix(":url"))
        if kind:
            yield tag.get("content"), f"content[{key}]", kind
    if tag.has_attr("style"):
        yield from ((url, "style", kind) for url, kind in sheet_urls(tinycss2.parse_blocks_contents(tag["style"])))
    if tag.name == "style":
        yield from ((url, "text", kind) for url, kind in sheet_urls(tinycss2.parse_stylesheet(tag.string or "")))


def join(base: str, value: str) -> str:
    http_whitespace = value.strip(" \t\n\r\f")
    return urldefrag(urljoin(base, http_whitespace))[0]


def analyze_html(body: bytes, source: str, base: str, manifest: ResourceManifest,
                 encoding: str | None = None) -> str:
    soup = BeautifulSoup(body, "html.parser", from_encoding=encoding)
    declared_base = soup.find("base", href=True)
    if declared_base:
        raw = declared_base["href"]
        try:
            candidate = join(base, raw)
            if not web_domain(candidate) and not (
                urlsplit(base).scheme == "file" and urlsplit(candidate).scheme == "file"
                and not urlsplit(candidate).netloc
            ):
                raise ValueError("unsupported base URL")
            base = candidate
        except ValueError as exc:
            manifest.issues.append({"source": source, "reason": str(exc), "declared_value": raw})
    for tag in soup.find_all(True):
        for raw, attr, kind in declarations(tag):
            if not raw or not raw.strip() or raw.lstrip().startswith("#"):
                continue
            relation = f"{tag.name}.{attr}"
            try:
                url = join(base, raw)
                parsed = urlsplit(url)
                if parsed.scheme in {"data", "blob"}:
                    manifest.issues.append({"source": source, "relation": relation,
                                            "reason": f"inline or runtime URL ({parsed.scheme})",
                                            "declared_value": raw[:120]})
                    continue
                local = (parsed.scheme == "file" and urlsplit(base).scheme == "file"
                         and not parsed.netloc)
                if not web_domain(url) and not local:
                    raise ValueError("unsupported or invalid resource URL")
                if kind == "other":
                    hint = hinted_type(url, tag.get("type"))
                    if hint != "unknown":
                        kind = hint
                reference = Reference(source, relation, raw, tag.sourceline, kind)
                if local:
                    manifest.add(url, kind, url=url, local_path=url2pathname(parsed.path),
                                 reference=reference)
                else:
                    manifest.add(url, kind, url=url, reference=reference)
            except ValueError as exc:
                manifest.issues.append({"source": source, "relation": relation,
                                        "reason": str(exc), "declared_value": raw[:120]})
    return base
