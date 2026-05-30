"""Discover new tags based on co-occurrence within user's favorites.

Builds a tag co-occurrence graph from the user's existing favorites
and scores candidate tags that co-appear with the user's known tags
but are not yet in the user's collection.
"""

from collections import defaultdict

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import get_all_galleries
from ..storage.models import Tag

EXHENTAI_TAG_URL = "https://exhentai.org/tag/{namespace}:{name}"


def discover_tags(
    session: Session,
    top_k: int = 30,
    min_cooccur: int = 2,
) -> list[tuple[Tag, float, list[Tag]]]:
    """Recommend new tags to explore based on favorites co-occurrence.

    Args:
        session: database session.
        top_k: max number of tags to return.
        min_cooccur: minimum co-occurrence count to consider.

    Returns:
        List of (tag, score, related_tags) sorted by score descending.
    """
    galleries = get_all_galleries(session)
    if not galleries:
        logger.warning("No galleries in database")
        return []

    # --- Build user tag profile ---
    user_tag_ids: set[int] = set()
    user_tag_freq: dict[int, int] = defaultdict(int)
    # tag_id → set of gallery_ids that contain this tag
    tag_galleries: dict[int, set[int]] = defaultdict(set)

    for gallery in galleries:
        for tag in gallery.tags:
            user_tag_ids.add(tag.id)
            user_tag_freq[tag.id] += 1
            tag_galleries[tag.id].add(gallery.id)

    logger.info(
        f"User tag profile: {len(user_tag_ids)} unique tags "
        f"across {len(galleries)} galleries"
    )

    # --- Find candidate tags that co-occur with user's tags ---
    # candidate_tag_id → {related_user_tag_ids}
    # (tags that appear in the same galleries as user tags)
    candidate_cooccur: dict[int, set[int]] = defaultdict(set)

    for gallery in galleries:
        gallery_tag_ids = {tag.id for tag in gallery.tags}
        # All tags in this gallery that the user doesn't have
        candidate_ids = gallery_tag_ids - user_tag_ids
        # All tags in this gallery that the user already has
        related_ids = gallery_tag_ids & user_tag_ids
        for cid in candidate_ids:
            candidate_cooccur[cid].update(related_ids)

    if not candidate_cooccur:
        logger.info("No candidate tags found")
        return []

    # --- Score candidates ---
    # Score = sum over related user tags of:
    #   user_tag_freq(related) *
    #   |co-occur galleries| /
    #   total_galleries_for_candidate
    # This weights candidates that co-occur frequently with the user's
    # most-used tags, normalized by the candidate's total prevalence.

    scored: list[tuple[int, float, set[int]]] = []
    for candidate_id, related_user_ids in candidate_cooccur.items():
        if len(related_user_ids) < min_cooccur:
            continue
        total_occ = len(tag_galleries.get(candidate_id, set()))
        if total_occ == 0:
            continue
        score = 0.0
        for rid in related_user_ids:
            freq = user_tag_freq.get(rid, 0)
            co_occ_count = len(
                tag_galleries.get(candidate_id, set())
                & tag_galleries.get(rid, set())
            )
            score += freq * co_occ_count / total_occ
        scored.append((candidate_id, score, related_user_ids))

    scored.sort(key=lambda x: x[1], reverse=True)
    scored = scored[:top_k]

    # --- Resolve tag objects ---
    tag_map: dict[int, Tag] = {}
    for gallery in galleries:
        for tag in gallery.tags:
            tag_map[tag.id] = tag

    results: list[tuple[Tag, float, list[Tag]]] = []
    for candidate_id, score, related_ids in scored:
        candidate_tag = tag_map.get(candidate_id)
        if candidate_tag is None:
            continue
        related_tags = [tag_map[rid] for rid in related_ids if rid in tag_map]
        # Sort related tags by user frequency (most common first)
        related_tags.sort(
            key=lambda t: user_tag_freq.get(t.id, 0), reverse=True
        )
        results.append((candidate_tag, score, related_tags[:5]))

    logger.info(f"Tag discovery: {len(results)} recommendations found")
    return results
