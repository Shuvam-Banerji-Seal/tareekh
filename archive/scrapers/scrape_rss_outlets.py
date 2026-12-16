#!/usr/bin/env python3
"""Scrape articles from RSS feeds for multiple outlets.
Saves to JSON files for later import into the database."""

import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import feedparser
import requests
import trafilatura

DATA_DIR = Path("data/rss_scraped")
DATA_DIR.mkdir(parents=True, exist_ok=True)

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
RATE_LIMIT = 2  # seconds between requests
MAX_ARTICLES_PER_OUTLET = 200  # limit per outlet to keep runs manageable

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# RSS feeds for each outlet
OUTLET_FEEDS = {
    "toi": {
        "name": "Times of India",
        "feeds": [
            "https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
            "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms",  # India
            "https://timesofindia.indiatimes.com/rssfeeds/4719161.cms",  # World
            "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms",  # Business
        ],
    },
    "the_hindu": {
        "name": "The Hindu",
        "feeds": [
            "https://www.thehindu.com/news/feeder/default.rss",
            "https://www.thehindu.com/opinion/feeder/default.rss",
            "https://www.thehindu.com/business/feeder/default.rss",
        ],
    },
    "ndtv": {
        "name": "NDTV",
        "feeds": [
            "https://feeds.feedburner.com/ndtvnews-top-stories",
            "https://feeds.feedburner.com/ndtvnews-latest",
            "https://feeds.feedburner.com/NdtvNews-India",
        ],
    },
    "hindustan_times": {
        "name": "Hindustan Times",
        "feeds": [
            "https://www.hindustantimes.com/feeds/rss/india-news/rssfeed.xml",
            "https://www.hindustantimes.com/feeds/rss/world-news/rssfeed.xml",
            "https://www.hindustantimes.com/feeds/rss/business/rssfeed.xml",
        ],
    },
    "economic_times": {
        "name": "Economic Times",
        "feeds": [
            "https://economictimes.indiatimes.com/rssfeedstopstories.cms",
            "https://economictimes.indiatimes.com/rssfeeds/1977021501.cms",  # Economy
            "https://economictimes.indiatimes.com/rssfeeds/2146842.cms",  # Markets
        ],
    },
    "india_today": {
        "name": "India Today",
        "feeds": [
            "https://www.indiatoday.in/rss/home",
            "https://www.indiatoday.in/rss/india",
            "https://www.indiatoday.in/rss/world",
        ],
    },
    "aaj_tak": {
        "name": "Aaj Tak",
        "feeds": [
            "https://www.aajtak.in/rss",
        ],
    },
    "abp": {
        "name": "ABP News",
        "feeds": [
            "https://news.abplive.com/feed",
        ],
    },
}


def extract_article(html, url):
    """Extract article content using trafilatura."""
    result = {}
    metadata = trafilatura.extract(
        html,
        output_format="json",
        url=url,
        include_comments=False,
        include_tables=True,
        include_links=False,
    )
    if metadata:
        try:
            meta = json.loads(metadata)
            result["title"] = meta.get("title")
            result["author"] = meta.get("author")
            result["published_date"] = meta.get("date")
            result["body_text"] = meta.get("text")
            result["sitename"] = meta.get("sitename")
        except (json.JSONDecodeError, TypeError):
            pass
    if not result.get("body_text"):
        result["body_text"] = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=True,
            include_links=False,
            url=url,
        )
    if not result.get("body_text") or len(result["body_text"]) < 100:
        return None
    return result


def parse_date(date_str):
    """Try to parse a date string into ISO format."""
    if not date_str:
        return None, None
    # feedparser's time struct
    if hasattr(date_str, "tm_year"):
        try:
            return f"{date_str.tm_year}-{date_str.tm_mon:02d}-{date_str.tm_mday:02d}", "day"
        except:
            return None, None
    # Try common formats
    for fmt in [
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S%z",
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S %Z",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        "%d %b %Y",
        "%d %B %Y",
        "%B %d, %Y",
    ]:
        try:
            dt = datetime.strptime(str(date_str).strip(), fmt)
            return dt.strftime("%Y-%m-%d"), "day"
        except ValueError:
            continue
    # Try just year-month
    m = re.match(r"(\d{4})-(\d{2})", str(date_str))
    if m:
        return f"{m.group(1)}-{m.group(2)}-15", "month"
    return None, None


