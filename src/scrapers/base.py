"""Base scraper class with rate limiting, retries, and robots.txt compliance."""

import time
import logging
import random
from abc import ABC, abstractmethod
from typing import Optional, Iterator
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from requests import Response

from src.config import DEFAULT_RATE_LIMIT, DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT, USER_AGENTS

logger = logging.getLogger(__name__)


class Article:
    """Parsed article data structure."""

    def __init__(self, **kwargs):
        self.canonical_url = kwargs.get("canonical_url")
        self.title = kwargs.get("title")
        self.subtitle = kwargs.get("subtitle")
        self.author = kwargs.get("author")
        self.published_date = kwargs.get("published_date")
        self.published_date_precision = kwargs.get("published_date_precision", "exact")
        self.section = kwargs.get("section")
        self.article_type = kwargs.get("article_type", "news")
        self.body_text = kwargs.get("body_text")
        self.body_html = kwargs.get("body_html")
        self.language = kwargs.get("language", "en")
        self.word_count = kwargs.get("word_count")
        self.is_complete = kwargs.get("is_complete", 1)
        self.source_type = kwargs.get("source_type", "direct_scrape")
        self.wayback_timestamp = kwargs.get("wayback_timestamp")

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}

    def is_valid(self) -> bool:
        """Check if article has minimum required fields."""
        return bool(self.canonical_url and self.title and self.body_text)


