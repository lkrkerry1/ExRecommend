"""HTML parser for ExHentai favorites and gallery detail pages."""

import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

from bs4 import BeautifulSoup

if TYPE_CHECKING:
    from ..storage.models import GalleryDetail

GALLERY_LINK_PATTERN = re.compile(r"/g/(\d+)/([a-f0-9]+)/")
TAG_PREVIEW_SELECTOR = "td.gl3c.glname > a > div:nth-child(2)"
TITLE_SELECTOR = "td.gl3c.glname > a > div.glink"


def parse_listing_tags(html: str) -> dict[int, list[str]]:
    """Extract inline preview tags from favorites/popular listing page.

    Each gallery row has:
      td.gl3c.glname > a > div:nth-child(2)

    containing comma-separated tag names in a tooltip div.

    Returns dict mapping gid → [tag_name, ...].
    """
    soup = BeautifulSoup(html, "lxml")
    rows = soup.select("tr")
    result: dict[int, list[str]] = {}

    for row in rows:
        tag_divs = row.select(TAG_PREVIEW_SELECTOR)
        for div in tag_divs:
            # Tag div text is like "tag1, tag2, tag3"
            text = div.get_text(strip=True)
            if not text:
                continue
            # Find the parent <a> to extract GID
            link = div.find_parent("a")
            if link is None:
                continue
            href = str(link.get("href", ""))
            match = GALLERY_LINK_PATTERN.search(href)
            if match is None:
                continue
            gid = int(match.group(1))
            tags: list[str] = []
            for t in text.split(","):
                t = t.strip()
                if not t:
                    continue
                # Strip "namespace:" prefix (e.g. "female:big breasts")
                if ":" in t:
                    t = t.split(":", 1)[1]
                tags.append(t)
            if tags:
                result[gid] = tags

    return result


def parse_listing_titles(html: str) -> dict[int, str]:
    """Extract gallery titles from a favorites/popular listing page.

    Selector: td.gl3c.glname > a > div.glink

    Returns dict mapping gid → title.
    """
    soup = BeautifulSoup(html, "lxml")
    rows = soup.select("tr")
    result: dict[int, str] = {}

    for row in rows:
        title_divs = row.select(TITLE_SELECTOR)
        for div in title_divs:
            text = div.get_text(strip=True)
            if not text:
                continue
            link = div.find_parent("a")
            if link is None:
                continue
            href = str(link.get("href", ""))
            match = GALLERY_LINK_PATTERN.search(href)
            if match is None:
                continue
            gid = int(match.group(1))
            result[gid] = text

    return result


def parse_toplist_tags(html: str) -> dict[int, list[str]]:
    """Extract inline preview tags from a toplist page.

    exhentai toplist uses div.itd containers; e-hentai uses the
    same table layout as favorites (delegates to parse_listing_tags).

    Returns dict mapping gid → [tag_name, ...].
    """
    soup = BeautifulSoup(html, "lxml")
    result: dict[int, list[str]] = {}

    for itd in soup.select("div.itd"):
        for link in itd.select("a[href]"):
            href = str(link.get("href", ""))
            match = GALLERY_LINK_PATTERN.search(href)
            if match is None:
                continue
            gid = int(match.group(1))
            for div in link.select("div"):
                text = div.get_text(strip=True)
                if text and "," in text:
                    tags: list[str] = []
                    for t in text.split(","):
                        t = t.strip()
                        if not t:
                            continue
                        if ":" in t:
                            t = t.split(":", 1)[1]
                        tags.append(t)
                    if tags:
                        result[gid] = tags
                    break

    return result or parse_listing_tags(html)


def parse_toplist_titles(html: str) -> dict[int, str]:
    """Extract gallery titles from a toplist page.

    exhentai toplist uses div.itd with div.id3 > a; e-hentai uses
    the same table layout as favorites (delegates to parse_listing_titles).

    Returns dict mapping gid → title.
    """
    soup = BeautifulSoup(html, "lxml")
    result: dict[int, str] = {}

    for itd in soup.select("div.itd"):
        id3 = itd.select_one("div.id3")
        if id3 is None:
            continue
        link = id3.select_one("a[href]")
        if link is None:
            continue
        href = str(link.get("href", ""))
        match = GALLERY_LINK_PATTERN.search(href)
        if match is None:
            continue
        gid = int(match.group(1))
        title_text = ""
        for child in link.children:
            if isinstance(child, str):
                title_text += child.strip()
        if not title_text:
            title_text = link.get_text(strip=True)
            for div in link.select("div"):
                div_text = div.get_text(strip=True)
                if div_text and title_text.endswith(div_text):
                    title_text = title_text[: -len(div_text)].strip()
                    break
        if title_text:
            result[gid] = title_text

    return result or parse_listing_titles(html)


