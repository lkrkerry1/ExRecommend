"""ExHentai search engine for full-site gallery discovery."""

from dataclasses import dataclass, field
from urllib.parse import quote

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import get_known_gids, store_gallery_detail
from ..storage.models import GalleryItem
from .api import ExApi
from .client import ExClient
from .parser import get_next_page_url, parse_favorites_page


@dataclass
class SearchResult:
    """Lightweight search result for display (not persisted to DB)."""

    gid: int
    token: str
    title: str = ""
    category: str | None = None
    thumbnail_url: str | None = None
    url: str = ""
    tags: list[str] = field(default_factory=list)
    matched_tag: str = ""  # which tag triggered this result


class SearchEngine:
    """Searches ExHentai by tag name and returns gallery previews.

    Can optionally persist full metadata via api.php when a DB session
    is provided.
    """

    def __init__(self, client: ExClient):
        self._client = client
        self._api = ExApi(client)

    def search_and_store(
        self,
        session: Session,
        tag_name: str,
        max_pages: int = 1,
        max_results: int = 25,
    ) -> list[GalleryItem]:
        """Search by tag, fetch full metadata via api.php, persist to DB.

        Returns the list of GalleryItem rows that were stored.
        """
        results = self.search_by_tag(
            tag_name, max_pages=max_pages, max_results=max_results
        )
        if not results:
            return []

        pairs = [(sr.gid, sr.token) for sr in results]

        # Incremental: skip already-known galleries
        known_gids = get_known_gids(session)
        new_pairs = [
            (gid, token) for gid, token in pairs if gid not in known_gids
        ]
        skipped = len(pairs) - len(new_pairs)
        if skipped:
            logger.info(
                f"Search '{tag_name}': {len(pairs)} results, "
                f"{len(new_pairs)} new, {skipped} skipped"
            )

        if not new_pairs:
            logger.info(
                f"Search '{tag_name}': all results already known"
            )
            return []

        encoded = quote(tag_name, safe="")
        seed_url = f"https://exhentai.org/?f_search={encoded}"

        logger.info(
            f"Fetching full metadata for {len(new_pairs)} "
            f"new search results..."
        )
        try:
            detail_list = self._api.fetch_and_convert(new_pairs)
        except Exception as exc:
            logger.error(f"API batch failed for search '{tag_name}': {exc}")
            return []

        galleries: list[GalleryItem] = []
        for detail in detail_list:
            gallery = store_gallery_detail(
                session, detail, seed_url=seed_url
            )
            galleries.append(gallery)

        session.commit()
        logger.info(
            f"Search '{tag_name}': stored {len(galleries)} galleries"
        )
        return galleries

    def search_by_tag(
        self,
        tag_name: str,
        max_pages: int = 1,
        max_results: int = 25,
    ) -> list[SearchResult]:
        """Search ExHentai for galleries matching a tag.

        Args:
            tag_name: tag name to search (e.g. "stockings").
            max_pages: max search result pages to fetch.
            max_results: cap on total results returned.

        Returns:
            List of SearchResult with basic gallery info.
        """
        encoded = quote(tag_name, safe="")
        next_url: str | None = f"https://exhentai.org/?f_search={encoded}"

        results: list[SearchResult] = []
        seen: set[int] = set()

        for page in range(max_pages):
            if len(results) >= max_results or next_url is None:
                break

            logger.info(f"Search page {page + 1} for '{tag_name}': {next_url}")
            try:
                resp = self._client.get(next_url)
            except Exception as exc:
                logger.error(
                    f"Search failed for '{tag_name}' page {page}: {exc}"
                )
                break

            # Parse gallery links from the listing
            galleries = parse_favorites_page(resp.text)
            if not galleries:
                logger.info(f"No results on page {page + 1}")
                break

            for gid, token, url in galleries:
                if gid in seen:
                    continue
                seen.add(gid)
                results.append(
                    SearchResult(
                        gid=gid,
                        token=token,
                        url=url,
                        matched_tag=tag_name,
                    )
                )
                if len(results) >= max_results:
                    break

            next_url = get_next_page_url(resp.text)

        logger.info(
            f"Search '{tag_name}': {len(results)} results "
            f"(max_pages={max_pages}, max_results={max_results})"
        )
        return results

    def search_multi_tag(
        self,
        tag_names: list[str],
        max_pages_per_tag: int = 1,
        max_total_results: int = 50,
    ) -> list[SearchResult]:
        """Search multiple tags and deduplicate, sorted by match count.

        Galleries matching more tags rank higher.
        """
        all_results: dict[int, SearchResult] = {}
        match_counts: dict[int, int] = {}

        for tag_name in tag_names:
            tag_results = self.search_by_tag(
                tag_name,
                max_pages=max_pages_per_tag,
                max_results=max_total_results,
            )
            for sr in tag_results:
                key = sr.gid
                if key not in all_results:
                    all_results[key] = sr
                    match_counts[key] = 1
                else:
                    match_counts[key] += 1

        scored = [(all_results[gid], match_counts[gid]) for gid in all_results]
        scored.sort(key=lambda x: x[1], reverse=True)
        return [sr for sr, _ in scored[:max_total_results]]
