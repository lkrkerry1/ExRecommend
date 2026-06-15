"""Crawl pipeline: orchestrate favorites scraping and storage."""

from collections.abc import Callable

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import (
    get_or_create_tag,
    init_db,
    link_gallery_tag,
    upsert_gallery,
)
from .client import ExClient
from .parser import (
    get_next_page_url,
    parse_favorites_page,
    parse_gallery_detail,
)


class CrawlPipeline:
    """Pipeline that scrapes ExHentai favorites and persists to DB."""

    def __init__(
        self,
        client: ExClient,
        session: Session,
    ):
        self._client = client
        self._session = session

    def crawl_favorites(
        self,
        max_pages: int | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> int:
        """Crawl all favorite galleries using #unext links.

        ExHentai does not use ?page=N for favorites pagination.
        Instead each page carries a seek/token in <a id="unext">.

        Args:
            max_pages: Max favorite listing pages to crawl.
            progress_callback: Optional fn(page, total) for progress.

        Returns:
            Total number of galleries crawled.
        """
        if not self._client._config.get("cookies"):
            raise RuntimeError(
                "No cookies configured. "
                "Please set ExHentai cookies in config or WebUI."
            )

        init_db()
        total_galleries = 0
        page_count = 0

        next_url: str | None = "https://exhentai.org/favorites.php"

        while next_url is not None:
            if max_pages is not None and page_count >= max_pages:
                break
            page_count += 1

            logger.info(f"Fetching favorites page {page_count}: {next_url}")
            try:
                resp = self._client.get(next_url)
            except Exception as exc:
                logger.error(f"Failed to fetch page {page_count}: {exc}")
                break

            if "No hits found" in resp.text or "No hits" in resp.text:
                logger.info(f"No more favorites on page {page_count}, done.")
                break

            galleries = parse_favorites_page(resp.text)
            if not galleries:
                logger.info(f"No gallery links on page {page_count}, done.")
                break

            logger.info(f"Page {page_count}: found {len(galleries)} galleries")

            for idx, (gid, token, url) in enumerate(galleries):
                try:
                    detail = self._crawl_gallery(url)
                    if detail:
                        total_galleries += 1
                    if progress_callback:
                        progress_callback(idx + 1, len(galleries))
                except Exception as exc:
                    logger.error(f"Error crawling gallery {url}: {exc}")

            self._session.commit()

            # Follow #unext for next page
            next_url = get_next_page_url(resp.text)
            if next_url is None:
                logger.info("No #unext link found, crawl finished.")

        logger.info(f"Crawl complete: {total_galleries} galleries total")
        return total_galleries

    def _crawl_gallery(self, url: str) -> dict | None:
        """Fetch and parse a single gallery, then store to DB."""
        try:
            resp = self._client.get(url)
        except Exception as exc:
            logger.warning(f"Failed to fetch {url}: {exc}")
            return None

        detail = parse_gallery_detail(resp.text, url)
        if not detail:
            logger.warning(f"Failed to parse gallery: {url}")
            return None

        self._store_gallery(detail)
        return detail

    def _store_gallery(self, detail: dict) -> None:
        """Persist a parsed gallery detail into SQLite."""
        gallery = upsert_gallery(
            self._session,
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
        )

        for name, namespace, vote in detail.get("tags", []):
            tag = get_or_create_tag(
                self._session, name=name, namespace=namespace
            )
            link_gallery_tag(
                self._session,
                gallery=gallery,
                tag=tag,
                vote=vote,
            )
