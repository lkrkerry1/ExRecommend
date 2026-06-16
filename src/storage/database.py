"""Database session management and CRUD operations."""

from datetime import datetime
from pathlib import Path

from loguru import logger
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from .models import Base, GalleryItem, Tag, gallery_tag_table

DB_PATH: str = "data/exrecommend.db"


def get_engine() -> Engine:
    """Create and return SQLAlchemy engine."""
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)
    return engine


def init_db() -> None:
    """Initialize database, creating all tables and migrating as needed."""
    engine = get_engine()
    Base.metadata.create_all(engine)

    # Migration: add seed_url column to existing databases
    _migrate_add_column(engine, "gallery_item", "seed_url", "VARCHAR(512)")

    logger.info(f"Database initialized at {DB_PATH}")


def _migrate_add_column(
    engine: Engine, table: str, column: str, col_type: str
) -> None:
    """Add a column to an existing table if it doesn't already exist."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return
    existing = {c["name"] for c in inspector.get_columns(table)}
    if column not in existing:
        with engine.connect() as conn:
            conn.execute(
                text(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}")
            )
            conn.commit()
        logger.info(f"Migrated: added {column} to {table}")


def get_session() -> Session:
    """Return a new database session."""
    engine = get_engine()
    factory = sessionmaker(bind=engine)
    return factory()


def get_or_create_tag(
    session: Session, name: str, namespace: str = "other"
) -> Tag:
    """Retrieve an existing Tag or create a new one."""
    stmt = select(Tag).where(Tag.name == name)
    tag = session.execute(stmt).scalar_one_or_none()
    if tag is None:
        tag = Tag(name=name, namespace=namespace)
        session.add(tag)
        session.flush()
    return tag


def upsert_gallery(
    session: Session,
    gid: int,
    token: str,
    title: str,
    url: str,
    category: str | None = None,
    thumbnail_url: str | None = None,
    posted_date: datetime | None = None,
    favorited_at: datetime | None = None,
    rating: float | None = None,
    favcount: int | None = None,
    filecount: int | None = None,
    filesize: str | None = None,
    uploader: str | None = None,
    language: str | None = None,
    seed_url: str | None = None,
) -> GalleryItem:
    """Insert or update a gallery item (matched by url)."""
    stmt = select(GalleryItem).where(GalleryItem.url == url)
    gallery = session.execute(stmt).scalar_one_or_none()
    if gallery is None:
        gallery = GalleryItem(
            gid=gid,
            token=token,
            title=title,
            url=url,
            category=category,
            thumbnail_url=thumbnail_url,
            posted_date=posted_date,
            favorited_at=favorited_at,
            rating=rating,
            favcount=favcount,
            filecount=filecount,
            filesize=filesize,
            uploader=uploader,
            language=language,
            seed_url=seed_url,
        )
        session.add(gallery)
        session.flush()
    else:
        gallery.gid = gid
        gallery.token = token
        gallery.title = title
        gallery.category = category
        if thumbnail_url:
            gallery.thumbnail_url = thumbnail_url
        if posted_date:
            gallery.posted_date = posted_date
        if favorited_at:
            gallery.favorited_at = favorited_at
        if rating is not None:
            gallery.rating = rating
        if favcount is not None:
            gallery.favcount = favcount
        if filecount is not None:
            gallery.filecount = filecount
        if filesize is not None:
            gallery.filesize = filesize
        if uploader is not None:
            gallery.uploader = uploader
        if language is not None:
            gallery.language = language
        if seed_url is not None:
            gallery.seed_url = seed_url
        session.flush()
    return gallery


def link_gallery_tag(
    session: Session, gallery: GalleryItem, tag: Tag, vote: int = 0
) -> None:
    """Associate a gallery with a tag (insert-or-ignore)."""
    # Check if link exists
    stmt = select(gallery_tag_table).where(
        (gallery_tag_table.c.gallery_id == gallery.id)
        & (gallery_tag_table.c.tag_id == tag.id)
    )
    existing = session.execute(stmt).first()
    if existing is None:
        session.execute(
            gallery_tag_table.insert().values(
                gallery_id=gallery.id,
                tag_id=tag.id,
                vote=vote,
            )
        )
        session.flush()


def get_all_galleries(session: Session) -> list[GalleryItem]:
    """Retrieve all gallery items with tags eager-loaded."""
    stmt = select(GalleryItem).order_by(GalleryItem.gid.desc())
    return list(session.execute(stmt).scalars().all())


def get_gallery_count(session: Session) -> int:
    """Return total count of gallery items."""
    count = session.query(GalleryItem).count()
    return count


def count_all_galleries(session: Session) -> int:
    """Return total count of gallery items."""
    return session.query(GalleryItem).count()


def get_gallery_by_id(session: Session, gallery_id: int) -> GalleryItem | None:
    """Get a single gallery by its internal id."""
    stmt = select(GalleryItem).where(GalleryItem.id == gallery_id)
    return session.execute(stmt).scalar_one_or_none()


def store_gallery_detail(
    session: Session,
    detail: dict,
    seed_url: str | None = None,
) -> GalleryItem:
    """Persist a parsed gallery detail dict into the database.

    detail keys: gid, token, title, url, category, thumbnail_url,
    posted_date, favorited_at, rating, favcount, filecount, filesize,
    uploader, language, tags (list of (name, namespace, vote) tuples)

    seed_url: optional source URL where this gallery was discovered.
    """
    gallery = upsert_gallery(
        session,
        gid=detail["gid"],
        token=detail["token"],
        title=detail["title"],
        url=detail["url"],
        category=detail.get("category"),
        thumbnail_url=detail.get("thumbnail_url"),
        posted_date=detail.get("posted_date"),
        favorited_at=detail.get("favorited_at"),
        rating=detail.get("rating"),
        favcount=detail.get("favcount"),
        filecount=detail.get("filecount"),
        filesize=detail.get("filesize"),
        uploader=detail.get("uploader"),
        language=detail.get("language"),
        seed_url=seed_url,
    )

    for name, namespace, vote in detail.get("tags", []):
        tag = get_or_create_tag(
            session, name=name, namespace=namespace
        )
        link_gallery_tag(
            session,
            gallery=gallery,
            tag=tag,
            vote=vote,
        )
    return gallery


def get_known_gids(session: Session) -> set[int]:
    """Return the set of all gallery GIDs already in the database."""
    rows = session.query(GalleryItem.gid).all()
    return {row[0] for row in rows}
