"""TF-IDF based tag similarity recommendation.

Supports optional global IDF weighting via TagIndex
for better tag discrimination.
"""

import numpy as np
from loguru import logger
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy.orm import Session

from ..storage.database import get_all_galleries
from ..storage.models import GalleryItem


def recommend_tfidf(
    session: Session,
    seed_gallery_ids: list[int],
    top_k: int = 20,
    tag_index=None,
    idf_alpha: float = 0.5,
) -> list[tuple[GalleryItem, float]]:
    """Recommend galleries using TF-IDF cosine similarity on tags.

    When tag_index is provided, mixes in global IDF:
        IDF_hybrid = alpha × IDF_local + (1 - alpha) × IDF_global

    Args:
        session: database session.
        seed_gallery_ids: list of internal gallery ids as seeds.
        top_k: max results to return.
        tag_index: optional TagIndex for global IDF.
        idf_alpha: weight of local IDF (0=all global, 1=all local).

    Returns:
        List of (GalleryItem, score) sorted by descending score.
    """
    all_galleries = get_all_galleries(session)
    gallery_ids, documents, id_to_index = _build_documents(all_galleries)

    # Cache gallery objects by DB id to avoid per-result queries
    gallery_by_id = {g.id: g for g in all_galleries}

    if not documents:
        logger.warning("No documents for TF-IDF")
        return []

    seed_indices = [
        id_to_index[gid] for gid in seed_gallery_ids if gid in id_to_index
    ]
    if not seed_indices:
        logger.warning("No seed galleries found in TF-IDF index")
        return []

    # Build vocabulary and TF matrix
    vocab, tf_matrix = _compute_tf(documents)
    n_docs = len(documents)

    # Compute IDF
    if tag_index is not None:
        idf_vec = _compute_hybrid_idf(
            vocab, tf_matrix, n_docs, tag_index, idf_alpha
        )
    else:
        idf_vec = _compute_local_idf(vocab, tf_matrix, n_docs)

    # TF-IDF matrix
    tfidf_matrix = tf_matrix * idf_vec

    # Seed vector (mean of seed gallerys TF-IDF)
    seed_vector = tfidf_matrix[seed_indices].mean(axis=0)
    seed_vector_2d = np.asarray(seed_vector).reshape(1, -1)

    sim_scores = cosine_similarity(seed_vector_2d, tfidf_matrix).flatten()

    seed_id_set = set(seed_gallery_ids)
    results: list[tuple[GalleryItem, float]] = []

    for idx, score in enumerate(sim_scores):
        gid = gallery_ids[idx]
        if gid in seed_id_set:
            continue
        if score <= 0.0:
            continue
        gallery = gallery_by_id.get(gid)
        if gallery:
            results.append((gallery, float(score)))

    results.sort(key=lambda x: x[1], reverse=True)
    logger.info(f"TF-IDF: {len(results)} recommendations (top_k={top_k})")
    return results[:top_k]


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------


def _build_documents(
    galleries: list[GalleryItem],
) -> tuple[list[int], list[str], dict[int, int]]:
    """Convert gallery tags into tokenised documents.

    Returns:
        gallery_ids, documents, id_to_index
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


def _compute_tf(
    documents: list[str],
) -> tuple[list[str], np.ndarray]:
    """Build vocabulary and compute raw term-frequency matrix.

    Returns (vocabulary: list of token strings, tf_matrix: [docs × vocab]).
    """
    vocab_set: dict[str, int] = {}
    for doc in documents:
        for token in doc.split():
            token_l = token.lower()
            if token_l not in vocab_set:
                vocab_set[token_l] = len(vocab_set)

    vocab = [""] * len(vocab_set)
    for token, idx in vocab_set.items():
        vocab[idx] = token

    tf_matrix = np.zeros((len(documents), len(vocab)), dtype=np.float64)
    for i, doc in enumerate(documents):
        for token in doc.split():
            j = vocab_set[token.lower()]
            tf_matrix[i, j] += 1.0

    return vocab, tf_matrix


def _compute_local_idf(
    vocab: list[str],
    tf_matrix: np.ndarray,
    n_docs: int,
    smooth: float = 1.0,
) -> np.ndarray:
    """Standard local IDF: log((N + 1) / (df + 1))."""
    df = (tf_matrix > 0).sum(axis=0)
    idf = np.log((n_docs + smooth) / (df + smooth)) + 1.0
    return idf


def _compute_hybrid_idf(
    vocab: list[str],
    tf_matrix: np.ndarray,
    n_docs: int,
    tag_index,
    idf_alpha: float,
    smooth: float = 1.0,
) -> np.ndarray:
    """Mix local IDF with global IDF from tag catalog.

    IDF_hybrid = alpha * IDF_local + (1 - alpha) * IDF_global
    """
    local_idf = _compute_local_idf(vocab, tf_matrix, n_docs, smooth)

    # Get global IDF for each term in vocabulary
    vocab_names = list(vocab)
    global_idf_map = tag_index.compute_idf_map(vocab_names)

    global_idf = np.zeros(len(vocab), dtype=np.float64)
    for i, token in enumerate(vocab):
        gidf = global_idf_map.get(token, 1.0)
        # Cap extreme values
        global_idf[i] = min(gidf, 10.0)

    # Normalise global IDF to same scale as local
    if global_idf.max() > 0:
        global_idf = global_idf / global_idf.max() * local_idf.max()

    hybrid = idf_alpha * local_idf + (1.0 - idf_alpha) * global_idf
    return hybrid