class BaseScraper(ABC):
    """Base class for all outlet scrapers."""

    def __init__(self, db, rate_limit: float = DEFAULT_RATE_LIMIT):
        self.db = db
        self.rate_limit = rate_limit
        self.session = requests.Session()
        self.last_request_time = 0
        self._robots_cache = {}
        self._setup_session()

    def _setup_session(self):
        """Configure session headers."""
        self.session.headers.update({
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
        })

    def _respect_rate_limit(self):
        """Enforce minimum delay between requests."""
        elapsed = time.time() - self.last_request_time
        if elapsed < self.rate_limit:
            time.sleep(self.rate_limit - elapsed)
        self.last_request_time = time.time()

    def _check_robots_txt(self, url: str) -> bool:
        """Check if URL is allowed by robots.txt."""
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"

        if base not in self._robots_cache:
            rp = RobotFileParser()
            rp.set_url(f"{base}/robots.txt")
            try:
                rp.read()
                self._robots_cache[base] = rp
            except Exception:
                # If can't fetch robots.txt, assume allowed
                return True

        rp = self._robots_cache.get(base)
        if rp:
            return rp.can_fetch(self.session.headers["User-Agent"], url)
        return True

    def request(self, url: str, max_retries: int = DEFAULT_MAX_RETRIES,
                timeout: int = DEFAULT_TIMEOUT, allow_redirects: bool = True) -> Optional[Response]:
        """HTTP GET with rate limiting, retries, and robots.txt check."""
        if not self._check_robots_txt(url):
            logger.warning(f"Blocked by robots.txt: {url}")
            return None

        for attempt in range(max_retries):
            self._respect_rate_limit()
            try:
                resp = self.session.get(url, timeout=timeout, allow_redirects=allow_redirects)
                if resp.status_code == 429:
                    wait = int(resp.headers.get("Retry-After", 60))
                    logger.warning(f"Rate limited, waiting {wait}s: {url}")
                    time.sleep(wait)
                    continue
                if resp.status_code == 403:
                    logger.warning(f"Forbidden (403): {url}")
                    return None
                if resp.status_code == 404:
                    logger.debug(f"Not found (404): {url}")
                    return None
                resp.raise_for_status()
                return resp
            except requests.Timeout:
                logger.warning(f"Timeout (attempt {attempt+1}/{max_retries}): {url}")
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)
            except requests.RequestException as e:
                logger.warning(f"Request error (attempt {attempt+1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    raise
        return None

    @abstractmethod
    def parse_article(self, html: str, url: str, **kwargs) -> Optional[Article]:
        """Parse HTML into an Article. Override per outlet."""
        raise NotImplementedError

    @abstractmethod
    def get_archive_urls(self, start_date: str, end_date: str) -> Iterator[str]:
        """Generate URLs to scrape for the given date range. Override per outlet."""
        raise NotImplementedError

    @property
    @abstractmethod
    def outlet_slug(self) -> str:
        """Return the outlet slug (must match seed data)."""
        raise NotImplementedError

    def get_outlet_id(self) -> int:
        """Get the outlet_id from the database."""
        outlet = self.db.get_outlet_by_slug(self.outlet_slug)
        if not outlet:
            raise ValueError(f"Outlet '{self.outlet_slug}' not found in database")
        return outlet["outlet_id"]

    def scrape_url(self, url: str) -> Optional[Article]:
        """Fetch and parse a single URL."""
        resp = self.request(url)
        if not resp:
            return None

        article = self.parse_article(resp.text, url)
        if article and article.is_valid():
            return article
        return None

    def scrape_archive(self, start_date: str, end_date: str, job_id: int = None):
        """Main entry: scrape and store articles for a date range."""
        outlet_id = self.get_outlet_id()
        stats = {"found": 0, "new": 0, "duplicate": 0, "error": 0}

        for url in self.get_archive_urls(start_date, end_date):
            stats["found"] += 1
            try:
                article = self.scrape_url(url)
                if not article:
                    stats["error"] += 1
                    continue

                article_dict = article.to_dict()
                article_dict["outlet_id"] = outlet_id
                article_id = self.db.insert_article(article_dict)

                if article_id:
                    stats["new"] += 1
                    self.db.insert_provenance(
                        article_id, url, "direct_scrape",
                        parser_version="1.0"
                    )
                    if stats["new"] % 100 == 0:
                        logger.info(f"[{self.outlet_slug}] Scraped {stats['new']} new articles")
                else:
                    stats["duplicate"] += 1

            except Exception as e:
                stats["error"] += 1
                logger.error(f"Error scraping {url}: {e}")

            # Update job progress
            if job_id and stats["found"] % 50 == 0:
                self.db.update_job(
                    job_id,
                    articles_found=stats["found"],
                    articles_new=stats["new"],
                    articles_duplicate=stats["duplicate"],
                    articles_error=stats["error"],
                    last_url=url
                )

        if job_id:
            self.db.complete_job(job_id, stats)
        logger.info(f"[{self.outlet_slug}] Complete: {stats}")
        return stats

    def scrape_rss(self, job_id: int = None) -> dict:
        """Scrape recent articles from RSS feed."""
        import feedparser

        outlet = self.db.get_outlet_by_slug(self.outlet_slug)
        if not outlet or not outlet.get("rss_url"):
            return {"error": "No RSS URL configured"}

        outlet_id = outlet["outlet_id"]
        stats = {"found": 0, "new": 0, "duplicate": 0, "error": 0}

        feed = feedparser.parse(outlet["rss_url"])
        for entry in feed.entries:
            stats["found"] += 1
            try:
                article = self.parse_rss_entry(entry, outlet_id)
                if article and article.is_valid():
                    article_dict = article.to_dict()
                    article_dict["outlet_id"] = outlet_id
                    article_id = self.db.insert_article(article_dict)
                    if article_id:
                        stats["new"] += 1
                    else:
                        stats["duplicate"] += 1
            except Exception as e:
                stats["error"] += 1
                logger.error(f"Error processing RSS entry: {e}")

        if job_id:
            self.db.complete_job(job_id, stats)
        return stats

    def parse_rss_entry(self, entry, outlet_id: int) -> Optional[Article]:
        """Parse an RSS feed entry into an Article. Override for custom parsing."""
        url = entry.get("link")
        if not url:
            return None

        # Check if already exists
        if self.db.article_exists(url, outlet_id):
            return None

        # Fetch full article
        return self.scrape_url(url)
