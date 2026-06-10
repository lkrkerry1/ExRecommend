"""HTML parser for ExHentai favorites and gallery detail pages."""

import re
from datetime import datetime

from bs4 import BeautifulSoup

GALLERY_LINK_PATTERN = re.compile(r"/g/(\d+)/([a-f0-9]+)/")
TAG_PREVIEW_SELECTOR = "td.gl3c.glname > a > div:nth-child(2)"
TITLE_SELECTOR = "td.gl3c.glname > a > div.glink"


def parse_listing_tags(html: str) -> dict[int, list[str]]:
    """Extract inline preview tags from any gallery listing page.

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
    """Extract gallery titles from a listing page.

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


def parse_gallery_detail(html: str, url: str) -> dict | None:
    """Parse a gallery detail page.

    Returns dict with keys:
        gid, token, title, category, thumbnail_url,
        posted_date, favorited_at, tags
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

    # --- Posted date ---
    posted_date: datetime | None = None
    for td in soup.select("#gdd td.gdt2"):
        text = td.get_text(strip=True)
        # ExHentai date format example: 2024-12-25 14:30
        try:
            posted_date = datetime.strptime(text, "%Y-%m-%d %H:%M")
            break
        except ValueError:
            continue

    # --- Favorited time ---
    favorited_at: datetime | None = None
    for div in soup.select("#fav > div"):
        span = div.find("span")
        if span and "Favorited:" in span.get_text():
            # Text like "Favorited: 2024-12-26 10:00"
            raw = span.get_text(strip=True)
            date_str = raw.replace("Favorited:", "").strip()
            try:
                favorited_at = datetime.strptime(date_str, "%Y-%m-%d %H:%M")
            except ValueError:
                pass
            break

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
    }
