"""Crawl pipeline: orchestrate favorites scraping and storage."""

from typing import Optional

from loguru import logger
from sqlalchemy.orm import Session

from ..storage.database import (
    get_or_create_tag,
    init_db,
    link_gallery_tag,
    upsert_gallery,
)
from .client import ExClient
from .parser import parse_favorites_page, parse_gallery_detail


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
        max_pages: Optional[int] = None,
        progress_callback: Optional[callable] = None,
    ) -> int:
        """Crawl all favorite galleries.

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

        for page in range(0, 100000):
            if max_pages is not None and page >= max_pages:
                break

            page_path = f"/favorites.php?page={page}"
            logger.info(f"Fetching favorites page {page}")
            try:
                resp = self._client.get_page(page_path)
            except Exception as exc:
                logger.error(
                    f"Failed to fetch page {page}: {exc}"
                )
                break

            if "No hits found" in resp.text or "No hits" in resp.text:
                logger.info(
                    f"No more favorites on page {page}, done."
                )
                break

            galleries = parse_favorites_page(resp.text)
            if not galleries:
                logger.info(
                    f"No gallery links on page {page}, done."
                )
                break

            logger.info(
                f"Page {page}: found {len(galleries)} galleries"
            )

            for idx, (gid, token, url) in enumerate(galleries):
                try:
                    detail = self._crawl_gallery(url)
                    if detail:
                        total_galleries += 1
                    if progress_callback:
                        progress_callback(
                            idx + 1, len(galleries)
                        )
                except Exception as exc:
                    logger.error(
                        f"Error crawling gallery {url}: {exc}"
                    )

            self._session.commit()

        logger.info(
            f"Crawl complete: {total_galleries} galleries total"
        )
        return total_galleries

    def _crawl_gallery(self, url: str) -> Optional[dict]:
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