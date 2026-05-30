"""Shared UI components for Streamlit pages."""

from pathlib import Path

import streamlit as st

from ..crawler.client import DEFAULT_CONFIG_PATH, ExClient
from ..storage.database import init_db


def render_sidebar_status() -> None:
    """Display system status in the sidebar."""
    st.sidebar.title("ExRecommend")
    st.sidebar.markdown("---")

    config_path = Path(DEFAULT_CONFIG_PATH)
    if config_path.exists():
        st.sidebar.success("Config: loaded")
    else:
        st.sidebar.warning("Config: not found")

    db_path = Path("data/exrecommend.db")
    if db_path.exists():
        st.sidebar.success("Database: ready")
    else:
        st.sidebar.info("Database: will be created on first crawl")

    st.sidebar.markdown("---")
    st.sidebar.caption("ExHentai Favorites Tag Recommender")


def init_app() -> ExClient:
    """Initialize database and return an ExClient instance."""
    init_db()
    return ExClient()
