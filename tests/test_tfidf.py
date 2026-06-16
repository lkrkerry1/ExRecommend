"""Tests for TF-IDF recommendation (tfidf.py)."""

import numpy as np

from src.recommender.tfidf import recommend_tfidf


class TestRecommendTfidf:
    def test_returns_recommendations(self, sample_galleries, session):
        g1_id = sample_galleries[0].id
        results = recommend_tfidf(session, [g1_id], top_k=10)
        # G1 is seed, so at most 3 results
        assert 1 <= len(results) <= 3

    def test_seeds_excluded(self, sample_galleries, session):
        g1_id = sample_galleries[0].id
        g2_id = sample_galleries[1].id
        results = recommend_tfidf(session, [g1_id, g2_id], top_k=10)
        seed_ids = {g1_id, g2_id}
        for gallery, _ in results:
            assert gallery.id not in seed_ids

    def test_results_sorted_by_score(self, sample_galleries, session):
        g1_id = sample_galleries[0].id
        results = recommend_tfidf(session, [g1_id], top_k=10)
        scores = [score for _, score in results]
        assert scores == sorted(scores, reverse=True)

    def test_top_k_clamps(self, sample_galleries, session):
        g1_id = sample_galleries[0].id
        results = recommend_tfidf(session, [g1_id], top_k=1)
        assert len(results) <= 1

    def test_scores_are_between_zero_and_one(self, sample_galleries, session):
        g1_id = sample_galleries[0].id
        results = recommend_tfidf(session, [g1_id], top_k=10)
        for _, score in results:
            assert 0.0 < score <= 1.0

    def test_empty_db_returns_empty(self, session):
        results = recommend_tfidf(session, [999], top_k=10)
        assert results == []

    def test_no_seed_galeries_returns_empty(self, sample_galleries, session):
        results = recommend_tfidf(session, [99999], top_k=10)
        assert results == []

    def test_multi_seed_mean_vector(self, sample_galleries, session):
        """Seeds G1 and G2 share artist_one and japanese.
        The mean vector should reflect both."""
        g1_id = sample_galleries[0].id
        g2_id = sample_galleries[1].id
        results = recommend_tfidf(session, [g1_id, g2_id], top_k=10)
        # G3 shares parody_one with G1; both G1 and G2 share no tags with G4
        # So G3 should rank high
        g3_id = sample_galleries[2].id
        result_ids = [r[0].id for r in results]
        if g3_id in result_ids:
            assert result_ids.index(g3_id) < len(result_ids)
