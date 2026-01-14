from __future__ import annotations

import hashlib
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def ensure_scheme(url: str) -> str:
    if "://" in url:
        return url
    return f"https://{url}"


def _normalize_netloc(scheme: str, netloc: str) -> str:
    netloc = netloc.lower()
    if ":" not in netloc:
        return netloc
    host, port = netloc.rsplit(":", 1)
    if (scheme == "http" and port == "80") or (scheme == "https" and port == "443"):
        return host
    return netloc


def canonicalize_url(url: str, keep_query: bool) -> str | None:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        return None
    scheme = parsed.scheme.lower()
    netloc = _normalize_netloc(scheme, parsed.netloc)
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query = parsed.query if keep_query else ""
    return urlunsplit((scheme, netloc, path, query, ""))


def is_within_base(url: str, base_url: str) -> bool:
    target = urlsplit(url)
    base = urlsplit(base_url)
    if target.scheme != base.scheme or target.netloc != base.netloc:
        return False
    base_path = base.path.rstrip("/")
    if not base_path:
        return True
    return target.path == base_path or target.path.startswith(f"{base_path}/")


def site_root_dir(base_url: str, out_dir: Path) -> Path:
    parsed = urlsplit(base_url)
    netloc = parsed.netloc.lower().replace(":", "-")
    if not netloc:
        netloc = "site"
    return out_dir / netloc


def url_to_output_path(url: str, out_dir: Path) -> Path:
    parsed = urlsplit(url)
    path = parsed.path or "/"
    if path == "/":
        out_path = out_dir / "index.md"
    else:
        trimmed = path.rstrip("/")
        segments = [seg for seg in trimmed.split("/") if seg]
        last = segments[-1] if segments else ""
        if "." in last:
            name = last
            if name.lower().endswith((".html", ".htm")):
                name = name.rsplit(".", 1)[0]
            segments[-1] = name
            out_path = out_dir.joinpath(*segments).with_suffix(".md")
        else:
            out_path = out_dir.joinpath(*segments, "index.md")

    if parsed.query:
        digest = hashlib.sha1(parsed.query.encode("utf-8")).hexdigest()[:10]
        stem = out_path.stem
        out_path = out_path.with_name(f"{stem}__q-{digest}{out_path.suffix}")
    return out_path
