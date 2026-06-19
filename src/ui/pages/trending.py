"""Streamlit page: trending/popular discovery via TF-IDF scoring."""

import streamlit as st

from ...crawler.client import ExClient
from ...crawler.trending import TrendingScraper
from ...storage.database import count_all_galleries, get_session
from ..components import init_app


def render_trending_page() -> None:
    """Render the trending exploration page."""
    st.title("🔥 Trending Discovery")
    st.markdown(
        "Scrape Popular / Toplist galleries and score them against "
        "your favourites using TF-IDF tag similarity."
    )

    init_app()
    session = get_session()

    gallery_count = count_all_galleries(session)
    if gallery_count == 0:
        st.warning("No favorites in database. Go to Crawl page first!")
        session.close()
        return

    st.caption(f"📚 Your collection: {gallery_count} galleries")

    source = st.selectbox(
        "Source",
        options=[
            "popular",
            "toplist_yesterday",
            "toplist_month",
            "toplist_year",
            "toplist_alltime",
        ],
        format_func=_format_source_name,
    )

    col1, col2 = st.columns(2)
    with col1:
        pages = st.slider(
            "Pages to scrape", 1, 10, 3, help="Each page = ~25 galleries"
        )
    with col2:
        top_k = st.slider("Results to show", 5, 50, 25)

    if st.button("🔄 Fetch & Score", type="primary"):
        # Collect user tags BEFORE scraping to avoid self-comparison
        from ...storage.database import get_all_galleries

        all_user_galleries = get_all_galleries(session)
        user_tag_set: set[str] = set()
        for ug in all_user_galleries:
            for tag in ug.tags:
                user_tag_set.add(tag.name)
        user_tags = list(user_tag_set)

        with st.spinner(
            f"Scraping {source} ({pages} pages) via api.php..."
        ):
            client = ExClient()
            try:
                scraper = TrendingScraper(client)
                if source == "popular":
                    galleries = scraper.scrape_popular(
                        session, pages=pages
                    )
                else:
                    tl_key = source.replace("toplist_", "")
                    galleries = scraper.scrape_toplist(
                        session, time_range=tl_key, pages=pages
                    )
            finally:
                client.close()

        if not galleries:
            st.info("No galleries found. Check cookies in Config page.")
            session.close()
            return

        tagged = [g for g in galleries if g.tags]
        st.success(
            f"Stored {len(galleries)} galleries "
            f"({len(tagged)} with full tags from api.php)"
        )

        if not tagged:
            st.warning("No galleries had parseable tags.")
            session.close()
            return

        # Score trending galleries with TF-IDF against user favourites

        scored = _score_trending_galleries(tagged, user_tags)

        st.subheader(f"Scored Results (top {min(top_k, len(scored))})")

        for _i, (tg, score) in enumerate(scored[:top_k]):
            gallery_url = f"https://exhentai.org/g/{tg.gid}/{tg.token}/"
            with st.container(border=True):
                col1, col2 = st.columns([3, 1])
                with col1:
                    display_title = tg.title or f"Gallery #{tg.gid}"
                    st.markdown(f"### [{display_title}]({gallery_url})")
                    tag_names = [t.name for t in tg.tags]
                    st.caption(
                        f"Score: {score:.4f} | "
                        f"Tags: {', '.join(f'`{t}`' for t in tag_names[:15])}"
                    )
                    if len(tag_names) > 15:
                        st.caption(f"... +{len(tag_names) - 15} more tags")
                with col2:
                    st.link_button(
                        "Open Gallery",
                        gallery_url,
                        use_container_width=True,
                    )

    session.close()


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def _format_source_name(key: str) -> str:
    names = {
        "popular": "Popular (Today)",
        "toplist_yesterday": "Toplist — Yesterday",
        "toplist_month": "Toplist — Past Month",
        "toplist_year": "Toplist — Past Year",
        "toplist_alltime": "Toplist — All Time",
    }
    return names.get(key, key)


def _score_trending_galleries(
    trending: list,
    user_tags: list[str],
) -> list[tuple]:
    """Score trending galleries against user tags using TF-IDF overlap.

    trending is a list of GalleryItem ORM objects (full tags from DB).
    Uses a simplified TF-IDF cosine similarity:
    - User profile = IDF-weighted bag of user tags
    - Each trending gallery = IDF-weighted bag of its tags
    - Score = cosine similarity between the two vectors
    """
    import math
    from collections import Counter

    # Build IDF from trending corpus (larger corpus = better IDF)
    total_docs = len(trending)
    tag_doc_count: dict[str, int] = Counter()
    for tg in trending:
        for tag_obj in tg.tags:
            tag_doc_count[tag_obj.name.lower()] += 1

    def tag_idf(tag_name: str) -> float:
        df = tag_doc_count.get(tag_name.lower(), 0)
        return math.log((total_docs + 1.0) / (df + 1.0)) + 1.0

    # User vector
    user_vec: dict[str, float] = {}
    for tag in user_tags:
        user_vec[tag.lower()] = tag_idf(tag)

    user_norm = math.sqrt(sum(v * v for v in user_vec.values())) or 1.0

    scored: list[tuple] = []
    for tg in trending:
        tag_vec: dict[str, float] = {}
        for tag_obj in tg.tags:
            key = tag_obj.name.lower()
            tag_vec[key] = tag_idf(tag_obj.name)

        # Cosine similarity
        dot = sum(user_vec.get(k, 0.0) * v for k, v in tag_vec.items())
        tg_norm = math.sqrt(sum(v * v for v in tag_vec.values())) or 1.0
        sim = dot / (user_norm * tg_norm)

        if sim > 0.0:
            scored.append((tg, sim))

    scored.sort(key=lambda x: x[1], reverse=True)
    return scored
