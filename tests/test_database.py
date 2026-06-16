"""Tests for database CRUD and helpers (database.py)."""

import pytest

from src.storage.database import (
    get_all_galleries,
    get_gallery_by_id,
    get_known_gids,
    get_or_create_tag,
    init_db,
    link_gallery_tag,
    store_gallery_detail,
    upsert_gallery,
)
from src.storage.models import GalleryItem, Tag


class TestGetOrCreateTag:
    def test_creates_new_tag(self, session):
        tag = get_or_create_tag(session, name="test_tag", namespace="artist")
        assert tag.id is not None
        assert tag.name == "test_tag"
        assert tag.namespace == "artist"

    def test_returns_existing_tag(self, session):
        tag1 = get_or_create_tag(session, name="dupe", namespace="female")
        tag2 = get_or_create_tag(session, name="dupe", namespace="female")
        assert tag1.id == tag2.id

    def test_default_namespace(self, session):
        tag = get_or_create_tag(session, name="misc")
        assert tag.namespace == "other"


class TestUpsertGallery:
    def test_inserts_new_gallery(self, session):
        g = upsert_gallery(
            session,
            gid=1, token="abc123", title="Test",
            url="https://exhentai.org/g/1/abc123/",
            category="Manga",
            seed_url="https://exhentai.org/popular",
        )
        assert g.id is not None
        assert g.gid == 1
        assert g.seed_url == "https://exhentai.org/popular"

    def test_updates_existing_gallery(self, session):
        g1 = upsert_gallery(
            session,
            gid=1, token="old", title="Old",
            url="https://exhentai.org/g/1/old/",
        )
        g2 = upsert_gallery(
            session,
            gid=1, token="new", title="New",
            url="https://exhentai.org/g/1/old/",
            rating=4.5, favcount=100,
            seed_url="https://exhentai.org/favorites.php",
        )
        assert g1.id == g2.id
        assert g2.title == "New"
        assert g2.token == "new"
        assert g2.rating == 4.5
        assert g2.favcount == 100
        assert g2.seed_url == "https://exhentai.org/favorites.php"

    def test_update_does_not_overwrite_with_none(self, session):
        g1 = upsert_gallery(
            session, gid=1, token="abc", title="T",
            url="https://exhentai.org/g/1/abc/",
            rating=4.0, seed_url="https://exhentai.org/popular",
        )
        g2 = upsert_gallery(
            session, gid=1, token="abc", title="T2",
            url="https://exhentai.org/g/1/abc/",
        )
        assert g2.rating == 4.0  # preserved
        assert g2.seed_url == "https://exhentai.org/popular"  # preserved


class TestStoreGalleryDetail:
    def test_persists_gallery_and_tags(self, session):
        detail = {
            "gid": 10, "token": "tok10", "title": "Detail Test",
            "url": "https://exhentai.org/g/10/tok10/",
            "category": "Doujinshi",
            "thumbnail_url": "https://example.com/thumb.jpg",
            "rating": 4.2, "favcount": 50, "filecount": 30,
            "filesize": "100 MB", "uploader": "test_artist",
            "language": "Japanese",
            "tags": [
                ("artist_a", "artist", 1),
                ("tag_x", "female", 0),
            ],
            "posted_date": None,
            "favorited_at": None,
        }
        gallery = store_gallery_detail(
            session, detail, seed_url="https://exhentai.org/favorites.php"
        )
        assert gallery.id is not None
        assert gallery.title == "Detail Test"
        assert gallery.seed_url == "https://exhentai.org/favorites.php"
        assert len(gallery.tags) == 2


class TestGetKnownGids:
    def test_returns_empty_for_empty_db(self, session):
        assert get_known_gids(session) == set()

    def test_returns_all_gids(self, sample_galleries, session):
        gids = get_known_gids(session)
        assert gids == {100, 200, 300, 400}


class TestGetAllGalleries:
    def test_eager_loads_tags(self, sample_galleries, session):
        galleries = get_all_galleries(session)
        for g in galleries:
            assert hasattr(g, "tags")
            # Tags should be loaded (no lazy loading after session close)
            _ = len(g.tags)


class TestLinkGalleryTag:
    def test_links_tag_to_gallery(self, session):
        tag = get_or_create_tag(session, name="link_test")
        gallery = upsert_gallery(
            session, gid=1, token="abc", title="T",
            url="https://exhentai.org/g/1/abc/",
        )
        link_gallery_tag(session, gallery, tag, vote=1)
        # Should not raise on duplicate
        link_gallery_tag(session, gallery, tag, vote=1)

    def test_does_not_duplicate(self, session):
        tag = get_or_create_tag(session, name="no_dupe")
        gallery = upsert_gallery(
            session, gid=1, token="abc", title="T",
            url="https://exhentai.org/g/1/abc/",
        )
        link_gallery_tag(session, gallery, tag, vote=0)
        link_gallery_tag(session, gallery, tag, vote=1)
        # Only one link should exist
        from src.storage.models import gallery_tag_table
        from sqlalchemy import select

        stmt = select(gallery_tag_table).where(
            (gallery_tag_table.c.gallery_id == gallery.id)
            & (gallery_tag_table.c.tag_id == tag.id)
        )
        rows = session.execute(stmt).all()
        assert len(rows) == 1


class TestGetGalleryById:
    def test_returns_correct_gallery(self, sample_galleries, session):
        g1 = sample_galleries[0]
        result = get_gallery_by_id(session, g1.id)
        assert result is not None
        assert result.gid == g1.gid

    def test_returns_none_for_missing(self, session):
        assert get_gallery_by_id(session, 99999) is None
