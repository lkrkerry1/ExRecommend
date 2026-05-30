"""Streamlit page: crawl control and progress."""

import streamlit as st

from ...crawler.pipeline import CrawlPipeline
from ...storage.database import (
    count_all_galleries,
    get_session,
)
from ..components import init_app


def render_crawl_page() -> None:
    """Render the crawl control page."""
    st.title("🕷️ Crawl Favorites")

    client = init_app()
    session = get_session()

    # Show current stats
    gallery_count = count_all_galleries(session)
    st.metric(
        "Galleries in Database",
        gallery_count,
    )

    st.markdown("---")

    col1, col2 = st.columns(2)
    with col1:
        max_pages = st.number_input(
            "Max pages (0 = all)",
            min_value=0,
            value=0,
            step=1,
            help=("Max favorite listing pages to crawl. Set 0 for unlimited."),
        )

    with col2:
        st.write("")  # spacer
        st.caption(
            "Each page contains ~25-50 galleries. "
            "Crawling a detail page takes ~2-3 seconds."
        )

    if "crawl_running" not in st.session_state:
        st.session_state.crawl_running = False

    if not st.session_state.crawl_running:
        if st.button("▶️ Start Crawl", type="primary", use_container_width=True):
            _run_crawl(client, session, max_pages)
    else:
        st.warning("Crawl is already running...")

    session.close()


def _run_crawl(client, session, max_pages) -> None:
    """Execute the crawl pipeline with progress display."""
    st.session_state.crawl_running = True

    pipeline = CrawlPipeline(client, session)
    progress_bar = st.progress(0, text="Starting crawl...")
    status_text = st.empty()

    def progress_callback(current: int, total: int) -> None:
        pct = min(current / total, 1.0) if total else 0.0
        progress_bar.progress(
            pct,
            text=f"Page progress: {current}/{total}",
        )

    try:
        max_p = max_pages if max_pages > 0 else None
        count = pipeline.crawl_favorites(
            max_pages=max_p,
            progress_callback=progress_callback,
        )
        progress_bar.progress(
            1.0,
            text=f"✅ Complete: {count} galleries crawled",
        )
        status_text.success(f"Crawl finished. {count} galleries processed.")
    except RuntimeError as exc:
        status_text.error(f"Error: {exc}. Please set cookies in Config first.")
    except Exception as exc:
        status_text.error(f"Crawl failed: {exc}")
    finally:
        st.session_state.crawl_running = False
        client.close()
        session.close()
