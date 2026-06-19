"""SQLAlchemy ORM models for ExRecommend."""

from datetime import UTC, datetime
from typing import TypedDict

from sqlalchemy import Column, ForeignKey, Integer, String, Table
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
)


class GalleryDetail(TypedDict, total=False):
    """Parsed gallery detail dict shared by parser, API, and database."""

    gid: int
    token: str
    title: str
    url: str
    category: str | None
    thumbnail_url: str | None
    posted_date: datetime | None
    favorited_at: datetime | None
    tags: list[tuple[str, str, int]]
    rating: float | None
    favcount: int | None
    filecount: int | None
    filesize: str | None
    uploader: str | None
    language: str | None


class Base(DeclarativeBase):
    pass


# Association table: gallery <-> tag (many-to-many)
gallery_tag_table = Table(
    "gallery_tag",
    Base.metadata,
    Column(
        "gallery_id",
        Integer,
        ForeignKey("gallery_item.id"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        Integer,
        ForeignKey("tag.id"),
        primary_key=True,
    ),
    Column("vote", Integer, default=0),
)


class GalleryItem(Base):
    __tablename__ = "gallery_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    gid: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    token: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(
        String(512), nullable=True
    )
    url: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    seed_url: Mapped[str | None] = mapped_column(
        String(512), nullable=True
    )
    posted_date: Mapped[datetime | None] = mapped_column(nullable=True)
    favorited_at: Mapped[datetime | None] = mapped_column(nullable=True)
    crawled_at: Mapped[datetime] = mapped_column(
        default=lambda: datetime.now(UTC).replace(tzinfo=None)
    )

    # --- Community / quality metadata (added in v2) ---
    rating: Mapped[float | None] = mapped_column(nullable=True)
    favcount: Mapped[int | None] = mapped_column(nullable=True)
    filecount: Mapped[int | None] = mapped_column(nullable=True)
    filesize: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    uploader: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    language: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )

    tags: Mapped[list["Tag"]] = relationship(
        "Tag",
        secondary=gallery_tag_table,
        back_populates="galleries",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<GalleryItem {self.gid}/{self.token}: {self.title}>"


class Tag(Base):
    __tablename__ = "tag"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False, unique=True)
    namespace: Mapped[str] = mapped_column(
        String(64), nullable=False, default="other"
    )

    galleries: Mapped[list["GalleryItem"]] = relationship(
        "GalleryItem",
        secondary=gallery_tag_table,
        back_populates="tags",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Tag {self.namespace}:{self.name}>"
