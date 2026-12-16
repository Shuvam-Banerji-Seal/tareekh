"""Scraper for The Wire (thewire.in / m.thewire.in).

The Wire is a digital-native news outlet founded in 2015.
Uses the mobile site (m.thewire.in) which has server-side rendered article links.
"""

import re
import json
import logging
from typing import Optional, Iterator
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from src.scrapers.base import BaseScraper, Article
from src.parsers.article_extractor import ArticleExtractor

logger = logging.getLogger(__name__)

SECTIONS = [
    "politics", "economy", "external-affairs", "science", "health",
    "environment", "gender", "caste", "media", "law", "education",
    "art-culture", "sports", "government", "communalism", "security",
    "business", "society", "culture", "world",
]

# Mobile site categories with IDs (from the JS redirect code)
MOBILE_CATEGORIES = {
    "politics": 28,
    "economy": 30,
    "world": 98,
    "security": 82343,
    "law": 33,
    "society": 2192,
    "culture": 32,
}


class TheWireScraper(BaseScraper):
    """Scraper for The Wire."""

    def __init__(self, db, rate_limit: float = 2.0):
        super().__init__(db, rate_limit)
        self.extractor = ArticleExtractor()
        self.base_url = "https://thewire.in"
        self.mobile_url = "https://m.thewire.in"

    @property
    def outlet_slug(self) -> str:
        return "the_wire"

    def parse_article(self, html: str, url: str, **kwargs) -> Optional[Article]:
        """Parse a Wire article page."""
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
        """Generate article URLs by crawling the mobile site sections."""
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
        outlet_id = self.get_outlet_id()

        for section in SECTIONS:
            page = 1
            stale_count = 0
            while page <= 500 and stale_count < 3:
                url = f"{self.mobile_url}/{section}?page={page}"
                logger.info(f"Fetching Wire mobile: {url}")

                resp = self.request(url)
                if not resp:
                    break

                soup = BeautifulSoup(resp.text, "lxml")
                links = self._extract_article_links(soup)

                if not links:
                    break

                found_new = False
                for link in links:
                    full_url = link if link.startswith("http") else urljoin(self.mobile_url, link)
                    # Normalize to canonical URL
                    canonical = full_url.replace("m.thewire.in", "thewire.in")

                    if not self.db.article_exists(canonical, outlet_id):
                        yield canonical
                        found_new = True

                if not found_new:
                    stale_count += 1
                else:
                    stale_count = 0

                page += 1

    def _extract_article_links(self, soup: BeautifulSoup) -> list[str]:
        """Extract article links from mobile archive page."""
        links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # Mobile site uses /article/SECTION/SLUG pattern
            if "/article/" in href:
                full_url = href if href.startswith("http") else urljoin(self.mobile_url, href)
                if full_url not in links:
                    links.append(full_url)
        return links

    def scrape_mobile_section(self, section: str, max_pages: int = 50) -> list[str]:
        """Scrape article URLs from a mobile section page."""
        outlet_id = self.get_outlet_id()
        all_links = []

        for page in range(1, max_pages + 1):
            url = f"{self.mobile_url}/{section}?page={page}"
            resp = self.request(url)
            if not resp:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            links = self._extract_article_links(soup)
            if not links:
                break

            for link in links:
                full_url = link if link.startswith("http") else urljoin(self.mobile_url, link)
                canonical = full_url.replace("m.thewire.in", "thewire.in")
                if canonical not in all_links:
                    all_links.append(canonical)

        return all_links
