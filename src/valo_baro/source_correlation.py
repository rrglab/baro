"""Conservative cross-source URL grouping of unqualified observations.

Inspired by Horizon v2.1.0 (0bb2e09). Correlation is not corroboration:
retain every original observation and never infer truth or admissibility.
"""
from collections.abc import Iterable, Mapping
from copy import deepcopy
from urllib.parse import unquote_plus, urlsplit

_TRACKING = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid"}


def url_key(url):
    """Conservative locator identity; preserve queries, path and scheme."""
    if not isinstance(url, str) or any(ch.isspace() or ord(ch) < 32 for ch in url):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        if parts.username is not None or parts.password is not None:
            return None
        port = parts.port
    except ValueError:
        return None
    if (parts.scheme, port) in (("http", 80), ("https", 443)):
        port = None
    query = "&".join(p for p in parts.query.split("&")
                     if not (unquote_plus(p.partition("=")[0]).lower().startswith("utm_")
                             or unquote_plus(p.partition("=")[0]).lower() in _TRACKING))
    return (parts.scheme, parts.hostname.lower(), port, parts.path or "/", query)


def correlate_sources(records: Iterable[Mapping]) -> list[list[dict]]:
    """Group by URL and caller-provided profile without destructive merging.

    An absent/fallback URL, missing profile, or chart snapshot is never
    conflated with another observation. Original records remain unmodified.
    """
    groups = {}
    for index, record in enumerate(records):
        item = deepcopy(dict(record))
        metadata = item.get("evidence") or {}
        profile = item.get("profile")
        key = url_key(item.get("url"))
        if (key is None or not isinstance(profile, str) or not profile.strip()
                or item.get("url_is_fallback") or metadata.get("url_is_fallback")
                or metadata.get("timestamp_kind") == "chart_snapshot"):
            group = ("single", index)
        else:
            group = ("locator", profile, key)
        groups.setdefault(group, []).append(item)
    return list(groups.values())
