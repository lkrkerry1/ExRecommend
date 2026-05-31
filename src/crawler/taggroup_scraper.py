"""Scrape tag metadata from repo.e-hentai.org/tools/taggroup and
optionally fetch per-tag global result counts from exhentai search.

Usage:
    uv run python -m src.crawler.taggroup_scraper
    # or programmatically:
    from src.crawler.taggroup_scraper import scrape_tag_catalog
"""

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote

from bs4 import BeautifulSoup
from loguru import logger

from .client import ExClient

TAGGROUP_BASE = "https://repo.e-hentai.org/tools/taggroup"
SEARCH_BASE = "https://exhentai.org"
CATALOG_PATH = Path("data/tag_catalog.json")
GLOBAL_COUNT_RE = re.compile(r"Found\s+([\d,]+)\s+results\.")

# Mapping from taggroup show number to human-readable namespace name
# Derived from the actual page navigation links
NAMESPACE_MAP: dict[str, str] = {
    "1": "reclass",
    "2": "language",
    "3": "parody",
    "4": "character",
    "5": "group",
    "6": "artist",
    "7": "male",
    "8": "female",
    "9": "mixed",
    "10": "cosplayer",
    "11": "other",
    "12": "location",
}

# Known tag name prefixes to strip from catalog entries
TAG_PREFIX_MAP: dict[str, str] = {
    "reclass": "reclass",
    "language": "language",
    "parody": "parody",
    "character": "character",
    "group": "group",
    "artist": "artist",
    "male": "male",
    "female": "female",
    "mixed": "mixed",
    "cosplayer": "cosplayer",
    "other": "other",
    "location": "location",
}


@dataclass
class TagEntry:
    """A single tag with its aliases and optional global count."""

    name: str
    namespace: str  # taggroup name, e.g. "language"
    aliases: list[str] = field(default_factory=list)
    global_count: int | None = None


