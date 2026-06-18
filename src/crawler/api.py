"""ExHentai api.php JSON interface for batch gallery metadata."""

from datetime import datetime
from typing import TYPE_CHECKING

from loguru import logger

from .client import ExClient

if TYPE_CHECKING:
    from ..storage.models import GalleryDetail

API_URL = "https://api.e-hentai.org/api.php"
BATCH_SIZE = 25


class ExApi:
    """Batch gallery metadata fetcher via api.php JSON endpoint."""

    def __init__(self, client: ExClient):
        self._client = client

    def fetch_metadata(
        self, pairs: list[tuple[int, str]]
    ) -> list[dict]:
        """Fetch gallery metadata for multiple (gid, token) pairs.

        Calls api.php with method=gdata, batching up to BATCH_SIZE.
        Returns a flat list of gmetadata dicts.
        """
        if not pairs:
            return []

        all_items: list[dict] = []

        for i in range(0, len(pairs), BATCH_SIZE):
            batch = pairs[i : i + BATCH_SIZE]
            gidlist = [[gid, token] for gid, token in batch]
            payload = {
                "method": "gdata",
                "gidlist": gidlist,
                "namespace": 1,
            }
            try:
                resp = self._client.post_json(API_URL, payload)
                data = resp.json()
                items = data.get("gmetadata", [])
                all_items.extend(items)
                logger.info(
                    f"API batch {i // BATCH_SIZE + 1}: "
                    f"fetched {len(items)}/{len(batch)} galleries"
                )
            except Exception as exc:
                logger.error(
                    f"API batch {i // BATCH_SIZE + 1} failed: {exc}"
                )
                raise

        return all_items

    def fetch_and_convert(
        self, pairs: list[tuple[int, str]]
    ) -> "list[GalleryDetail]":
        """Fetch metadata and convert to detail dicts in one call.

        Returns list of detail dicts (same format as parse_gallery_detail).
        """
        items = self.fetch_metadata(pairs)
        detail_list: list[dict] = []
        for item in items:
            gid = item.get("gid", 0)
            token = item.get("token", "")
            url = f"https://exhentai.org/g/{gid}/{token}/"
            detail = self.convert_to_detail(item, url)
            if detail:
                detail_list.append(detail)
        return detail_list

    @staticmethod
    def convert_to_detail(api_item: dict, url: str) -> "GalleryDetail | None":
        """Convert an api.php gmetadata item to the same dict format
        as parse_gallery_detail returns.

        Returns None if the item has an error field.
        """
        if "error" in api_item:
            logger.warning(f"API error for {url}: {api_item['error']}")
            return None

        gid = api_item["gid"]
        token = api_item["token"]
        title = api_item.get("title", "Unknown")
        category = api_item.get("category")
        thumbnail_url = api_item.get("thumb")

        # posted is a Unix timestamp
        posted_date = None
        posted_raw = api_item.get("posted")
        if posted_raw:
            try:
                posted_date = datetime.fromtimestamp(int(posted_raw))
            except (ValueError, TypeError, OSError):
                pass

        # rating as float
        rating = None
        rating_raw = api_item.get("rating")
        if rating_raw is not None:
            try:
                rating = float(rating_raw)
            except (ValueError, TypeError):
                pass

        # filecount
        filecount = None
        fc_raw = api_item.get("filecount")
        if fc_raw is not None:
            try:
                filecount = int(fc_raw)
            except (ValueError, TypeError):
                pass

        # filesize is bytes in API, format to human-readable
        filesize = None
        fs_raw = api_item.get("filesize")
        if fs_raw is not None:
            try:
                fs_bytes = int(fs_raw)
                if fs_bytes >= 1_073_741_824:
                    filesize = f"{fs_bytes / 1_073_741_824:.2f} GB"
                elif fs_bytes >= 1_048_576:
                    filesize = f"{fs_bytes / 1_048_576:.2f} MB"
                elif fs_bytes >= 1024:
                    filesize = f"{fs_bytes / 1024:.2f} KB"
                else:
                    filesize = f"{fs_bytes} B"
            except (ValueError, TypeError):
                pass

        uploader = api_item.get("uploader")

        # Parse tags: API returns "namespace:name" strings
        tags: list[tuple[str, str, int]] = []
        language = None
        raw_tags = api_item.get("tags", [])
        for tag_str in raw_tags:
            if ":" in tag_str:
                ns, name = tag_str.split(":", 1)
            else:
                ns = "other"
                name = tag_str
            tags.append((name, ns, 0))
            if ns == "language" and language is None:
                language = name

        return {
            "gid": gid,
            "token": token,
            "title": title,
            "category": category,
            "thumbnail_url": thumbnail_url,
            "url": url,
            "posted_date": posted_date,
            "favorited_at": None,
            "tags": tags,
            "rating": rating,
            "favcount": None,
            "filecount": filecount,
            "filesize": filesize,
            "uploader": uploader,
            "language": language,
        }
