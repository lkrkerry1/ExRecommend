"""Tag catalog loader and alias-based semantic matcher.

Loads the pre-scraped tag_catalog.json and provides:
- alias resolution (canonical name ↔ aliases)
- semantic tag discovery via shared alias chains
- global IDF weighting from per-tag search counts
"""

import math
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

from loguru import logger

from ..crawler.taggroup_scraper import (
    CATALOG_PATH,
    TagCatalog,
    TagEntry,
    load_catalog,
)

EXHENTAI_TAG_URL = "https://exhentai.org/tag/{namespace}:{name}"


def build_tag_url(namespace: str, name: str) -> str:
    """Build a URL-encoded ExHentai tag URL."""
    encoded_ns = quote(namespace or "other", safe="")
    encoded_name = quote(name, safe="")
    return f"https://exhentai.org/tag/{encoded_ns}:{encoded_name}"


class TagIndex:
    """In-memory index over the full tag catalog for fast lookups."""

    def __init__(self, catalog: TagCatalog):
        self._catalog = catalog
        # name → TagEntry
        self._name_index: dict[str, TagEntry] = {}
        # alias → list[TagEntry]
        self._alias_index: dict[str, list[TagEntry]] = defaultdict(list)
        self._resolve_cache: dict[str, TagEntry | None] = {}
        self._resolve_cache_max = 2048
        self._build_index()

    def _build_index(self) -> None:
        for tag in self._catalog.tags:
            key = tag.name.lower()
            self._name_index[key] = tag
            for alias in tag.aliases:
                self._alias_index[alias.lower()].append(tag)
        logger.info(
            f"TagIndex built: {len(self._name_index)} names, "
            f"{len(self._alias_index)} alias keys"
        )

    def resolve(self, name: str) -> TagEntry | None:
        """Resolve a tag name (or alias) to its canonical TagEntry."""
        key = name.lower()
        if key in self._resolve_cache:
            return self._resolve_cache[key]
        tag = self._name_index.get(key)
        if tag is not None:
            self._resolve_cache[key] = tag
            return tag
        # Try alias
        entries = self._alias_index.get(key, [])
        result = entries[0] if entries else None
        self._resolve_cache[key] = result
        if len(self._resolve_cache) > self._resolve_cache_max:
            self._resolve_cache.pop(next(iter(self._resolve_cache)))
        return result

    def get_aliases(self, name: str) -> list[str]:
        """Get all aliases for a tag name."""
        tag = self.resolve(name)
        return tag.aliases if tag else []

    def get_namespace(self, name: str) -> str | None:
        """Get the namespace (taggroup) for a tag name."""
        tag = self.resolve(name)
        return tag.namespace if tag else None

    def get_global_count(self, name: str) -> int | None:
        """Get the global search result count for a tag."""
        tag = self.resolve(name)
        return tag.global_count if tag else None

    def find_related_by_alias(
        self, name: str, top_k: int = 5
    ) -> list[tuple[str, float]]:
        """Find tags related through shared aliases.

        If tag A has alias X, and tag B also has alias X,
        then A and B are semantically related.
        """
        tag = self.resolve(name)
        if tag is None:
            return []

        related: dict[str, float] = {}
        my_aliases = {a.lower() for a in tag.aliases}

        for alias in my_aliases:
            hits = self._alias_index.get(alias, [])
            for other in hits:
                if other.name.lower() == tag.name.lower():
                    continue
                related[other.name] = related.get(other.name, 0.0) + 1.0

        sorted_rel = sorted(related.items(), key=lambda x: x[1], reverse=True)
        return sorted_rel[:top_k]

    def find_related_in_namespace(
        self, name: str, top_k: int = 5
    ) -> list[tuple[str, str]]:
        """Find tags in the same namespace that are related via aliases.

        Returns list of (related_name, method) where method is
        'alias_chain' or 'substring'.
        """
        tag = self.resolve(name)
        if tag is None:
            return []

        results: dict[str, str] = {}
        ns = tag.namespace
        name_lower = tag.name.lower()

        # Method 1: alias chain (most reliable)
        my_aliases = {a.lower() for a in tag.aliases}
        for alias in my_aliases:
            for other in self._alias_index.get(alias, []):
                if other.namespace != ns:
                    continue
                if other.name.lower() == name_lower:
                    continue
                if other.name not in results:
                    results[other.name] = "alias_chain"

        # Method 2: substring match (same namespace)
        tokens = name_lower.split()
        for entry in self._catalog.tags:
            if entry.namespace != ns:
                continue
            other = entry.name.lower()
            if other == name_lower:
                continue
            if other in results:
                continue
            for token in tokens:
                if len(token) <= 2:
                    continue
                if token in other:
                    results[other] = "substring"
                    break

        # Sort: alias_chain first, then substring
        sorted_rel = sorted(results.items(), key=lambda x: x[1])
        return sorted_rel[:top_k]

    def compute_idf_map(
        self, user_tag_names: list[str], smooth: int = 1
    ) -> dict[str, float]:
        """Compute IDF weights for a set of user tags.

        IDF(tag) = log((total_global_counted + smooth) /
                        (global_count(tag) + smooth))

        Tags without global_count fall back to 1.0 (neutral).
        """
        counts: list[int] = []
        for t in self._catalog.tags:
            if t.global_count is not None and t.global_count > 0:
                counts.append(t.global_count)

        if not counts:
            # Fallback: use total catalog size
            total = len(self._catalog.tags)
        else:
            # Geometric mean of all known counts as "total universe"
            log_sum = sum(math.log(c) for c in counts)
            total = math.exp(log_sum / len(counts))

        idf_map: dict[str, float] = {}
        for name in user_tag_names:
            gc = self.get_global_count(name)
            if gc is None or gc <= 0:
                idf_map[name] = 1.0
            else:
                idf_map[name] = math.log((total + smooth) / (gc + smooth))
        return idf_map


def load_tag_index(path: Path | None = None) -> TagIndex | None:
    """Load the tag catalog and build an index. Returns None if no data."""
    catalog = load_catalog(path or CATALOG_PATH)
    if catalog is None:
        logger.warning("No tag catalog found. Run taggroup_scraper first.")
        return None
    return TagIndex(catalog)