def parse_toplist_galleries(html: str) -> list[tuple[int, str, str]]:
    """Extract gallery links from a toplist page.

    exhentai uses div.itd containers; e-hentai uses the same table
    layout as favorites (delegates to parse_favorites_page).

    Returns list of (gid, token, url) tuples in rank order.
    """
    soup = BeautifulSoup(html, "lxml")
    galleries: list[tuple[int, str, str]] = []
    seen: set[tuple[int, str]] = set()

    for itd in soup.select("div.itd"):
        for link in itd.select("a[href]"):
            href = str(link.get("href", ""))
            match = GALLERY_LINK_PATTERN.search(href)
            if match:
                gid = int(match.group(1))
                token = match.group(2)
                key = (gid, token)
                if key not in seen:
                    seen.add(key)
                    galleries.append(
                        (gid, token, f"https://exhentai.org/g/{gid}/{token}/")
                    )

    return galleries or parse_favorites_page(html)


def get_next_page_url_toplist(html: str) -> str | None:
    """Extract 'next page' URL from a toplist page.

    e-hentai uses table.ptt with a ">" link in the last td;
    exhentai uses #unext.
    """
    soup = BeautifulSoup(html, "lxml")

    # e-hentai: table.ptt pagination (look for ">" link)
    ptt = soup.select_one("table.ptt")
    if ptt is not None:
        for td in ptt.select("td"):
            if td.get_text(strip=True) == ">":
                link = td.select_one("a[href]")
                if link:
                    href = str(link.get("href", ""))
                    if href.startswith("/"):
                        return f"https://e-hentai.org{href}"
                    return href
        return None

    # exhentai: #unext or text-based fallback
    next_link = soup.select_one("#unext")
    if next_link is None:
        for a in soup.select("a[href]"):
            if a.get_text(strip=True) in ("▶", ">", "Next", "»"):
                next_link = a
                break
    if next_link is not None:
        href = next_link.get("href")
        if href is not None:
            href = str(href)
            if href.startswith("/"):
                return f"https://e-hentai.org{href}"
            return href

    return None


def get_next_page_url(html: str) -> str | None:
    """Extract the 'next page' URL from a favorites listing.

    ExHentai uses #unext as the 'next page' link selector,
    with a seek/token-based pagination instead of ?page=N.
    """
    soup = BeautifulSoup(html, "lxml")
    next_link = soup.select_one("#unext")
    if next_link is None:
        return None
    href = next_link.get("href")
    if href is None:
        return None
    href = str(href)
    if href.startswith("/"):
        return f"https://exhentai.org{href}"
    return href


def parse_favorites_page(
    html: str,
) -> list[tuple[int, str, str]]:
    """Extract gallery links from a favorites listing page.

    Returns list of (gid, token, url) tuples.
    """
    soup = BeautifulSoup(html, "lxml")
    galleries: list[tuple[int, str, str]] = []
    seen = set()

    for link in soup.select("a[href]"):
        href = str(link.get("href", ""))
        match = GALLERY_LINK_PATTERN.search(href)
        if match:
            gid = int(match.group(1))
            token = match.group(2)
            url = f"https://exhentai.org/g/{gid}/{token}/"
            key = (gid, token)
            if key not in seen:
                seen.add(key)
                galleries.append((gid, token, url))

    return galleries


