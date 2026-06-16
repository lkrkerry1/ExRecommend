"""Tag co-occurrence statistics for simple recommendation."""

from collections import defaultdict

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import get_all_galleries
from ..storage.models import GalleryItem


def build_tag_index(
    session: Session,
) -> tuple[
    dict[str, int],
    dict[int, list[int]],
    list[GalleryItem],
]:
    """Build reverse index from tag names to gallery indices.

    Returns:
        tag_to_id: mapping tag name -> internal tag id
        gallery_tag_ids: mapping gallery_db_id -> list of tag_db_ids
        galleries: list of GalleryItem objects
    """
    galleries = get_all_galleries(session)
    tag_to_id: dict[str, int] = {}
    gallery_tag_ids: dict[int, list[int]] = defaultdict(list)

    for gallery in galleries:
        for tag in gallery.tags:
            tag_name = tag.name
            if tag_name not in tag_to_id:
                tag_to_id[tag_name] = len(tag_to_id)
            gallery_tag_ids[gallery.id].append(tag_to_id[tag_name])

    logger.info(
        f"Built tag index: {len(galleries)} galleries, "
        f"{len(tag_to_id)} unique tags"
    )
    return tag_to_id, gallery_tag_ids, galleries


def jaccard_similarity(set_a: set, set_b: set) -> float:
    """Compute Jaccard similarity between two sets."""
    if not set_a or not set_b:
        return 0.0
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0


def weighted_jaccard(
    set_a: set,
    set_b: set,
    tag_weights: dict[int, float],
) -> float:
    """Weighted Jaccard using tag vote weights."""
    if not set_a or not set_b:
        return 0.0
    intersection = sum(tag_weights.get(t, 1.0) for t in (set_a & set_b))
    union = sum(tag_weights.get(t, 1.0) for t in (set_a | set_b))
    return intersection / union if union > 0 else 0.0


def recommend_by_tags(
    session: Session,
    seed_gallery_ids: list[int],
    top_k: int = 20,
    use_weighted: bool = True,
) -> list[tuple[GalleryItem, float]]:
    """Recommend galleries based on tag overlap with seed items.

    Args:
        session: database session.
        seed_gallery_ids: list of internal gallery ids as seeds.
        top_k: number of results to return.
        use_weighted: whether to use weighted Jaccard.

    Returns:
        List of (GalleryItem, score) sorted by descending score.
    """
    tag_to_id, gallery_tag_ids, all_galleries = build_tag_index(session)

    # Build seed tag set (union of all seed galleries' tags)
    seed_tag_set: set = set()
    for gid in seed_gallery_ids:
        seed_tag_set.update(gallery_tag_ids.get(gid, []))

    if not seed_tag_set:
        logger.warning("No tags found for seed galleries")
        return []

    # Build tag weight map from seed galleries' vote counts.
    # Query association table directly — Tag ORM objects don't carry vote.
    tag_weights: dict[int, float] = {}
    if use_weighted:
        from ..storage.models import gallery_tag_table

        stmt = gallery_tag_table.select().where(
            gallery_tag_table.c.gallery_id.in_(seed_gallery_ids)
        )
        vote_rows = session.execute(stmt).all()
        # vote_rows: list of (gallery_id, tag_id, vote)

        # Build tag_id DB → name map from seed galleries
        tag_id_to_name: dict[int, str] = {}
        for gallery in all_galleries:
            if gallery.id in seed_gallery_ids:
                for tag in gallery.tags:
                    tag_id_to_name[tag.id] = tag.name

        for _gallery_id, tag_db_id, vote in vote_rows:
            tag_name = tag_id_to_name.get(tag_db_id)
            if tag_name is None:
                continue
            tag_id = tag_to_id.get(tag_name)
            if tag_id is None:
                continue
            # Map vote to weight: -1→0.3, 0→1.0, 1→3.0
            weight = { -1: 0.3, 0: 1.0, 1: 3.0 }.get(vote, 1.0)
            tag_weights[tag_id] = max(
                tag_weights.get(tag_id, 0.0), weight
            )

    # Compute similarity for each gallery
    results: list[tuple[GalleryItem, float]] = []
    for gallery in all_galleries:
        if gallery.id in seed_gallery_ids:
            continue  # skip seed items themselves
        candidate_set = set(gallery_tag_ids.get(gallery.id, []))
        if use_weighted:
            score = weighted_jaccard(seed_tag_set, candidate_set, tag_weights)
        else:
            score = jaccard_similarity(seed_tag_set, candidate_set)
        if score > 0:
            results.append((gallery, score))

    # Sort by score descending, keep top_k
    results.sort(key=lambda x: x[1], reverse=True)
    return results[:top_k]