def scrape_outlet(outlet_slug, config, session, max_articles=MAX_ARTICLES_PER_OUTLET):
    """Scrape articles from an outlet's RSS feeds."""
    articles = []
    seen_urls = set()

    for feed_url in config["feeds"]:
        try:
            resp = session.get(feed_url, timeout=30)
            if resp.status_code != 200:
                logger.warning(f"Feed {feed_url}: HTTP {resp.status_code}")
                continue
            feed = feedparser.parse(resp.text)
        except Exception as e:
            logger.error(f"Feed {feed_url}: {e}")
            continue

        for entry in feed.entries:
            url = entry.get("link")
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)

            # Extract date from RSS entry
            pub_date = entry.get("published_parsed") or entry.get("updated_parsed")
            date_str, precision = parse_date(pub_date) if pub_date else (None, None)
            if not date_str:
                date_str, precision = parse_date(
                    entry.get("published") or entry.get("updated")
                )

            # Get title from RSS
            rss_title = entry.get("title", "").strip()

            articles.append(
                {
                    "url": url,
                    "rss_title": rss_title,
                    "rss_date": date_str,
                    "rss_date_precision": precision,
                    "rss_author": entry.get("author"),
                }
            )

            if len(articles) >= max_articles:
                break
        if len(articles) >= max_articles:
            break

    logger.info(f"[{outlet_slug}] Found {len(articles)} URLs from RSS")

    # Now fetch full articles, saving incrementally
    full_articles = []
    for i, art in enumerate(articles):
        if i > 0 and i % 25 == 0:
            logger.info(f"[{outlet_slug}] Progress: {i}/{len(articles)} fetched, {len(full_articles)} good")
            # Save incrementally
            if full_articles:
                save_articles(outlet_slug, full_articles)

        time.sleep(RATE_LIMIT)
        try:
            resp = session.get(art["url"], timeout=30)
            if resp.status_code != 200:
                continue
            extracted = extract_article(resp.text, art["url"])
            if not extracted:
                continue

            body = extracted.get("body_text", "")
            date_str = extracted.get("published_date") or art["rss_date"]
            precision = "day"
            if not extracted.get("published_date") and art["rss_date_precision"]:
                precision = art["rss_date_precision"]

            # Parse extracted date
            if extracted.get("published_date"):
                parsed, parsed_precision = parse_date(extracted["published_date"])
                if parsed:
                    date_str = parsed
                    precision = parsed_precision

            full_articles.append(
                {
                    "canonical_url": art["url"],
                    "title": extracted.get("title") or art["rss_title"],
                    "author": extracted.get("author") or art["rss_author"],
                    "published_date": date_str,
                    "published_date_precision": precision,
                    "body_text": body,
                    "body_html": resp.text[:50000],  # cap HTML size
                    "language": "en",
                    "word_count": len(body.split()),
                    "content_hash": sha256(body.encode()).hexdigest(),
                    "source_type": "rss",
                    "outlet_slug": outlet_slug,
                    "collection_date": datetime.now().isoformat(),
                }
            )
        except Exception as e:
            logger.debug(f"Error fetching {art['url']}: {e}")

    # Final save
    if full_articles:
        save_articles(outlet_slug, full_articles)

    return full_articles


def save_articles(outlet_slug, articles):
    """Save articles to a JSON file."""
    outfile = DATA_DIR / f"{outlet_slug}.json"
    # Merge with existing if present
    existing = []
    if outfile.exists():
        try:
            with open(outfile) as f:
                existing = json.load(f)
        except:
            pass
    # Dedup by URL
    seen = {a["canonical_url"] for a in existing}
    new_count = 0
    for art in articles:
        if art["canonical_url"] not in seen:
            existing.append(art)
            seen.add(art["canonical_url"])
            new_count += 1
    with open(outfile, "w") as f:
        json.dump(existing, f, indent=2, default=str)
    logger.info(f"[{outlet_slug}] Saved {new_count} new articles ({len(existing)} total) to {outfile}")
    return new_count


def main():
    # Allow specifying outlets as arguments
    if len(sys.argv) > 1:
        outlets = sys.argv[1:]
    else:
        outlets = list(OUTLET_FEEDS.keys())

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    total_new = 0
    for outlet_slug in outlets:
        if outlet_slug not in OUTLET_FEEDS:
            logger.warning(f"Unknown outlet: {outlet_slug}")
            continue
        logger.info(f"=== Scraping {outlet_slug} ({OUTLET_FEEDS[outlet_slug]['name']}) ===")
        try:
            articles = scrape_outlet(outlet_slug, OUTLET_FEEDS[outlet_slug], session)
            new = save_articles(outlet_slug, articles)
            total_new += new
            logger.info(f"[{outlet_slug}] Done: {new} new articles")
        except Exception as e:
            logger.error(f"[{outlet_slug}] FAILED: {e}")

    logger.info(f"=== Total: {total_new} new articles ===")


if __name__ == "__main__":
    main()
