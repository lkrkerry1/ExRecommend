"""Tests for Jaccard recommendation (tag_stats.py)."""

import pytest

from src.recommender.tag_stats import (
    build_tag_index,
    jaccard_similarity,
    recommend_by_tags,
    weighted_jaccard,
)


class TestJaccardSimilarity:
    def test_identical_sets(self):
        assert jaccard_similarity({1, 2, 3}, {1, 2, 3}) == 1.0

    def test_disjoint_sets(self):
        assert jaccard_similarity({1, 2}, {3, 4}) == 0.0

    def test_partial_overlap(self):
        assert jaccard_similarity({1, 2, 3}, {2, 3, 4}) == 2 / 4

    def test_empty_input(self):
        assert jaccard_similarity(set(), {1}) == 0.0
        assert jaccard_similarity({1}, set()) == 0.0
        assert jaccard_similarity(set(), set()) == 0.0


class TestWeightedJaccard:
    def test_uniform_weights_equals_standard(self):
        """With all weights = 1.0, weighted == standard Jaccard."""
        set_a = {1, 2, 3}
        set_b = {2, 3, 4}
        weights = {1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0}
        std = jaccard_similarity(set_a, set_b)
        wtd = weighted_jaccard(set_a, set_b, weights)
        assert std == wtd

    def test_high_weight_on_intersection(self):
        """Boosting intersection tags increases weighted score."""
        set_a = {1, 2, 3}
        set_b = {1, 4, 5}
        # Only tag 1 is in intersection
        weights = {1: 10.0, 2: 1.0, 3: 1.0, 4: 1.0, 5: 1.0}
        wtd = weighted_jaccard(set_a, set_b, weights)
        # intersection = 10, union = 10+1+1+1+1 = 14
        assert wtd == 10.0 / 14.0

    def test_low_weight_on_intersection(self):
        """Punishing intersection tags decreases weighted score."""
        set_a = {1, 2, 3}
        set_b = {1, 4, 5}
        weights = {1: 0.1, 2: 1.0, 3: 1.0, 4: 1.0, 5: 1.0}
        wtd = weighted_jaccard(set_a, set_b, weights)
        # intersection = 0.1, union = 0.1+1+1+1+1 = 4.1
        assert wtd == pytest.approx(0.1 / 4.1)

    def test_empty_sets(self):
        assert weighted_jaccard(set(), {1}, {1: 5.0}) == 0.0
        assert weighted_jaccard({1}, set(), {1: 5.0}) == 0.0

    def test_missing_weight_defaults_to_one(self):
        """Tags without explicit weight use default 1.0."""
        set_a = {1, 2}
        set_b = {1, 3}
        weights = {1: 3.0}  # tag 2 and 3 missing
        wtd = weighted_jaccard(set_a, set_b, weights)
        # intersection: tag 1 = 3.0
        # union: tag 1 (3.0) + tag 2 (1.0 default) + tag 3 (1.0 default) = 5.0
        assert wtd == 3.0 / 5.0


class TestBuildTagIndex:
    def test_index_structure(self, sample_galleries, session):
        tag_to_id, gallery_tag_ids, galleries = build_tag_index(session)
        assert len(galleries) == 4
        assert len(tag_to_id) >= 6  # at least 6 unique tags
        # Every gallery should have tag ids
        for g in galleries:
            assert len(gallery_tag_ids[g.id]) >= 2

    def test_tag_ids_are_contiguous(self, sample_galleries, session):
        tag_to_id, _, _ = build_tag_index(session)
        ids = sorted(tag_to_id.values())
        assert ids[0] == 0
        assert ids[-1] == len(ids) - 1  # contiguous from 0


class TestRecommendByTags:
    def test_recommends_correct_count(self, sample_galleries, session):
        """Using G1 as seed should return up to 3 other galleries."""
        g1_id = sample_galleries[0].id
        results = recommend_by_tags(
            session, [g1_id], top_k=10, use_weighted=False
        )
        # G1 excluded, so max 3 results
        assert 1 <= len(results) <= 3

    def test_top_result_has_highest_overlap(self, sample_galleries, session):
        """G1 shares 2 tags with G3 (parody_one, female_tag)
        and 2 tags with G2 (artist_one, japanese).
        G1 shares 1 tag with G4 (japanese).
        So G2 and G3 should score higher than G4."""
        g1_id = sample_galleries[0].id
        results = recommend_by_tags(
            session, [g1_id], top_k=10, use_weighted=False
        )
        g4 = sample_galleries[3]
        scores = {r[0].id: r[1] for r in results}
        # G4 has lowest similarity to G1 (only japanese)
        if g4.id in scores:
            assert scores[g4.id] == min(scores.values())

    def test_weighted_uses_votes(self, sample_galleries, session):
        """G1 and G2 share artist_one (voted +1).
        With weighted Jaccard, the shared artist_one tag should
        influence the score differently than without weighting."""
        g1_id = sample_galleries[0].id
        unweighted = recommend_by_tags(
            session, [g1_id], top_k=10, use_weighted=False
        )
        weighted = recommend_by_tags(
            session, [g1_id], top_k=10, use_weighted=True
        )
        # Different scoring should produce different rankings
        unweighted_ids = [r[0].id for r in unweighted]
        weighted_ids = [r[0].id for r in weighted]
        # They might produce same ordering with this simple data,
        # but scores should differ
        unweighted_scores = {r[0].id: r[1] for r in unweighted}
        weighted_scores = {r[0].id: r[1] for r in weighted}
        for gid in unweighted_scores:
            if gid in weighted_scores:
                # Scores should differ with real vote data
                assert (
                    unweighted_scores[gid] != weighted_scores[gid]
                )

    def test_no_seed_tags_returns_empty(self, sample_galleries, session):
        """Gallery with no tags as seed returns empty."""
        # Create a gallery with no tags
        from src.storage.models import GalleryItem

        empty = GalleryItem(
            gid=999, token="xyz", title="Empty",
            url="https://exhentai.org/g/999/xyz/",
        )
        session.add(empty)
        session.flush()
        results = recommend_by_tags(session, [empty.id])
        assert results == []

    def test_top_k_clamps_results(self, sample_galleries, session):
        g1_id = sample_galleries[0].id
        results = recommend_by_tags(
            session, [g1_id], top_k=1, use_weighted=False
        )
        assert len(results) <= 1
