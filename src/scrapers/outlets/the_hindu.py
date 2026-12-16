"""Scraper for The Hindu (thehindu.com).

The Hindu has a good archive from 2006+ with some paywall since 2019.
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
    "news", "opinion", "editorial", "sport", "business", "sci-tech",
    "society", "international", "national", "states",
]


class TheHinduScraper(BaseScraper):
    """Scraper for The Hindu."""

    def __init__(self, db, rate_limit: float = 2.5):
        super().__init__(db, rate_limit)
        self.extractor = ArticleExtractor()
        self.base_url = "https://www.thehindu.com"

    @property
    def outlet_slug(self) -> str:
        return "the_hindu"

    def parse_article(self, html: str, url: str, **kwargs) -> Optional[Article]:
        """Parse a The Hindu article page."""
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

        # The Hindu has archive pages by date
        current = start
        while current <= end:
            # The Hindu archive URL pattern
            archive_url = f"{self.base_url}/archive/{current.strftime('%Y/%m/%d')}/"
            logger.info(f"Fetching The Hindu archive: {archive_url}")

            resp = self.request(archive_url)
            if resp:
                soup = BeautifulSoup(resp.text, "lxml")
                links = self._extract_article_links(soup)
                for link in links:
                    if not self.db.article_exists(link, self.get_outlet_id()):
                        yield link

            current = datetime(current.year, current.month, current.day + 1)
            # Handle month rollover
            try:
                current = current.replace()
            except ValueError:
                if current.month == 12:
                    current = datetime(current.year + 1, 1, 1)
                else:
                    current = datetime(current.year, current.month + 1, 1)

    def _extract_article_links(self, soup: BeautifulSoup) -> list[str]:
        """Extract article links from archive page."""
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if self.base_url in href or href.startswith("/"):
                full_url = urljoin(self.base_url, href)
                # The Hindu article URLs have /article/ pattern
                if "/article" in full_url and full_url not in links:
                    links.append(full_url)
        return links
