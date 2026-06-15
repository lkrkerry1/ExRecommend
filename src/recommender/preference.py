"""User preference profiling from favorites collection.

Builds a structured UserProfile from favorited galleries and their
tags to power multi-dimensional recommendation signals.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import get_all_galleries


@dataclass
class UserProfile:
    """Aggregated user preference signals from favorites."""

    total_galleries: int = 0
    total_unique_tags: int = 0

    # Top tags by namespace, each: list of (name, count)
    top_artists: list[tuple[str, int]] = field(default_factory=list)
    top_parodies: list[tuple[str, int]] = field(default_factory=list)
    top_languages: list[tuple[str, int]] = field(default_factory=list)
    top_characters: list[tuple[str, int]] = field(default_factory=list)
    top_misc_tags: list[tuple[str, int]] = field(default_factory=list)

    # Finer-grained misc breakdown
    top_mixed: list[tuple[str, int]] = field(default_factory=list)
    top_groups: list[tuple[str, int]] = field(default_factory=list)
    top_other: list[tuple[str, int]] = field(default_factory=list)

    # Top overall tags (any namespace, by frequency)
    top_overall_tags: list[tuple[str, int]] = field(default_factory=list)

    # Category distribution: "Doujinshi" → 42, "Manga" → 15, ...
    category_dist: dict[str, int] = field(default_factory=dict)

    # Namespace distribution: "artist" → 120, "female" → 80, ...
    namespace_distribution: dict[str, int] = field(default_factory=dict)

    # Date range of favorites collection
    oldest_favorite: datetime | None = None
    newest_favorite: datetime | None = None

    @property
    def has_data(self) -> bool:
        return self.total_galleries > 0

    @property
    def top_categories(self) -> list[tuple[str, int]]:
        return sorted(
            self.category_dist.items(), key=lambda x: x[1], reverse=True
        )

    @property
    def favorite_artists(self) -> list[str]:
        return [name for name, _ in self.top_artists]

    @property
    def favorite_parodies(self) -> list[str]:
        return [name for name, _ in self.top_parodies]

    @property
    def favorite_characters(self) -> list[str]:
        return [name for name, _ in self.top_characters]

    @property
    def favorite_misc(self) -> list[str]:
        return [name for name, _ in self.top_misc_tags]


# Namespace grouping for the tagged character bucket
CHARACTER_NAMESPACES = {"character", "female", "male"}


class PreferenceAnalyzer:
    """Builds a UserProfile from the local favorites database."""

    def __init__(self, top_n: int = 10):
        self._top_n = top_n

    def build_profile(self, session: Session) -> UserProfile:
        """Analyze all galleries in DB and return a UserProfile."""
        galleries = get_all_galleries(session)
        if not galleries:
            logger.warning("No galleries found for preference analysis")
            return UserProfile()

        artist_counter: Counter[str] = Counter()
        parody_counter: Counter[str] = Counter()
        language_counter: Counter[str] = Counter()
        character_counter: Counter[str] = Counter()
        misc_counter: Counter[str] = Counter()
        mixed_counter: Counter[str] = Counter()
        group_counter: Counter[str] = Counter()
        other_counter: Counter[str] = Counter()
        overall_counter: Counter[str] = Counter()
        category_counter: Counter[str] = Counter()
        namespace_counter: Counter[str] = Counter()

        all_tag_names: set[str] = set()
        dates: list[datetime] = []

        for gallery in galleries:
            if gallery.category:
                category_counter[gallery.category] += 1
            if gallery.favorited_at:
                dates.append(gallery.favorited_at)

            for tag in gallery.tags:
                all_tag_names.add(tag.name)
                name = tag.name
                ns = (tag.namespace or "other").lower()

                overall_counter[name] += 1
                namespace_counter[ns] += 1

                if ns == "artist":
                    artist_counter[name] += 1
                elif ns == "parody":
                    parody_counter[name] += 1
                elif ns == "language":
                    language_counter[name] += 1
                elif ns in CHARACTER_NAMESPACES:
                    character_counter[name] += 1
                elif ns == "mixed":
                    mixed_counter[name] += 1
                    misc_counter[name] += 1
                elif ns == "group":
                    group_counter[name] += 1
                    misc_counter[name] += 1
                else:
                    # other, cosplayer, reclass, unknown
                    other_counter[name] += 1
                    misc_counter[name] += 1

        profile = UserProfile(
            total_galleries=len(galleries),
            total_unique_tags=len(all_tag_names),
            top_artists=artist_counter.most_common(self._top_n),
            top_parodies=parody_counter.most_common(self._top_n),
            top_languages=language_counter.most_common(self._top_n),
            top_characters=character_counter.most_common(self._top_n),
            top_misc_tags=misc_counter.most_common(self._top_n),
            top_mixed=mixed_counter.most_common(self._top_n),
            top_groups=group_counter.most_common(self._top_n),
            top_other=other_counter.most_common(self._top_n),
            top_overall_tags=overall_counter.most_common(self._top_n),
            category_dist=dict(category_counter.most_common()),
            namespace_distribution=dict(namespace_counter.most_common()),
            oldest_favorite=min(dates) if dates else None,
            newest_favorite=max(dates) if dates else None,
        )

        logger.info(
            f"UserProfile: {profile.total_galleries} galleries, "
            f"{profile.total_unique_tags} unique tags, "
            f"{len(profile.top_artists)} top artists"
        )
        return profile
