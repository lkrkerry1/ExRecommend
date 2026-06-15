"""Streamlit page: tag discovery & gallery recommendation."""

import streamlit as st

from ...crawler.client import ExClient
from ...crawler.search import SearchEngine
from ...crawler.taggroup_scraper import sync_user_tag_counts
from ...recommender.preference import PreferenceAnalyzer
from ...recommender.tag_catalog import build_tag_url, load_tag_index
from ...recommender.tag_discovery import discover_tags
from ...recommender.tag_stats import recommend_by_tags
from ...recommender.tfidf import recommend_tfidf
from ...storage.database import (
    count_all_galleries,
    get_all_galleries,
    get_session,
)
from ...storage.models import GalleryItem, Tag
from ..components import init_app


def render_recommend_page() -> None:
    """Render the recommendation browsing page."""
    st.title("🔍 Recommend")

    init_app()
    session = get_session()

    gallery_count = count_all_galleries(session)
    if gallery_count == 0:
        st.warning("No galleries in database. Go to Crawl page first!")
        session.close()
        return

    tab_gallery, tab_tag = st.tabs(
        ["📚 Gallery Recommendations", "🏷️ Tag Discovery"]
    )

    with tab_gallery:
        _render_gallery_recommend(session)

    with tab_tag:
        _render_tag_discovery(session)

    session.close()


# ------------------------------------------------------------------
# Gallery recommendation
# ------------------------------------------------------------------


def _render_gallery_recommend(session) -> None:
    all_galleries = get_all_galleries(session)

    _render_preference_profile(session)

    st.subheader("1. Select Seed Galleries")
    gallery_options = {f"[{g.gid}] {g.title}": g.id for g in all_galleries}
    option_labels = list(gallery_options.keys())

    seed_labels = st.multiselect(
        "Choose 1-3 galleries you like as seeds",
        options=option_labels,
        max_selections=3,
        placeholder="Search by title or GID...",
    )

    if not seed_labels:
        st.info("Select gallery(s) above to get recommendations.")
        _show_all_galleries(all_galleries)
        return

    seed_ids = [gallery_options[label] for label in seed_labels]

    st.subheader("2. Algorithm")
    algo = st.radio(
        "Choose method",
        options=["TF-IDF Cosine Similarity", "Jaccard Tag Overlap"],
        index=0,
    )
    top_k = st.slider("Number of results", 5, 50, 20)
    namespace_filter = st.multiselect(
        "Filter by tag namespace (optional)",
        options=_get_all_namespaces(session),
    )
    tag_index = load_tag_index()

    st.subheader("3. Results")
    with st.spinner("Computing recommendations..."):
        if "TF-IDF" in algo:
            results = recommend_tfidf(
                session,
                seed_ids,
                top_k=top_k,
                tag_index=tag_index,
            )
        else:
            results = recommend_by_tags(
                session,
                seed_ids,
                top_k=top_k,
                use_weighted=True,
            )

    if namespace_filter:
        results = _filter_by_namespace(results, namespace_filter)

    if not results:
        st.info("No recommendations found.")
        return

    st.markdown(f"**{len(results)}** galleries recommended:")
    for gallery, score in results:
        with st.container(border=True):
            col1, col2 = st.columns([1, 4])
            with col1:
                if gallery.thumbnail_url:
                    st.image(gallery.thumbnail_url, use_container_width=True)
                else:
                    st.write("🖼️ No thumb")
            with col2:
                st.markdown(
                    f"### [{gallery.title}]"
                    f"(https://exhentai.org/g/"
                    f"{gallery.gid}/{gallery.token}/)"
                )
                st.caption(
                    f"GID: {gallery.gid} | "
                    f"Category: {gallery.category or 'N/A'} | "
                    f"Score: {score:.4f}"
                )
                tags_by_ns = _group_tags(gallery.tags)
                for ns, names in tags_by_ns.items():
                    st.markdown(
                        f"**{ns}**: {' '.join(f'`{n}`' for n in names)}"
                    )


# ------------------------------------------------------------------
# Tag Discovery
# ------------------------------------------------------------------


