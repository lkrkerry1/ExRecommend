"""Streamlit page: tag-based gallery recommendation."""

import streamlit as st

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
    st.title("🔍 Tag Recommender")

    init_app()
    session = get_session()

    gallery_count = count_all_galleries(session)
    if gallery_count == 0:
        st.warning("No galleries in database. Go to Crawl page first!")
        session.close()
        return

    all_galleries = get_all_galleries(session)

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
        session.close()
        return

    seed_ids = [gallery_options[label] for label in seed_labels]

    st.subheader("2. Recommendation Algorithm")

    algo = st.radio(
        "Choose method",
        options=[
            "TF-IDF Cosine Similarity",
            "Jaccard Tag Overlap",
        ],
        index=0,
    )

    top_k = st.slider("Number of results", 5, 50, 20)

    namespace_filter = st.multiselect(
        "Filter by tag namespace (optional)",
        options=_get_all_namespaces(session),
    )

    st.subheader("3. Results")

    with st.spinner("Computing recommendations..."):
        if "TF-IDF" in algo:
            results = recommend_tfidf(session, seed_ids, top_k=top_k)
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
        session.close()
        return

    st.markdown(f"**{len(results)}** galleries recommended:")

    for gallery, score in results:
        with st.container(border=True):
            col1, col2 = st.columns([1, 4])

            with col1:
                if gallery.thumbnail_url:
                    st.image(
                        gallery.thumbnail_url,
                        use_container_width=True,
                    )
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

    session.close()


def _show_all_galleries(
    galleries: list[GalleryItem],
) -> None:
    """Show all galleries as a table when no seeds selected."""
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
                "URL": (f"https://exhentai.org/g/{g.gid}/{g.token}/"),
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
    """Return sorted list of all unique tag namespaces."""
    namespaces = (
        session.query(Tag.namespace).distinct().order_by(Tag.namespace).all()
    )
    return [ns[0] for ns in namespaces]


def _group_tags(tags: list[Tag]) -> dict[str, list[str]]:
    """Group tags by namespace: {ns: [name, ...]}."""
    grouped: dict[str, list[str]] = {}
    for tag in tags:
        ns = tag.namespace or "other"
        grouped.setdefault(ns, []).append(tag.name)
    return grouped


def _filter_by_namespace(
    results: list[tuple[GalleryItem, float]],
    namespaces: list[str],
) -> list[tuple[GalleryItem, float]]:
    """Filter recommended results to galleries that have
    tags in the specified namespaces."""
    filtered: list[tuple[GalleryItem, float]] = []
    ns_set = set(namespaces)
    for gallery, score in results:
        gallery_ns = {t.namespace for t in gallery.tags}
        if gallery_ns & ns_set:
            filtered.append((gallery, score))
    return filtered
