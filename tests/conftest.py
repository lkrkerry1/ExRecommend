"""Shared test fixtures: in-memory DB, sample galleries with tags."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.storage.models import Base, GalleryItem, Tag
from src.storage.database import link_gallery_tag


@pytest.fixture
def engine():
    """In-memory SQLite engine with all tables created."""
    eng = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(eng)
    return eng


@pytest.fixture
def session(engine):
    """Per-test DB session (rolled back after each test)."""
    factory = sessionmaker(bind=engine)
    sess = factory()
    yield sess
    sess.rollback()
    sess.close()


# ------------------------------------------------------------
# Sample data fixtures
# ------------------------------------------------------------


def _add_gallery(
    session: Session,
    gid: int,
    token: str,
    title: str,
    tags: list[tuple[str, str, int]],
    category: str = "Doujinshi",
) -> GalleryItem:
    """Helper: create a gallery with tags, return the ORM object."""
    from src.storage.database import get_or_create_tag

    gallery = GalleryItem(
        gid=gid,
        token=token,
        title=title,
        url=f"https://exhentai.org/g/{gid}/{token}/",
        category=category,
    )
    session.add(gallery)
    session.flush()
    for name, namespace, vote in tags:
        tag = get_or_create_tag(session, name=name, namespace=namespace)
        link_gallery_tag(session, gallery=gallery, tag=tag, vote=vote)
    session.flush()
    return gallery


@pytest.fixture
def sample_galleries(session) -> list[GalleryItem]:
    """4 galleries with overlapping tags for testing algorithms.

    Tag layout:
      G1 (artist: a1, parody: p1, female: f1, language: jp)    vote +1 on a1
      G2 (artist: a1, parody: p2, female: f2, language: jp)    vote +1 on a1
      G3 (artist: a2, parody: p1, female: f1, language: en)    vote -1 on a2
      G4 (artist: a3, female:  f3, language: jp)                no votes
    """
    g1 = _add_gallery(
        session, 100, "aaa111",
        "Gallery One", [
            ("artist_one", "artist", 1),
            ("parody_one", "parody", 0),
            ("female_tag", "female", 0),
            ("japanese", "language", 0),
        ], "Doujinshi",
    )
    g2 = _add_gallery(
        session, 200, "bbb222",
        "Gallery Two", [
            ("artist_one", "artist", 1),
            ("parody_two", "parody", 0),
            ("female_two", "female", 0),
            ("japanese", "language", 0),
        ], "Manga",
    )
    g3 = _add_gallery(
        session, 300, "ccc333",
        "Gallery Three", [
            ("artist_two", "artist", -1),
            ("parody_one", "parody", 0),
            ("female_tag", "female", 0),
            ("english", "language", 0),
        ], "Doujinshi",
    )
    g4 = _add_gallery(
        session, 400, "ddd444",
        "Gallery Four", [
            ("artist_three", "artist", 0),
            ("female_three", "female", 0),
            ("japanese", "language", 0),
        ], "Doujinshi",
    )
    session.commit()
    return [g1, g2, g3, g4]