def _render_tag_discovery(session) -> None:
    st.subheader("Discover & Explore Tags")
    st.markdown(
        "Based on your favorites, discover tags worth exploring. "
        "Click **Search ExHentai** to find matching galleries."
    )

    tag_index = load_tag_index()
    if tag_index is not None:
        total_with = sum(
            1 for t in tag_index._catalog.tags if t.global_count is not None
        )
        st.success(
            f"Tag catalog loaded ({len(tag_index._name_index)} tags, "
            f"{total_with} with counts)"
        )

        all_galleries = get_all_galleries(session)
        tag_data: dict[str, str] = {}
        for g in all_galleries:
            for tg_obj in g.tags:
                tag_data[tg_obj.name] = tg_obj.namespace or "other"
        user_tag_names = list(tag_data.keys())
        user_tag_namespaces = [tag_data[n] for n in user_tag_names]

        missing = _count_missing_counts(tag_index, user_tag_names)
        catalog_missing = _count_catalog_missing(tag_index, user_tag_names)
        total_pending = missing + catalog_missing

        if total_pending > 0:
            label = f"📥 Sync {total_pending} Tag Counts"
            if catalog_missing > 0:
                label += f" (+{catalog_missing} new)"
            if st.button(
                label,
                help=(
                    f"Fetch global search counts for {total_pending} "
                    f"user tags. ~{total_pending * 2}s"
                ),
            ):
                with st.spinner(f"Fetching counts for {total_pending} tags..."):
                    crawler_client = ExClient()
                    try:
                        synced, added = sync_user_tag_counts(
                            crawler_client,
                            user_tag_names,
                            user_tag_namespaces=user_tag_namespaces,
                        )
                        msg = f"Synced {synced} tag counts."
                        if added > 0:
                            msg += f" Added {added} new tags to catalog."
                        st.success(f"{msg} Reload to refresh.")
                    finally:
                        crawler_client.close()
                    st.rerun()
    else:
        st.info(
            "Tag catalog not available. Run the tag scraper via CLI "
            "to enable global alias discovery."
        )

    col1, col2 = st.columns(2)
    with col1:
        top_k = st.slider("Tags to show", 10, 100, 30, key="tag_top_k")
    with col2:
        min_freq = st.slider(
            "Min. frequency",
            1,
            10,
            1,
            key="tag_min_freq",
            help="Only score tags appearing in at least this many galleries",
        )

    if st.button("🔍 Discover Tags", type="primary"):
        with st.spinner("Analyzing tag relationships..."):
            results = discover_tags(
                session,
                top_k=top_k,
                min_freq=min_freq,
                tag_index=tag_index,
            )

        if not results:
            st.info(
                "No tag candidates found. Try crawling more galleries first."
            )
            return

        st.markdown(f"**{len(results)}** tag recommendations:")

        for idx, (tag, score, related, freq, suggested) in enumerate(results):
            tag_url = build_tag_url(
                namespace=tag.namespace or "other", name=tag.name
            )
            with st.container(border=True):
                col_left, col_right = st.columns([3, 1])
                with col_left:
                    st.markdown(f"### [{tag.name}]({tag_url})")
                    st.caption(
                        f"Namespace: `{tag.namespace or 'other'}` | "
                        f"Score: {score:.2f} | Frequency: {freq}"
                    )
                    if related:
                        rel_names = ", ".join(f"`{t.name}`" for t in related)
                        st.caption(f"Co-occurring: {rel_names}")

                    if suggested:
                        st.markdown("**🌐 Suggested from wiki:**")
                        cols = st.columns(min(len(suggested), 4))
                        for i, sname in enumerate(suggested):
                            s_url = build_tag_url(
                                namespace=tag.namespace or "other",
                                name=sname,
                            )
                            with cols[i % len(cols)]:
                                st.markdown(f"[{sname}]({s_url})")

                with col_right:
                    col_btn1, col_btn2 = st.columns(2)
                    with col_btn1:
                        st.link_button(
                            "Open Tag",
                            tag_url,
                            use_container_width=True,
                        )
                    with col_btn2:
                        search_key = f"search_{idx}_{tag.name}"
                        if st.button(
                            "🔍 Search",
                            key=search_key,
                            use_container_width=True,
                        ):
                            with st.spinner(
                                f"Searching ExHentai for '{tag.name}'..."
                            ):
                                client = ExClient()
                                try:
                                    engine = SearchEngine(client)
                                    sr = engine.search_by_tag(
                                        tag.name,
                                        max_pages=1,
                                        max_results=15,
                                    )
                                    st.session_state[
                                        f"search_results_{idx}"
                                    ] = sr
                                finally:
                                    client.close()
                            st.rerun()

                # Show search results if any
                cache_key = f"search_results_{idx}"
                if cache_key in st.session_state:
                    sres = st.session_state[cache_key]
                    if sres:
                        st.markdown(f"**{len(sres)} galleries found:**")
                        cols = st.columns(5)
                        for j, sr in enumerate(sres):
                            gallery_url = (
                                f"https://exhentai.org/g/{sr.gid}/{sr.token}/"
                            )
                            with cols[j % 5]:
                                st.markdown(f"[GID {sr.gid}]({gallery_url})")
                    else:
                        st.caption("No results found.")


