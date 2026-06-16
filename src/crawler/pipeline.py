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
from .api import ExApi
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
        self._api = ExApi(client)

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
        cookies = self._client._config.get("cookies", {})
        if not cookies:
            raise RuntimeError(
                "No cookies configured. "
                "Please set ExHentai cookies in config or WebUI."
            )
        if not cookies.get("ipb_member_id") or not cookies.get(
            "ipb_pass_hash"
        ):
            raise RuntimeError(
                "ipb_member_id and ipb_pass_hash are required. "
                "Set them in the Config page."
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
                self._diagnose_empty_page(resp)
                break

            logger.info(f"Page {page_count}: found {len(galleries)} galleries")

            page_added = self._crawl_galleries_batch(
                galleries, progress_callback
            )
            total_galleries += page_added

            self._session.commit()

            # Follow #unext for next page
            next_url = get_next_page_url(resp.text)
            if next_url is None:
                logger.info("No #unext link found, crawl finished.")

        logger.info(f"Crawl complete: {total_galleries} galleries total")
        return total_galleries

    def _crawl_galleries_batch(
        self,
        gallery_data: list[tuple[int, str, str]],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> int:
        """Fetch gallery metadata via api.php in batches of 25.

        Falls back to individual HTML scraping if the API call fails.

        Args:
            gallery_data: List of (gid, token, url) tuples.
            progress_callback: Optional fn(current, total) for progress.

        Returns:
            Number of galleries successfully stored.
        """
        pairs = [(gid, token) for gid, token, _url in gallery_data]
        url_map = {(gid, token): url for gid, token, url in gallery_data}

        try:
            items = self._api.fetch_metadata(pairs)
        except Exception as exc:
            logger.warning(
                f"API batch failed, falling back to per-gallery HTML: {exc}"
            )
            return self._crawl_galleries_fallback(
                gallery_data, progress_callback
            )

        if not items:
            logger.warning(
                "API returned no metadata, falling back to per-gallery HTML"
            )
            return self._crawl_galleries_fallback(
                gallery_data, progress_callback
            )

        stored = 0
        total = len(items)
        for idx, item in enumerate(items):
            gid = item.get("gid", 0)
            token = item.get("token", "")
            url = url_map.get((gid, token), "")
            if not url:
                # Build URL from gid/token if not in map
                url = f"https://exhentai.org/g/{gid}/{token}/"

            detail = ExApi.convert_to_detail(item, url)
            if not detail:
                if progress_callback:
                    progress_callback(idx + 1, total)
                continue

            self._store_gallery(detail)
            stored += 1
            if progress_callback:
                progress_callback(idx + 1, total)

        return stored

    def _crawl_galleries_fallback(
        self,
        gallery_data: list[tuple[int, str, str]],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> int:
        """Fallback: crawl galleries one by one via HTML."""
        stored = 0
        total = len(gallery_data)
        for idx, (_gid, _token, url) in enumerate(gallery_data):
            try:
                detail = self._crawl_gallery(url)
                if detail:
                    stored += 1
                if progress_callback:
                    progress_callback(idx + 1, total)
            except Exception as exc:
                logger.error(f"Error crawling gallery {url}: {exc}")
        return stored

    @staticmethod
    def _diagnose_empty_page(resp) -> None:
        """Log diagnostic info when a favorites page has no gallery links."""
        from .client import ExClient

        text_lower = resp.text.lower()
        if ExClient.is_auth_error(resp):
            logger.error(
                "ExHentai returned a blank/auth-error page — "
                "cookies may be invalid or expired. "
                "Re-enter cookies (ipb_member_id, ipb_pass_hash) "
                "in the Config page."
            )
        elif "login" in text_lower or "username" in text_lower:
            logger.error(
                "Favorites page appears to be a login form — "
                "cookies may be expired. Re-enter cookies in Config page."
            )
        elif "cloudflare" in text_lower or "attention required" in text_lower:
            logger.error(
                "Favorites page blocked by Cloudflare challenge. "
                "Try accessing ExHentai in a browser first to pass the check."
            )
        elif "your ip" in text_lower or "banned" in text_lower:
            logger.error(
                "IP may be temporarily banned from ExHentai. "
                "Wait a few minutes and try again."
            )
        else:
            from bs4 import BeautifulSoup

            text_len = len(resp.text)
            content_type = resp.headers.get("content-type", "N/A")
            soup = BeautifulSoup(resp.text, "lxml")
            all_links = soup.select("a[href]")
            gallery_links = [
                a for a in all_links
                if "/g/" in str(a.get("href", ""))
            ]
            raw_preview = repr(resp.text[:300])
            snippet = resp.text[:2000].replace("\n", " ")
            logger.error(
                f"No gallery links found on favorites page. "
                f"HTTP {resp.status_code}, "
                f"content-length: {text_len}, "
                f"content-type: {content_type}, "
                f"total <a> tags: {len(all_links)}, "
                f"links with /g/: {len(gallery_links)}, "
                f"title: {soup.title.string if soup.title else 'N/A'}, "
                f"raw[:300]: {raw_preview}, "
                f"page preview: {snippet}"
            )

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
