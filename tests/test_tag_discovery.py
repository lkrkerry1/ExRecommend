"""Tests for tag discovery (tag_discovery.py)."""

import math

import pytest

from src.recommender.tag_discovery import discover_tags


class TestDiscoverTags:
    def test_returns_tags_sorted_by_score(self, sample_galleries, session):
        results = discover_tags(session, top_k=10, min_freq=1)
        assert len(results) > 0
        scores = [score for _, score, _, _, _ in results]
        assert scores == sorted(scores, reverse=True)

    def test_score_formula(self, sample_galleries, session):
        """Score = co_occurrence_breadth × log(1 + freq).
        Breadth is total unique co-tag count, not just top-5 displayed."""
        results = discover_tags(session, top_k=50, min_freq=1)
        # Reconstruct breadth from data to verify
        from collections import defaultdict

        galleries = sample_galleries
        tag_cotags: dict[int, set[int]] = defaultdict(set)
        tag_freq: dict[int, int] = defaultdict(int)
        for g in galleries:
            tag_ids = {t.id for t in g.tags}
            for tid in tag_ids:
                tag_freq[tid] += 1
                tag_cotags[tid].update(tag_ids - {tid})

        for tag, score, _cotags, freq, _ in results:
            breadth = len(tag_cotags[tag.id])
            expected = breadth * math.log(1 + freq)
            assert score == pytest.approx(expected, rel=1e-9)

    def test_min_freq_filters(self, sample_galleries, session):
        """Tags with freq < min_freq should be excluded."""
        results_all = discover_tags(session, top_k=50, min_freq=1)
        results_filt = discover_tags(session, top_k=50, min_freq=3)
        assert len(results_filt) <= len(results_all)

    def test_top_k_limits(self, sample_galleries, session):
        results = discover_tags(session, top_k=2, min_freq=1)
        assert len(results) <= 2

    def test_no_galleries_returns_empty(self, session):
        """Empty DB returns empty list."""
        results = discover_tags(session, top_k=10, min_freq=1)
        assert results == []

    def test_co_tags_are_non_empty(self, sample_galleries, session):
        """Every result should have at least one co-tag."""
        results = discover_tags(session, top_k=10, min_freq=1)
        for tag, score, cotags, freq, _ in results:
            # Tags that appear in ≥2 galleries should have co-tags
            if freq >= 2:
                assert len(cotags) >= 1, f"{tag.name} has no co-tags"

    def test_no_duplicate_results(self, sample_galleries, session):
        results = discover_tags(session, top_k=50, min_freq=1)
        tag_ids = [tag.id for tag, _, _, _, _ in results]
        assert len(tag_ids) == len(set(tag_ids))
