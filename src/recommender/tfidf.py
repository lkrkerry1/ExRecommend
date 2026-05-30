"""TF-IDF based tag similarity recommendation."""

import numpy as np
from loguru import logger
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy.orm import Session

from ..storage.database import get_all_galleries, get_gallery_by_id
from ..storage.models import GalleryItem


def _build_tag_documents(
    galleries: list[GalleryItem],
) -> tuple[list[int], list[str], dict[int, int]]:
    """Convert gallery tags into text documents for TF-IDF.

    Returns:
        gallery_ids: ordered list of gallery db ids.
        documents: list of space-separated tag strings.
        id_to_index: mapping gallery_db_id -> index in list.
    """
    gallery_ids: list[int] = []
    documents: list[str] = []
    id_to_index: dict[int, int] = {}

    for gallery in galleries:
        tag_names = [tag.name for tag in gallery.tags]
        if not tag_names:
            continue
        gallery_ids.append(gallery.id)
        documents.append(" ".join(tag_names))
        id_to_index[gallery.id] = len(gallery_ids) - 1

    return gallery_ids, documents, id_to_index


def recommend_tfidf(
    session: Session,
    seed_gallery_ids: list[int],
    top_k: int = 20,
) -> list[tuple[GalleryItem, float]]:
    """Recommend galleries using TF-IDF cosine similarity on tags.

    Args:
        session: database session.
        seed_gallery_ids: list of internal gallery ids as seeds.
        top_k: max results to return.

    Returns:
        List of (GalleryItem, score) sorted by descending score.
    """
    all_galleries = get_all_galleries(session)
    gallery_ids, documents, id_to_index = _build_tag_documents(all_galleries)

    if not documents:
        logger.warning("No documents for TF-IDF")
        return []

    vectorizer = TfidfVectorizer(
        lowercase=True,
        token_pattern=r"[^\s]+",
    )
    tfidf_matrix = vectorizer.fit_transform(documents)

    seed_indices = [
        id_to_index[gid] for gid in seed_gallery_ids if gid in id_to_index
    ]

    if not seed_indices:
        logger.warning("No seed galleries found in TF-IDF index")
        return []

    seed_mean = tfidf_matrix[seed_indices].mean(axis=0)  # type: ignore[union-attr]
    seed_vector = np.asarray(seed_mean)

    sim_scores = cosine_similarity(seed_vector, tfidf_matrix).flatten()

    seed_id_set = set(seed_gallery_ids)
    results: list[tuple[GalleryItem, float]] = []

    for idx, score in enumerate(sim_scores):
        gid = gallery_ids[idx]
        if gid in seed_id_set:
            continue
        if score <= 0:
            continue
        gallery = get_gallery_by_id(session, gid)
        if gallery:
            results.append((gallery, float(score)))

    results.sort(key=lambda x: x[1], reverse=True)
    return results[:top_k]
