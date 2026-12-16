"""Scraper for NDTV (ndtv.com).

NDTV is one of India's earliest TV news websites with a good text archive from 2005+.
"""

import re
import logging
from typing import Optional, Iterator
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from src.scrapers.base import BaseScraper, Article
from src.parsers.article_extractor import ArticleExtractor

logger = logging.getLogger(__name__)

SECTIONS = [
    "india", "world", "business", "science", "offbeat", "movies",
    "sports", "cities", "opinion", "education", "health",
]


class NDTVScraper(BaseScraper):
    """Scraper for NDTV."""

    def __init__(self, db, rate_limit: float = 2.5):
        super().__init__(db, rate_limit)
        self.extractor = ArticleExtractor()
        self.base_url = "https://www.ndtv.com"

    @property
    def outlet_slug(self) -> str:
        return "ndtv"

    def parse_article(self, html: str, url: str, **kwargs) -> Optional[Article]:
        """Parse an NDTV article page."""
        extracted = self.extractor.extract(html, url)

        if not extracted.get("body_text") or len(extracted["body_text"]) < 100:
            return None

        return Article(
            canonical_url=url,
            title=extracted.get("title"),
            subtitle=extracted.get("subtitle"),
            author=extracted.get("author"),
            published_date=extracted.get("published_date"),
            published_date_precision="exact" if extracted.get("published_date") else None,
            section=extracted.get("section"),
            article_type=extracted.get("article_type", "news"),
            body_text=extracted.get("body_text"),
            body_html=html,
            language=extracted.get("language", "en"),
            word_count=extracted.get("word_count"),
            is_complete=1,
            source_type="direct_scrape",
        )

    def get_archive_urls(self, start_date: str, end_date: str) -> Iterator[str]:
        """Generate article URLs to scrape."""
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")

        # NDTV has topic-based listing pages
        for section in SECTIONS:
            page = 1
            while page <= 200:  # Safety limit
                archive_url = f"{self.base_url}/{section}/page-{page}"
                logger.info(f"Fetching NDTV archive: {archive_url}")

                resp = self.request(archive_url)
                if not resp:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = self._extract_article_links(soup)

                if not links:
                    break

                for link in links:
                    article_date = self._extract_date_from_url(link)
                    if article_date and start <= article_date <= end:
                        if not self.db.article_exists(link, self.get_outlet_id()):
                            yield link

                page += 1

    def _extract_article_links(self, soup: BeautifulSoup) -> list[str]:
        """Extract article links from archive page."""
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if self.base_url in href or href.startswith("/"):
                full_url = urljoin(self.base_url, href)
                # NDTV article URLs typically have numeric IDs
                if re.search(r"/\d{5,}", full_url) and full_url not in links:
                    links.append(full_url)
        return links

    def _extract_date_from_url(self, url: str) -> Optional[datetime]:
        """Extract date from NDTV URL."""
        # NDTV URLs vary, try common patterns
        match = re.search(r"/(\d{4})-(\d{2})-(\d{2})/", url)
        if match:
            try:
                return datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            except ValueError:
                pass
        return None
