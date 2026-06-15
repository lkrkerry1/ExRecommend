"""Trending/ranked gallery scraper for Popular and Toplist pages.

Extracts inline preview tags from listing rows instead of
visiting each gallery detail page.
"""

from dataclasses import dataclass, field

from loguru import logger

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
TOPLIST_URL = "https://exhentai.org/toplist.php"

# Valid toplist time ranges
TOPLIST_TIMES: dict[str, str] = {
    "yesterday": "1",
    "month": "2",
    "year": "3",
    "alltime": "4",
}


@dataclass
class TrendingGallery:
    """A gallery from a trending/list page with inline tags."""

    gid: int
    token: str
    url: str = ""
    title: str = ""
    tags: list[str] = field(default_factory=list)
    category: str | None = None
    rank: int = 0


class TrendingScraper:
    """Scrapes Popular and Toplist pages for gallery discovery."""

    def __init__(self, client: ExClient):
        self._client = client

    def scrape_popular(self, pages: int = 5) -> list[TrendingGallery]:
        """Scrape today's popular list."""
        return self._scrape_list(POPULAR_URL, pages, source="popular")

    def scrape_toplist(
        self, time_range: str = "yesterday", pages: int = 5
    ) -> list[TrendingGallery]:
        """Scrape toplist for a time range.

        time_range: 'yesterday' | 'month' | 'year' | 'alltime'
        """
        tl = TOPLIST_TIMES.get(time_range, "1")
        url = f"{TOPLIST_URL}?tl={tl}"
        return self._scrape_list(url, pages, source=f"toplist_{time_range}")

    def scrape_all(self, pages: int = 5) -> dict[str, list[TrendingGallery]]:
        """Scrape all sources."""
        results: dict[str, list[TrendingGallery]] = {}
        results["popular"] = self.scrape_popular(pages)
        for name in TOPLIST_TIMES:
            results[f"toplist_{name}"] = self.scrape_toplist(name, pages)
        return results

    def _scrape_list(
        self, base_url: str, pages: int, source: str
    ) -> list[TrendingGallery]:
        """Generic scrape for any listing page.

        Each response page contains ~25 gallery rows with
        inline tag previews.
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
