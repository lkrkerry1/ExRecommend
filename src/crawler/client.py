"""HTTP client wrapper with ExHentai cookie authentication."""

import time
from pathlib import Path
from typing import Any

import httpx
import yaml
from bs4 import BeautifulSoup
from loguru import logger

DEFAULT_CONFIG_PATH = "config.yaml"
BASE_URL = "https://exhentai.org"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)


class ExClient:
    """Authenticated HTTP client for ExHentai."""

    def __init__(self, config_path: str = DEFAULT_CONFIG_PATH):
        self._config_path = Path(config_path)
        self._config: dict[str, Any] = {}
        self._client: httpx.Client | None = None
        self._rate_limit: float = 2.0
        self._auth_checked: bool = False
        self._load_config()

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._load_config()
            self._client = self._build_client()
        return self._client

    def _load_config(self) -> None:
        if self._config_path.exists():
            with open(self._config_path, "r", encoding="utf-8") as f:
                self._config = yaml.safe_load(f) or {}
        else:
            logger.warning(
                f"Config file {self._config_path} not found, using defaults."
            )
            self._config = {}
        self._rate_limit = float(self._config.get("rate_limit", 2.0))

    def _build_client(self) -> httpx.Client:
        cookies: dict[str, str] = self._config.get("cookies", {})
        headers = {
            "User-Agent": self._config.get("user_agent", USER_AGENT),
            "Accept": (
                "text/html,application/xhtml+xml,"
                "application/xml;q=0.9,image/webp,*/*;q=0.8"
            ),
            "Accept-Language": "en-US,en;q=0.5",
        }
        client = httpx.Client(
            headers=headers,
            cookies=cookies,
            timeout=30.0,
            follow_redirects=True,
        )
        logger.info("ExHentai HTTP client initialized")
        return client

    @staticmethod
    def is_auth_error(resp: httpx.Response) -> bool:
        """Detect if a response indicates auth failure.

        ExHentai sets igneous to "mystery" when authentication fails
        (invalid/expired cookies). Also detects blank pages with
        no meaningful content.
        """
        igneous = resp.cookies.get("igneous", "")
        if igneous == "mystery":
            return True
        text = resp.text.strip()
        if len(text) < 500:
            return True
        soup = BeautifulSoup(text, "lxml")
        if not soup.select("a[href]"):
            return True
        return False

    def _ensure_auth(self) -> None:
        """Verify auth and auto-generate igneous cookie if needed.

        ExHentai sets igneous=<hash> for valid sessions and
        igneous="mystery" when authentication fails. This method
        requests the homepage to trigger cookie generation
        and persists a valid igneous to config.
        """
        cookies = self._config.get("cookies", {})
        if not cookies.get("ipb_member_id") or not cookies.get(
            "ipb_pass_hash"
        ):
            return

        existing = cookies.get("igneous", "")
        if existing and existing != "mystery":
            return  # already have a valid igneous

        logger.info("Checking ExHentai auth (requesting homepage)...")
        try:
            resp = self.client.get(BASE_URL + "/")
            jar_igneous = self.client.cookies.get("igneous", "")

            if jar_igneous == "mystery":
                logger.warning(
                    "ExHentai auth failed (igneous=mystery) — "
                    "ipb_member_id or ipb_pass_hash is invalid/expired. "
                    "Re-enter cookies in the Config page."
                )
            elif jar_igneous:
                cookies["igneous"] = jar_igneous
                self.save_cookies_to_config(cookies)
                logger.info("igneous cookie generated and saved to config")
            elif self.is_auth_error(resp):
                logger.warning(
                    "ExHentai returned a blank page — "
                    "cookies may be invalid or expired. "
                    "Re-enter cookies in Config page."
                )
        except Exception as exc:
            logger.warning(
                f"Auth check request failed: {exc}. "
                f"The actual crawl may still work if cookies are valid."
            )

    def save_cookies_to_config(self, cookies_dict: dict[str, str]) -> None:
        """Persist cookies dict into config.yaml."""
        self._config["cookies"] = cookies_dict
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._config_path, "w", encoding="utf-8") as f:
            yaml.dump(
                self._config,
                f,
                default_flow_style=False,
                allow_unicode=True,
            )
        logger.info(f"Cookies saved to {self._config_path}")

    def rate_limit(self) -> None:
        """Sleep to respect rate limit."""
        time.sleep(self._rate_limit)

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        """GET with rate limiting."""
        self._maybe_check_auth()
        self.rate_limit()
        logger.debug(f"GET {url}")
        resp = self.client.get(url, **kwargs)
        resp.raise_for_status()
        return resp

    def post_json(
        self, url: str, json_data: dict, **kwargs: Any
    ) -> httpx.Response:
        """POST JSON with rate limiting and cookie auth."""
        self._maybe_check_auth()
        self.rate_limit()
        logger.debug(f"POST {url}")
        resp = self.client.post(url, json=json_data, **kwargs)
        resp.raise_for_status()
        return resp

    def _maybe_check_auth(self) -> None:
        """Trigger igneous auto-generation on first request."""
        if not self._auth_checked:
            self._auth_checked = True
            self._ensure_auth()

    def get_page(self, path: str, **kwargs: Any) -> httpx.Response:
        """GET a page relative to BASE_URL."""
        url = f"{BASE_URL}{path}"
        return self.get(url, **kwargs)

    def reload(self) -> None:
        """Close and reset the client so it picks up latest config."""
        self.close()
        self._auth_checked = False
        self._load_config()

    def close(self) -> None:
        if self._client:
            self._client.close()
            self._client = None
