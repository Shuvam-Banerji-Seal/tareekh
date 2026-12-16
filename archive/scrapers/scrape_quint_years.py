"""Scrape The Quint (thequint.com) articles from 2016-2025 using their API."""

import sqlite3
import requests
import time
import re
import logging
from datetime import datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
OUTLET_ID = 21
BASE_URL = "https://www.thequint.com"
API_URL = f"{BASE_URL}/api/stories"
RATE_LIMIT = 1.5

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36",
    "Accept": "application/json",
}


def get_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def fetch_stories(session, offset=0, limit=50):
    time.sleep(RATE_LIMIT)
    try:
        resp = session.get(API_URL, params={"offset": offset, "limit": limit}, timeout=30)
        if resp.status_code == 200:
            return resp.json()
    except Exception as e:
        logger.debug(f"API error: {e}")
    return None


def extract_body_from_cards(story):
    body_parts = []
    cards = story.get("cards", [])
    for card in cards:
        elements = card.get("story-elements", [])
        for elem in elements:
            if elem.get("type") == "text":
                text = elem.get("text") or elem.get("description") or ""
                if text:
                    text = re.sub(r'<[^>]+>', ' ', text)
                    text = re.sub(r'\s+', ' ', text).strip()
                    if len(text) > 20:
                        body_parts.append(text)
    return " ".join(body_parts)


def extract_story_data(story):
    data = {}
    data["title"] = story.get("headline") or story.get("seo", {}).get("meta-title")
    data["author"] = story.get("author-name")
    if not data["author"]:
        authors = story.get("authors", [])
        if authors and isinstance(authors, list) and len(authors) > 0:
            data["author"] = authors[0].get("name")

    sections = story.get("sections", [])
    if sections and isinstance(sections, list) and len(sections) > 0:
        data["section"] = sections[0].get("name") or sections[0].get("slug", "").split("/")[-1]

    for date_field in ["published-at", "first-published-at", "updated-at"]:
        ts = story.get(date_field)
        if ts and isinstance(ts, (int, float)) and ts > 1000000000:
            data["published_date"] = datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d")
            data["_year"] = datetime.fromtimestamp(ts / 1000).year
            break

    data["body_text"] = extract_body_from_cards(story)
    data["word_count"] = len(data["body_text"].split()) if data["body_text"] else 0

    slug = story.get("slug") or story.get("custom-slug")
    if slug:
        data["canonical_url"] = f"{BASE_URL}/{slug}"
    else:
        data["canonical_url"] = story.get("canonical-url") or story.get("url")

    return data


def article_exists(conn, url):
    if not url:
        return True
    row = conn.execute("SELECT 1 FROM articles WHERE canonical_url = ?", (url,)).fetchone()
    return row is not None


def insert_article(conn, data):
    url = data.get("canonical_url")
    body = data.get("body_text")
    if not url or not body or len(body) < 100:
        return False
    try:
        conn.execute(
            """INSERT INTO articles (canonical_url, outlet_id, published_date, published_date_precision,
               title, author, section, article_type, body_text, source_type, language, word_count,
               is_complete, collection_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (url, OUTLET_ID, data.get("published_date"), "day",
             data.get("title"), data.get("author"), data.get("section"), "news",
             body, "direct_scrape", "en", data.get("word_count"),
             1, datetime.utcnow().isoformat())
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert error: {e}")
        return False


def main():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    session = get_session()
    stats = {"found": 0, "new": 0, "skipped": 0, "errors": 0}

    # Start from high offset to get older articles, work backwards
    max_offset = 20000
    limit = 50
    empty_count = 0
    consecutive_old = 0

    logger.info("Starting The Quint API scraper (reverse chronological)...")

    for offset in range(0, max_offset, limit):
        logger.info(f"Fetching offset={offset}...")
        stories = fetch_stories(session, offset=offset, limit=limit)

        if not stories:
            empty_count += 1
            if empty_count >= 5:
                logger.info("5 empty responses, stopping")
                break
            continue

        if isinstance(stories, dict):
            story_list = stories.get("stories", [])
        elif isinstance(stories, list):
            story_list = stories
        else:
            empty_count += 1
            continue

        if not story_list:
            empty_count += 1
            if empty_count >= 5:
                logger.info("5 empty responses, stopping")
                break
            continue

        empty_count = 0
        stats["found"] += len(story_list)

        for story in story_list:
            data = extract_story_data(story)
            url = data.get("canonical_url")
            year = data.get("_year")

            if year and (year < 2016 or year > 2025):
                stats["skipped"] += 1
                consecutive_old += 1
                continue

            consecutive_old = 0

            if article_exists(conn, url):
                stats["skipped"] += 1
                continue

            if insert_article(conn, data):
                stats["new"] += 1
                if stats["new"] % 50 == 0:
                    logger.info(f"  Progress: {stats['new']} new articles")
            else:
                stats["errors"] += 1

        # If we've hit many consecutive 2026 articles, we've passed the 2016-2025 range
        if consecutive_old > 100:
            logger.info(f"Hit {consecutive_old} consecutive non-2016-2025 articles, stopping")
            break

    total = conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id = ?", (OUTLET_ID,)).fetchone()[0]
    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {stats['new']} new articles inserted")
    logger.info(f"  Found: {stats['found']}, Skipped: {stats['skipped']}, Errors: {stats['errors']}")
    logger.info(f"  Total Quint articles in DB: {total}")

    conn.close()


if __name__ == "__main__":
    main()