# ------------------------------------------------------------------
# Shared helpers
# ------------------------------------------------------------------


def _render_preference_profile(session) -> None:
    """Render a collapsible user preference profile section."""
    analyzer = PreferenceAnalyzer(top_n=10)
    profile = analyzer.build_profile(session)

    if not profile.has_data:
        return

    with st.expander("📊 Your Preference Profile", expanded=False):
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.metric("Galleries", profile.total_galleries)
        with col2:
            st.metric("Unique Tags", profile.total_unique_tags)
        with col3:
            st.metric(
                "Date Range",
                (
                    f"{profile.oldest_favorite.strftime('%Y-%m')}"
                    if profile.oldest_favorite
                    else "—"
                ),
            )
        with col4:
            st.metric(
                "Top Category",
                profile.top_categories[0][0] if profile.top_categories else "—",
            )

        st.divider()

        tab_a, tab_p, tab_c, tab_cat = st.tabs(
            ["🎨 Artists", "📖 Parodies", "👤 Characters", "📂 Categories"]
        )

        with tab_a:
            if profile.top_artists:
                _render_tag_bar(profile.top_artists)
            else:
                st.caption("No artist data yet.")

        with tab_p:
            if profile.top_parodies:
                _render_tag_bar(profile.top_parodies)
            else:
                st.caption("No parody data yet.")

        with tab_c:
            if profile.top_characters:
                _render_tag_bar(profile.top_characters)
            else:
                st.caption("No character data yet.")

        with tab_cat:
            if profile.top_categories:
                _render_tag_bar(profile.top_categories)
            else:
                st.caption("No category data yet.")


def _render_tag_bar(items: list[tuple[str, int]]) -> None:
    """Render a simple bar chart for tag/category counts."""
    import altair as alt
    import pandas as pd

    df = pd.DataFrame(items, columns=["name", "count"])
    chart = (
        alt.Chart(df)
        .mark_bar()
        .encode(
            x=alt.X("count:Q", title="Count"),
            y=alt.Y("name:N", title=None, sort="-x"),
            tooltip=["name", "count"],
        )
        .properties(height=max(120, len(df) * 22))
    )
    st.altair_chart(chart, use_container_width=True)


def _show_all_galleries(galleries: list[GalleryItem]) -> None:
    st.subheader("All Galleries")
    data: list[dict] = []
    for g in galleries:
        tag_names = ", ".join(t.name for t in g.tags[:10])
        if len(g.tags) > 10:
            tag_names += f" ... (+{len(g.tags) - 10})"
        data.append(
            {
                "GID": g.gid,
                "Title": g.title,
                "Category": g.category or "-",
                "Tags": tag_names,
                "URL": f"https://exhentai.org/g/{g.gid}/{g.token}/",
            }
        )
    st.dataframe(
        data,
        column_config={
            "URL": st.column_config.LinkColumn("URL"),
            "Title": st.column_config.TextColumn("Title", width="large"),
        },
        hide_index=True,
        use_container_width=True,
    )


def _get_all_namespaces(session) -> list[str]:
    namespaces = (
        session.query(Tag.namespace).distinct().order_by(Tag.namespace).all()
    )
    return [ns[0] for ns in namespaces]


def _group_tags(tags: list[Tag]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for tag in tags:
        ns = tag.namespace or "other"
        grouped.setdefault(ns, []).append(tag.name)
    return grouped


def _count_catalog_missing(tag_index, user_tag_names: list[str]) -> int:
    name_to_entry = {t.name.lower(): t for t in tag_index._catalog.tags}
    missing = 0
    for name in user_tag_names:
        if name.lower() not in name_to_entry:
            missing += 1
    return missing


def _catalog_has_counts(tag_index) -> bool:
    return any(t.global_count is not None for t in tag_index._catalog.tags)


def _count_missing_counts(tag_index, user_tag_names: list[str]) -> int:
    name_to_entry = {t.name.lower(): t for t in tag_index._catalog.tags}
    missing = 0
    for name in user_tag_names:
        entry = name_to_entry.get(name.lower())
        if entry is not None and entry.global_count is None:
            missing += 1
    return missing


def _filter_by_namespace(
    results: list[tuple[GalleryItem, float]],
    namespaces: list[str],
) -> list[tuple[GalleryItem, float]]:
    filtered: list[tuple[GalleryItem, float]] = []
    ns_set = set(namespaces)
    for gallery, score in results:
        gallery_ns = {t.namespace for t in gallery.tags}
        if gallery_ns & ns_set:
            filtered.append((gallery, score))
    return filtered