def parse_gallery_detail(html: str, url: str) -> "GalleryDetail | None":
    """Parse a gallery detail page.

    Returns dict with keys:
        gid, token, title, category, thumbnail_url,
        posted_date, favorited_at, tags, rating, favcount,
        filecount, filesize, uploader, language
    """
    soup = BeautifulSoup(html, "lxml")

    # --- Title ---
    title_tag = soup.select_one("#gn, h1")
    title = title_tag.get_text(strip=True) if title_tag else "Unknown"

    # --- Category ---
    category_tag = soup.select_one("#gdc .cs")
    category = category_tag.get_text(strip=True) if category_tag else None

    # --- Thumbnail ---
    thumb_tag = soup.select_one("#gd1 img, .gm img")
    thumbnail_url = thumb_tag.get("src") if thumb_tag else None

    # --- GID / Token ---
    match = GALLERY_LINK_PATTERN.search(url)
    if not match:
        return None
    gid = int(match.group(1))
    token = match.group(2)

    # --- GDD table: parse label/value rows ---
    gdd_data = _parse_gdd_table(soup)

    posted_date = gdd_data.get("posted")
    favorited_at = gdd_data.get("favorited_at")
    rating = gdd_data.get("rating")
    favcount = gdd_data.get("favcount")
    filecount = gdd_data.get("filecount")
    filesize = gdd_data.get("filesize")
    language = gdd_data.get("language")
    uploader = gdd_data.get("uploader")
    if uploader is None:
        uploader = _parse_uploader(soup)

    # --- Tags ---
    tags: list[tuple[str, str, int]] = []
    tag_rows = soup.select("#taglist tr")
    for row in tag_rows:
        td_ns = row.select_one("td.tc")
        td_tags = row.select("td.tc + td > div")
        if not td_ns or not td_tags:
            continue
        namespace = td_ns.get_text(strip=True).rstrip(":")
        for div in td_tags:
            name_tag = div.select_one("a")
            vote_tag = div.select_one("span.nt, i")  # vote indicator
            if name_tag:
                name = name_tag.get_text(strip=True)
                vote = 0
                if vote_tag:
                    vote_text = vote_tag.get_text(strip=True)
                    if vote_text.startswith("+"):
                        vote = 1
                    elif vote_text.startswith("-"):
                        vote = -1
                tags.append((name, namespace, vote))

    return {
        "gid": gid,
        "token": token,
        "title": title,
        "category": category,
        "thumbnail_url": thumbnail_url,
        "url": url,
        "posted_date": posted_date,
        "favorited_at": favorited_at,
        "tags": tags,
        "rating": rating,
        "favcount": favcount,
        "filecount": filecount,
        "filesize": filesize,
        "uploader": uploader,
        "language": language,
    }


def _parse_gdd_table(soup: BeautifulSoup) -> dict[str, Any]:
    """Parse the #gdd info table into a dict of typed values."""
    result: dict[str, Any] = {}

    rows = soup.select("#gdd tr")
    for row in rows:
        gdt1 = row.select_one("td.gdt1")
        gdt2 = row.select_one("td.gdt2")
        if not gdt1 or not gdt2:
            continue
        label = gdt1.get_text(strip=True).rstrip(":").lower()
        value = gdt2.get_text(strip=True)

        if label == "posted":
            try:
                result["posted"] = datetime.strptime(
                    value, "%Y-%m-%d %H:%M"
                )
            except ValueError:
                pass
        elif label == "language":
            result["language"] = value
        elif label == "file size":
            result["filesize"] = value
        elif label == "length":
            try:
                result["filecount"] = int(
                    value.replace("pages", "").strip()
                )
            except ValueError:
                pass
        elif label == "favorited":
            _parse_favorited_gdd(value, soup, result)
        elif label == "rating":
            try:
                result["rating"] = float(value)
            except ValueError:
                pass
        elif label in ("uploader", "posted by"):
            result["uploader"] = value

    return result


def _parse_favorited_gdd(
    value: str, soup: BeautifulSoup, result: dict[str, Any]
) -> None:
    """Extract favcount and fav date from the Favorited row."""
    import re as _re

    count_match = _re.search(r"(\d+)\s*times?", value)
    if count_match:
        result["favcount"] = int(count_match.group(1))

    # Try to extract favorited date from #fav div first
    fav_at = _parse_favorited_time(soup)
    if fav_at is None:
        # Fallback: try to find date in the same row
        date_match = _re.search(
            r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})", value
        )
        if date_match:
            try:
                fav_at = datetime.strptime(
                    date_match.group(1), "%Y-%m-%d %H:%M"
                )
            except ValueError:
                pass
    if fav_at is not None:
        result["favorited_at"] = fav_at


def _parse_favorited_time(soup: BeautifulSoup) -> datetime | None:
    """Extract favorited time from #fav div."""
    for div in soup.select("#fav > div"):
        span = div.find("span")
        if span and "Favorited:" in span.get_text():
            raw = span.get_text(strip=True)
            date_str = raw.replace("Favorited:", "").strip()
            try:
                return datetime.strptime(date_str, "%Y-%m-%d %H:%M")
            except ValueError:
                pass
            break
    return None


def _parse_uploader(soup: BeautifulSoup) -> str | None:
    """Extract uploader name from #gdn link."""
    gdn = soup.select_one("#gdn")
    if gdn is None:
        return None
    link = gdn.select_one("a[href]")
    if link is None:
        return None
    return link.get_text(strip=True) or None
