"""Tag exploration recommender: rank your existing tags by discovery value.

Builds a tag co-occurrence graph from the user's favorites and scores
each tag on how many other tags it co-occurs with, weighted by frequency.
The result is a ranked list of tags worth exploring on ExHentai — clicking
a tag opens the full-site search, not just your favorites.
"""

from collections import defaultdict
from urllib.parse import quote

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import get_all_galleries
from ..storage.models import Tag

EXHENTAI_TAG_URL = "https://exhentai.org/tag/{namespace}:{name}"


def build_tag_url(namespace: str, name: str) -> str:
    """Build a URL-encoded ExHentai tag URL."""
    encoded_ns = quote(namespace or "other", safe="")
    encoded_name = quote(name, safe="")
    return f"https://exhentai.org/tag/{encoded_ns}:{encoded_name}"


def discover_tags(
    session: Session,
    top_k: int = 30,
    min_freq: int = 1,
) -> list[tuple[Tag, float, list[Tag], int]]:
    """Score every tag in your collection by exploration potential.

    Score = co_occurrence_breadth × log(1 + frequency)

    co_occurrence_breadth = unique other tags that appear alongside
    this tag across all your galleries.

    Args:
        session: database session.
        top_k: max number of tags to return.
        min_freq: minimum frequency in collection to consider.

    Returns:
        List of (tag, score, top_co_tags, frequency) sorted by score.
    """
    import math

    galleries = get_all_galleries(session)
    if not galleries:
        logger.warning("No galleries in database")
        return []

    # tag_id → set of gallery ids
    tag_galleries: dict[int, set[int]] = defaultdict(set)
    # tag_id → set of co-occurring tag ids
    tag_cotags: dict[int, set[int]] = defaultdict(set)
    # tag_id → frequency
    tag_freq: dict[int, int] = defaultdict(int)

    for gallery in galleries:
        tag_ids = {tag.id for tag in gallery.tags}
        for tid in tag_ids:
            tag_galleries[tid].add(gallery.id)
            tag_freq[tid] += 1
            # All other tags in this gallery are co-tags
            tag_cotags[tid].update(tag_ids - {tid})

    logger.info(
        f"Loaded {len(tag_freq)} unique tags across {len(galleries)} galleries"
    )

    # Score each tag
    scored: list[tuple[int, float, int]] = []
    for tid, freq in tag_freq.items():
        if freq < min_freq:
            continue
        cotags_count = len(tag_cotags.get(tid, set()))
        score = cotags_count * math.log(1 + freq)
        scored.append((tid, score, freq))

    scored.sort(key=lambda x: x[1], reverse=True)
    scored = scored[:top_k]

    # Resolve tag objects and top co-tags
    tag_map: dict[int, Tag] = {tag.id: tag for g in galleries for tag in g.tags}

    # Rank co-tags for each top tag (by co-occurrence count)
    # tid → list of (cotag_id, co_count)
    tag_cocounts: dict[int, list[tuple[int, int]]] = {}
    for tid, _, _ in scored:
        co_counts: dict[int, int] = defaultdict(int)
        for gid in tag_galleries.get(tid, set()):
            for g in galleries:
                if g.id == gid:
                    gids = {t.id for t in g.tags}
                    for ctid in gids - {tid}:
                        co_counts[ctid] += 1
                    break
        sorted_co = sorted(co_counts.items(), key=lambda x: x[1], reverse=True)
        tag_cocounts[tid] = sorted_co[:5]

    results: list[tuple[Tag, float, list[Tag], int]] = []
    for tid, score, freq in scored:
        tag = tag_map.get(tid)
        if tag is None:
            continue
        top_cotags = [
            tag_map[ctid]
            for ctid, _ in tag_cocounts.get(tid, [])
            if ctid in tag_map
        ]
        results.append((tag, score, top_cotags, freq))

    logger.info(f"Tag discovery: {len(results)} recommendations found")
    return results
