"""Wayback Machine adapter for accessing archived news articles.

Uses the Internet Archive's CDX API to find archived snapshots
and fetches content from the Wayback Machine.
"""

import re
import json
import logging
import time
from typing import Optional, Iterator
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from src.config import WAYBACK_CDX_URL
from src.parsers.article_extractor import ArticleExtractor

logger = logging.getLogger(__name__)


class WaybackScraper:
    """Scraper for Internet Archive's Wayback Machine."""

    def __init__(self, db, rate_limit: float = 3.0):
        self.db = db
        self.rate_limit = rate_limit
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "IndianNewsResearch/1.0 (Academic Research)",
        })
        self.extractor = ArticleExtractor()
        self._last_request = 0

    def _respect_rate_limit(self):
        """Enforce minimum delay between requests."""
        elapsed = time.time() - self._last_request
        if elapsed < self.rate_limit:
            time.sleep(self.rate_limit - elapsed)
        self._last_request = time.time()

    def get_snapshots(self, url: str, start_date: str = None, end_date: str = None,
                      limit: int = 1000) -> list[dict]:
        """Get list of Wayback Machine snapshots for a URL.

        Args:
            url: The URL to search for (can use wildcards with *)
            start_date: Start date in YYYYMMDD format
            end_date: End date in YYYYMMDD format
            limit: Maximum number of results

        Returns:
            List of snapshot dicts with keys: timestamp, original, statuscode, mimetype
        """
        self._respect_rate_limit()

        params = {
            "url": url,
            "output": "json",
            "fl": "timestamp,original,statuscode,mimetype",
            "filter": "statuscode:200",
            "filter": "mimetype:text/html",
            "limit": limit,
        }
        if start_date:
            params["from"] = start_date
        if end_date:
            params["to"] = end_date

        try:
            resp = self.session.get(WAYBACK_CDX_URL, params=params, timeout=60)
            resp.raise_for_status()
            data = resp.json()
            # First row is headers
            if len(data) <= 1:
                return []
            headers = data[0]
            return [dict(zip(headers, row)) for row in data[1:]]
        except Exception as e:
            logger.error(f"CDX API error for {url}: {e}")
            return []

    def get_article_snapshots(self, domain: str, path_pattern: str = "*",
                               start_year: int = 1999, end_year: int = 2010,
                               samples_per_month: int = 1) -> list[dict]:
        """Get sampled snapshots for a domain over a date range.

        Args:
            domain: e.g., "timesofindia.indiatimes.com"
            path_pattern: URL path pattern, e.g., "/news/*"
            start_year: Start year
            end_year: End year
            samples_per_month: Number of snapshots to keep per month

        Returns:
            List of snapshot dicts
        """
        all_snapshots = []

        for year in range(start_year, end_year + 1):
            for month in range(1, 13):
                start = f"{year}{month:02d}01"
                if month == 12:
                    end = f"{year}1231"
                else:
                    end = f"{year}{month+1:02d}01"

                url = f"{domain}/{path_pattern}"
                snapshots = self.get_snapshots(url, start, end)

                if snapshots:
                    # Sample: keep first N snapshots of the month
                    sampled = snapshots[:samples_per_month]
                    all_snapshots.extend(sampled)
                    logger.info(f"Found {len(snapshots)} snapshots for {domain} {year}-{month:02d}, kept {len(sampled)}")

        return all_snapshots

    def fetch_snapshot(self, timestamp: str, original_url: str) -> Optional[str]:
        """Fetch a specific snapshot from the Wayback Machine.

        Args:
            timestamp: Wayback timestamp (YYYYMMDDhhmmss)
            original_url: The original URL

        Returns:
            HTML content or None
        """
        self._respect_rate_limit()

        wayback_url = f"https://web.archive.org/web/{timestamp}/{original_url}"
        try:
            resp = self.session.get(wayback_url, timeout=30)
            resp.raise_for_status()
            return resp.text
        except Exception as e:
            logger.error(f"Failed to fetch snapshot {wayback_url}: {e}")
            return None

    def fetch_latest_snapshot(self, url: str) -> Optional[tuple[str, str]]:
        """Fetch the latest available snapshot for a URL.

        Returns:
            Tuple of (timestamp, html) or None
        """
        self._respect_rate_limit()

        # Use the "latest" redirect
        wayback_url = f"https://web.archive.org/web/{url}"
        try:
            resp = self.session.get(wayback_url, timeout=30, allow_redirects=True)
            resp.raise_for_status()

            # Extract timestamp from the redirected URL
            match = re.search(r"/web/(\d{14})/", resp.url)
            if match:
                timestamp = match.group(1)
                return (timestamp, resp.text)
            return None
        except Exception as e:
            logger.error(f"Failed to fetch latest snapshot for {url}: {e}")
            return None

    def scrape_outlet_archive(self, outlet_slug: str, domain: str,
                               start_year: int = 1999, end_year: int = 2010,
                               samples_per_month: int = 1) -> dict:
        """Scrape archived articles for an outlet from Wayback Machine.

        Args:
            outlet_slug: Outlet slug (must match database)
            domain: Domain to scrape
            start_year: Start year for archive
            end_year: End year for archive
            samples_per_month: Snapshots per month to sample

        Returns:
            Stats dict
        """
        stats = {"found": 0, "new": 0, "duplicate": 0, "error": 0}

        outlet = self.db.get_outlet_by_slug(outlet_slug)
        if not outlet:
            logger.error(f"Outlet '{outlet_slug}' not found")
            return stats
        outlet_id = outlet["outlet_id"]

        # Get snapshots
        snapshots = self.get_article_snapshots(
            domain, "*", start_year, end_year, samples_per_month
        )
        stats["found"] = len(snapshots)
        logger.info(f"Found {len(snapshots)} snapshots for {outlet_slug}")

        for snapshot in snapshots:
            try:
                url = snapshot["original"]
                timestamp = snapshot["timestamp"]

                # Check if already exists
                if self.db.article_exists(url, outlet_id):
                    stats["duplicate"] += 1
                    continue

                # Fetch snapshot
                html = self.fetch_snapshot(timestamp, url)
                if not html:
                    stats["error"] += 1
                    continue

                # Extract article
                extracted = self.extractor.extract(html, url)
                if not extracted.get("body_text") or len(extracted["body_text"]) < 100:
                    stats["error"] += 1
                    continue

                # Parse date from timestamp
                date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

                # Insert article
                article = {
                    "canonical_url": url,
                    "outlet_id": outlet_id,
                    "title": extracted.get("title"),
                    "author": extracted.get("author"),
                    "published_date": extracted.get("published_date") or date_str,
                    "published_date_precision": "day",
                    "section": extracted.get("section"),
                    "article_type": extracted.get("article_type", "news"),
                    "body_text": extracted.get("body_text"),
                    "body_html": html,
                    "language": extracted.get("language", "en"),
                    "word_count": extracted.get("word_count"),
                    "source_type": "wayback",
                    "wayback_timestamp": timestamp,
                }

                article_id = self.db.insert_article(article)
                if article_id:
                    stats["new"] += 1
                    self.db.insert_provenance(
                        article_id, url, "wayback",
                        crawl_id=timestamp,
                        parser_version="1.0"
                    )
                    if stats["new"] % 50 == 0:
                        logger.info(f"[{outlet_slug}] Wayback: {stats['new']} new articles")
                else:
                    stats["duplicate"] += 1

            except Exception as e:
                stats["error"] += 1
                logger.error(f"Error processing snapshot: {e}")

        logger.info(f"[{outlet_slug}] Wayback complete: {stats}")
        return stats

    def scrape_url_from_wayback(self, url: str, outlet_id: int,
                                 timestamp: str = None) -> Optional[int]:
        """Scrape a single URL from the Wayback Machine.

        Args:
            url: The URL to fetch
            outlet_id: The outlet_id for the article
            timestamp: Specific timestamp, or None for latest

        Returns:
            article_id if successful, None otherwise
        """
        if self.db.article_exists(url, outlet_id):
            return None

        if timestamp:
            html = self.fetch_snapshot(timestamp, url)
        else:
            result = self.fetch_latest_snapshot(url)
            if not result:
                return None
            timestamp, html = result

        if not html:
            return None

        extracted = self.extractor.extract(html, url)
        if not extracted.get("body_text") or len(extracted["body_text"]) < 100:
            return None

        date_str = f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}"

        article = {
            "canonical_url": url,
            "outlet_id": outlet_id,
            "title": extracted.get("title"),
            "author": extracted.get("author"),
            "published_date": extracted.get("published_date") or date_str,
            "published_date_precision": "day",
            "section": extracted.get("section"),
            "article_type": extracted.get("article_type", "news"),
            "body_text": extracted.get("body_text"),
            "body_html": html,
            "language": extracted.get("language", "en"),
            "word_count": extracted.get("word_count"),
            "source_type": "wayback",
            "wayback_timestamp": timestamp,
        }

        article_id = self.db.insert_article(article)
        if article_id:
            self.db.insert_provenance(article_id, url, "wayback",
                                       crawl_id=timestamp, parser_version="1.0")
        return article_id
