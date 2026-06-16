"""Streamlit page: cookie and rate-limit configuration."""

import streamlit as st
import yaml

from ..components import init_app


def render_config_page() -> None:
    """Render the configuration page."""
    st.title("⚙️ Configuration")

    client = init_app()

    st.markdown(
        """
    Set your ExHentai cookies to authenticate.
    All three cookies are required:
    **ipb_member_id**, **ipb_pass_hash**, and **igneous**.

    Without **igneous**, ExHentai returns a blank white page.
    """
    )

    existing_cookies: dict = client._config.get("cookies", {})
    rate_limit = float(client._config.get("rate_limit", 2.0))

    with st.form("cookie_form"):
        st.subheader("Cookies")

        ipb_member_id = st.text_input(
            "ipb_member_id",
            value=existing_cookies.get("ipb_member_id", ""),
            type="password",
        )
        ipb_pass_hash = st.text_input(
            "ipb_pass_hash",
            value=existing_cookies.get("ipb_pass_hash", ""),
            type="password",
        )
        igneous = st.text_input(
            "igneous",
            value=existing_cookies.get("igneous", ""),
            type="password",
        )

        st.subheader("Rate Limit")
        new_rate_limit = st.slider(
            "Seconds between requests",
            min_value=0.5,
            max_value=10.0,
            value=rate_limit,
            step=0.5,
        )

        submitted = st.form_submit_button("Save Configuration")
        if submitted:
            cookies: dict[str, str] = {}
            if ipb_member_id:
                cookies["ipb_member_id"] = ipb_member_id
            if ipb_pass_hash:
                cookies["ipb_pass_hash"] = ipb_pass_hash
            if igneous:
                cookies["igneous"] = igneous

            if not cookies or len(cookies) < 3:
                st.error(
                    "All three cookies are required: "
                    "ipb_member_id, ipb_pass_hash, and igneous."
                )
            else:
                config: dict = {}
                config_path = client._config_path
                if config_path.exists():
                    with open(config_path) as f:
                        config = yaml.safe_load(f) or {}
                config["cookies"] = cookies
                config["rate_limit"] = new_rate_limit
                with open(config_path, "w") as f:
                    yaml.dump(config, f, allow_unicode=True)

                client._config = config
                client._rate_limit = new_rate_limit
                client.reload()

                st.success("Configuration saved. Go to Crawl page to start.")
                st.rerun()

    with st.expander("📖 How to get cookies"):
        st.markdown(
            """
        1. Log in to **e-hentai.org** in your browser, then
           visit **exhentai.org** — this sets the igneous cookie.
        2. Open DevTools (F12) → Application → Cookies →
           **exhentai.org**.
        3. Copy the values of **ipb_member_id**,
           **ipb_pass_hash**, and **igneous**.
        4. Paste all three above and save.

        ⚠️ Without **igneous**, ExHentai shows a blank white page.
        ⚠️ Never share your cookies publicly.
        They are stored locally in `config.yaml`.
        """
        )
