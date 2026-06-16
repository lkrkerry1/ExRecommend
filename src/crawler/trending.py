"""Trending/ranked gallery scraper for Popular and Toplist pages.

Collects (gid, token) pairs from listing pages, fetches full
metadata via api.php, and persists to the database.
"""

from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import get_known_gids, store_gallery_detail
from ..storage.models import GalleryItem
from .api import ExApi
from .client import ExClient
from .parser import (
    get_next_page_url,
    get_next_page_url_toplist,
    parse_favorites_page,
    parse_listing_tags,
    parse_listing_titles,
    parse_toplist_galleries,
    parse_toplist_tags,
    parse_toplist_titles,
)

POPULAR_URL = "https://exhentai.org/popular"
TOPLIST_URL = "https://e-hentai.org/toplist.php"

TOPLIST_TIMES: dict[str, str] = {
    "yesterday": "15",
    "month": "13",
    "year": "12",
    "alltime": "11",
}


@dataclass
class TrendingGallery:
    """A gallery from a trending/list page with inline tags.

    Used as a fallback when API/DB storage is not available.
    """

    gid: int
    token: str
    url: str = ""
    title: str = ""
    tags: list[str] = field(default_factory=list)
    category: str | None = None
    rank: int = 0


class TrendingScraper:
    """Scrapes Popular and Toplist pages for gallery discovery.

    Primary path: HTML listing → api.php metadata → DB persistence.
    Falls back to inline-tag extraction if no DB session is provided.
    """

    def __init__(self, client: ExClient):
        self._client = client
        self._api = ExApi(client)

    # -- Public scrape + store methods (require session) ----------

    def scrape_popular(
        self, session: Session, pages: int = 5
    ) -> list[GalleryItem]:
        """Scrape today's popular list, persist via api.php."""
        return self._scrape_and_store(
            POPULAR_URL, pages, source="popular", session=session
        )

    def scrape_toplist(
        self,
        session: Session,
        time_range: str = "yesterday",
        pages: int = 5,
    ) -> list[GalleryItem]:
        """Scrape toplist for a time range, persist via api.php."""
        tl = TOPLIST_TIMES.get(time_range, "1")
        url = f"{TOPLIST_URL}?tl={tl}"
        return self._scrape_and_store(
            url,
            pages,
            source=f"toplist_{time_range}",
            session=session,
        )

    def scrape_all(
        self, session: Session, pages: int = 5
    ) -> dict[str, list[GalleryItem]]:
        """Scrape all sources and persist to DB."""
        results: dict[str, list[GalleryItem]] = {}
        results["popular"] = self.scrape_popular(session, pages)
        for name in TOPLIST_TIMES:
            results[f"toplist_{name}"] = self.scrape_toplist(
                session, name, pages
            )
        return results

    # -- Lightweight scrape (no DB, inline tags only) -------------

    def scrape_popular_light(self, pages: int = 5) -> list[TrendingGallery]:
        """Scrape popular without DB persistence (inline tags only)."""
        return self._scrape_list_light(POPULAR_URL, pages, source="popular")

    def scrape_toplist_light(
        self, time_range: str = "yesterday", pages: int = 5
    ) -> list[TrendingGallery]:
        """Scrape toplist without DB persistence (inline tags only)."""
        tl = TOPLIST_TIMES.get(time_range, "1")
        url = f"{TOPLIST_URL}?tl={tl}"
        return self._scrape_list_light(
            url, pages, source=f"toplist_{time_range}"
        )

    # -- Internal -------------------------------------------------

    def _scrape_and_store(
        self,
        base_url: str,
        pages: int,
        source: str,
        session: Session,
    ) -> list[GalleryItem]:
        """Collect pairs from listing, fetch via api.php, persist.

        1. Scrape listing pages for (gid, token) pairs.
        2. Batch-fetch full metadata via api.php.
        3. Persist to DB with seed_url.
        """
        is_toplist = "toplist" in source
        pairs = self._collect_pairs(base_url, pages, is_toplist)

        if not pairs:
            logger.warning(f"No galleries found for {source}")
            return []

        # Incremental: skip already-known galleries
        known_gids = get_known_gids(session)
        new_pairs = [
            (gid, token) for gid, token in pairs if gid not in known_gids
        ]
        skipped = len(pairs) - len(new_pairs)
        if skipped:
            logger.info(
                f"{source}: {len(pairs)} pairs collected, "
                f"{len(new_pairs)} new, {skipped} skipped"
            )

        if not new_pairs:
            logger.info(f"{source}: all galleries already known, nothing to do")
            return []

        pairs = new_pairs

        logger.info(
            f"{source}: fetching metadata for {len(pairs)} "
            f"new galleries via api.php..."
        )

        try:
            detail_list = self._api.fetch_and_convert(pairs)
        except Exception as exc:
            logger.error(
                f"API batch failed for {source}: {exc}. "
                f"Falling back to inline tags only (no DB storage)."
            )
            return []

        if not detail_list:
            logger.warning(f"API returned no metadata for {source}")
            return []

        galleries: list[GalleryItem] = []
        for detail in detail_list:
            gallery = store_gallery_detail(
                session, detail, seed_url=base_url
            )
            galleries.append(gallery)

        session.commit()
        logger.info(
            f"{source}: stored {len(galleries)} galleries with full tags"
        )
        return galleries

    def _collect_pairs(
        self, base_url: str, pages: int, is_toplist: bool
    ) -> list[tuple[int, str]]:
        """Scrape listing pages and return deduplicated (gid, token) pairs."""
        pairs: list[tuple[int, str]] = []
        seen: set[tuple[int, str]] = set()
        next_url: str | None = base_url

        for page_i in range(pages):
            if next_url is None:
                break

            logger.info(f"Collecting pairs page {page_i + 1}: {next_url}")
            try:
                resp = self._client.get(next_url)
            except Exception as exc:
                logger.error(f"Failed to fetch page {page_i}: {exc}")
                break

            if is_toplist:
                galleries = parse_toplist_galleries(resp.text)
                next_url = get_next_page_url_toplist(resp.text)
            else:
                galleries = parse_favorites_page(resp.text)
                next_url = get_next_page_url(resp.text)

            for gid, token, _url in galleries:
                key = (gid, token)
                if key not in seen:
                    seen.add(key)
                    pairs.append(key)

        return pairs

    def _scrape_list_light(
        self, base_url: str, pages: int, source: str
    ) -> list[TrendingGallery]:
        """Lightweight scrape with inline tags only (no API, no DB).

        Used as a fallback when no DB session is available.
        """
        results: list[TrendingGallery] = []
        seen: set[int] = set()
        next_url: str | None = base_url
        is_toplist = "toplist" in source

        for page_i in range(pages):
            if next_url is None:
                break

            logger.info(f"Scraping {source} page {page_i + 1}: {next_url}")
            try:
                resp = self._client.get(next_url)
            except Exception as exc:
                logger.error(f"Failed to fetch {source} page {page_i}: {exc}")
                break

            if is_toplist:
                galleries = parse_toplist_galleries(resp.text)
                inline_tags = parse_toplist_tags(resp.text)
                inline_titles = parse_toplist_titles(resp.text)
                next_url = get_next_page_url_toplist(resp.text)
            else:
                galleries = parse_favorites_page(resp.text)
                inline_tags = parse_listing_tags(resp.text)
                inline_titles = parse_listing_titles(resp.text)
                next_url = get_next_page_url(resp.text)

            for gid, token, url in galleries:
                if gid in seen:
                    continue
                seen.add(gid)
                results.append(
                    TrendingGallery(
                        gid=gid,
                        token=token,
                        url=url,
                        title=inline_titles.get(gid, ""),
                        tags=inline_tags.get(gid, []),
                        rank=len(results) + 1,
                    )
                )

        logger.info(
            f"Scraped {source}: {len(results)} galleries "
            f"({len([r for r in results if r.tags])} with tags)"
        )
        return results