@dataclass
class TagCatalog:
    """Container for the full tag metadata."""

    groups: list[dict] = field(default_factory=list)
    tags: list[TagEntry] = field(default_factory=list)

    @property
    def tag_count(self) -> int:
        return len(self.tags)

    def name_to_aliases(self) -> dict[str, list[str]]:
        return {t.name: t.aliases for t in self.tags}

    def alias_to_names(self) -> dict[str, list[str]]:
        idx: dict[str, list[str]] = {}
        for t in self.tags:
            for alias in t.aliases:
                idx.setdefault(alias, []).append(t.name)
        return idx

    def to_dict(self) -> dict:
        return {
            "groups": self.groups,
            "tags": [asdict(t) for t in self.tags],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TagCatalog":
        tags = [TagEntry(**t) for t in data.get("tags", [])]
        return cls(groups=data.get("groups", []), tags=tags)


# ------------------------------------------------------------------
# Scraper helpers
# ------------------------------------------------------------------


def _parse_taggroup_page(html: str) -> list[tuple[str, str, list[str]]]:
    """Parse a single taggroup page.

    Returns list of (name, namespace, aliases).
    """
    soup = BeautifulSoup(html, "lxml")
    results: list[tuple[str, str, list[str]]] = []

    rows = soup.select("body > table > tr")
    for row in rows:
        cells = row.select("td")
        if len(cells) < 2:
            continue

        # Second td: tag name (link) per user selector
        name_link = cells[1].select_one("a") if len(cells) > 1 else None
        if name_link is None:
            # Fallback: search all cells for an <a>
            for cell in cells:
                name_link = cell.select_one("a")
                if name_link:
                    break
        if name_link is None:
            continue
        name = name_link.get_text(strip=True)

        # First td: namespace (numeric ID, map to readable name)
        raw_ns = cells[0].get_text(strip=True)
        namespace = NAMESPACE_MAP.get(raw_ns, raw_ns)

        # Clean tag name: strip known prefix like "reclass:"
        clean_name = _strip_tag_prefix(name)

        # Remaining cells: aliases (also clean)
        aliases: list[str] = []
        for cell in cells[2:]:
            text = cell.get_text(strip=True)
            if text:
                aliases.append(_strip_tag_prefix(text))

        results.append((clean_name, namespace, aliases))

    return results


def _strip_tag_prefix(text: str) -> str:
    """Strip known namespace prefix like 'reclass:' from a tag name."""
    for prefix in TAG_PREFIX_MAP:
        if text.lower().startswith(prefix.lower() + ":"):
            return text[len(prefix) + 1 :]
    return text


def _parse_search_count(html: str) -> int | None:
    """Extract the global result count from a search page."""
    soup = BeautifulSoup(html, "lxml")
    para = soup.select_one("div.searchtext > p")
    if para is None:
        return None
    text = para.get_text(strip=True)
    match = GLOBAL_COUNT_RE.search(text)
    if match is None:
        return None
    return int(match.group(1).replace(",", ""))


# ------------------------------------------------------------------
# Main scraper
# ------------------------------------------------------------------


def scrape_tag_catalog(
    client: ExClient,
    fetch_counts: bool = False,
    max_count_tags: int | None = None,
) -> TagCatalog:
    """Scrape all taggroups and optionally per-tag global counts.

    Args:
        client: authenticated ExClient.
        fetch_counts: whether to query each tag's global search count.
        max_count_tags: limit per-tag count fetches (None = all).

    Returns:
        TagCatalog with all parsed data.
    """
    catalog = TagCatalog()

    # --- Phase 1: fetch taggroups ---
    existing_tags: set[str] = set()
    for show in range(13):
        url = f"{TAGGROUP_BASE}?show={show}"
        logger.info(f"Fetching taggroup {show}: {url}")
        try:
            resp = client.get(url)
        except Exception as exc:
            logger.error(f"Failed to fetch taggroup {show}: {exc}")
            break

        items = _parse_taggroup_page(resp.text)
        group_name = f"group_{show}"
        namespace_set: set[str] = set()
        for name, namespace, aliases in items:
            if name.lower() in existing_tags:
                continue
            existing_tags.add(name.lower())
            namespace_set.add(namespace)
            catalog.tags.append(
                TagEntry(name=name, namespace=namespace, aliases=aliases)
            )
        catalog.groups.append(
            {
                "id": show,
                "name": group_name,
                "namespaces": sorted(namespace_set),
                "tag_count": len(items),
            }
        )
        logger.info(
            f"  parsed {len(items)} tags, total unique: {catalog.tag_count}"
        )

    # --- Save intermediate ---
    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _save_catalog(catalog)
    logger.info(
        f"Tag catalog saved to {CATALOG_PATH} ({catalog.tag_count} tags)"
    )

    # --- Phase 2: fetch per-tag global counts ---
    if fetch_counts:
        tags_to_count = catalog.tags
        if max_count_tags:
            tags_to_count = tags_to_count[:max_count_tags]

        total = len(tags_to_count)
        for i, tag in enumerate(tags_to_count):
            encoded = quote(f"{tag.namespace}:{tag.name}", safe="")
            search_url = f"{SEARCH_BASE}/?f_search={encoded}"
            try:
                resp = client.get(search_url)
                count = _parse_search_count(resp.text)
                tag.global_count = count
                if (i + 1) % 50 == 0:
                    logger.info(f"  count progress {i + 1}/{total}")
            except Exception as exc:
                logger.warning(f"  failed count for {tag.name}: {exc}")

        _save_catalog(catalog)
        logger.info(f"Tag catalog with counts saved ({catalog.tag_count} tags)")

    return catalog


def _save_catalog(catalog: TagCatalog) -> None:
    with open(CATALOG_PATH, "w", encoding="utf-8") as f:
        json.dump(catalog.to_dict(), f, ensure_ascii=False, indent=2)


def sync_user_tag_counts(
    client: ExClient,
    user_tag_names: list[str],
    user_tag_namespaces: list[str] | None = None,
    catalog_path: Path | None = None,
) -> tuple[int, int]:
    """Fetch global counts for user tags, adding missing ones to catalog.

    Args:
        client: authenticated ExClient.
        user_tag_names: list of tag names from user favorites.
        user_tag_namespaces: optional list of namespaces (same order).
        catalog_path: path to existing tag_catalog.json.

    Returns:
        (counts_synced, new_tags_added) tuple.
    """
    catalog = load_catalog(catalog_path)
    if catalog is None:
        logger.error("No tag catalog found. Run stage 1 first.")
        return 0, 0

    ns_list = user_tag_namespaces or ["unknown"] * len(user_tag_names)
    if len(ns_list) != len(user_tag_names):
        ns_list = ["unknown"] * len(user_tag_names)

    name_to_entry = {t.name.lower(): t for t in catalog.tags}
    pending: list[TagEntry] = []
    new_count = 0

    for name, ns in zip(user_tag_names, ns_list):
        entry = name_to_entry.get(name.lower())
        if entry is None:
            # Not in catalog — add it
            entry = TagEntry(
                name=name,
                namespace=ns or "unknown",
                aliases=[],
            )
            catalog.tags.append(entry)
            name_to_entry[name.lower()] = entry
            new_count += 1

        if entry.global_count is None:
            pending.append(entry)

    if new_count > 0:
        logger.info(f"Added {new_count} new tags to catalog")

    if not pending:
        logger.info("All user tags already have global counts.")
        return 0, new_count

    total = len(pending)
    logger.info(
        f"Fetching counts for {total} user tags "
        f"(out of {catalog.tag_count} catalog tags)"
    )

    success = 0
    for i, tag in enumerate(pending):
        encoded = quote(f"{tag.namespace}:{tag.name}", safe="")
        search_url = f"{SEARCH_BASE}/?f_search={encoded}"
        try:
            resp = client.get(search_url)
            count = _parse_search_count(resp.text)
            tag.global_count = count
            success += 1
            if (i + 1) % 20 == 0:
                logger.info(f"  count progress {i + 1}/{total} ({success} ok)")
        except Exception as exc:
            logger.warning(f"  failed count for {tag.name}: {exc}")

    _save_catalog(catalog)
    logger.info(
        f"User tag counts synced: {success}/{total} succeeded, "
        f"{new_count} new tags added, catalog saved."
    )
    return success, new_count


def load_catalog(path: Path | None = None) -> TagCatalog | None:
    """Load a previously saved tag catalog from JSON."""
    p = path or CATALOG_PATH
    if not p.exists():
        return None
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    return TagCatalog.from_dict(data)


# ------------------------------------------------------------------
# CLI entry
# ------------------------------------------------------------------


if __name__ == "__main__":
    import sys

    fetch_counts = "--counts" in sys.argv
    client = ExClient()
    try:
        catalog = scrape_tag_catalog(client, fetch_counts=fetch_counts)
        print(f"Done. {catalog.tag_count} tags in catalog.")
    finally:
        client.close()
