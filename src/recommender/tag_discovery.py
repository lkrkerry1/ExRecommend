"""Tag exploration recommender with optional global alias discovery.

Combines:
- local co-occurrence scoring (existing)
- alias-chain semantic tag suggestions (new, requires TagIndex)
"""

import math
from collections import defaultdict

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import get_all_galleries
from ..storage.models import Tag


def discover_tags(
    session: Session,
    top_k: int = 30,
    min_freq: int = 1,
    tag_index=None,
    alias_top_k: int = 3,
) -> list[tuple[Tag, float, list[Tag], int, list[str]]]:
    """Score every tag in your collection by exploration potential.

    When tag_index is provided, also discovers semantically related
    global tags via alias chains.

    Score = co_occurrence_breadth × log(1 + frequency)

    Args:
        session: database session.
        top_k: max number of tags to return.
        min_freq: minimum frequency in collection to consider.
        tag_index: optional TagIndex for global alias suggestions.
        alias_top_k: max global tag suggestions per result.

    Returns:
        List of (tag, score, top_co_tags, frequency, suggested_global_tags)
        sorted by score descending.
    """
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
            tag_cotags[tid].update(tag_ids - {tid})

    logger.info(
        f"Loaded {len(tag_freq)} unique tags across {len(galleries)} galleries"
    )

    # Resolve tag objects
    tag_map: dict[int, Tag] = {tag.id: tag for g in galleries for tag in g.tags}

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

    # Rank co-tags for each top tag (by co-occurrence count)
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

    # Build results
    results: list[tuple[Tag, float, list[Tag], int, list[str]]] = []
    for tid, score, freq in scored:
        tag = tag_map.get(tid)
        if tag is None:
            continue
        top_cotags = [
            tag_map[ctid]
            for ctid, _ in tag_cocounts.get(tid, [])
            if ctid in tag_map
        ]

        # Global alias suggestions
        suggested: list[str] = []
        if tag_index is not None:
            related = tag_index.find_related_in_namespace(
                tag.name, top_k=alias_top_k
            )
            suggested = [name for name, _ in related]

        results.append((tag, score, top_cotags, freq, suggested))

    logger.info(f"Tag discovery: {len(results)} recommendations found")
    return results
