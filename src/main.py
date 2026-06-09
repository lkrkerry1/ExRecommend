"""ExRecommend — ExHentai Favorites Tag Recommender (Streamlit App).

Run with:
    uv run streamlit run src/main.py
"""

import streamlit as st

from src.ui.components import render_sidebar_status
from src.ui.pages.config import render_config_page
from src.ui.pages.crawl import render_crawl_page
from src.ui.pages.recommend import render_recommend_page
from src.ui.pages.trending import render_trending_page

st.set_page_config(
    page_title="ExRecommend",
    page_icon="🔍",
    layout="wide",
)

# --- Sidebar navigation ---
render_sidebar_status()

page = st.sidebar.radio(
    "Navigation",
    ["⚙️ Config", "🕷️ Crawl", "🔍 Recommend", "🔥 Trending"],
)

# --- Page routing ---
if page == "⚙️ Config":
    render_config_page()
elif page == "🕷️ Crawl":
    render_crawl_page()
elif page == "🔍 Recommend":
    render_recommend_page()
elif page == "🔥 Trending":
    render_trending_page()
