"""Configuration management for the Indian News Database project."""

import os
from pathlib import Path

# Project root
PROJECT_ROOT = Path(__file__).parent.parent

# Database
DB_PATH = PROJECT_ROOT / "data" / "news.db"

# Directories
RAW_DIR = PROJECT_ROOT / "data" / "raw"
EXPORTS_DIR = PROJECT_ROOT / "data" / "exports"
LOGS_DIR = PROJECT_ROOT / "data" / "logs"

# Scraping defaults
DEFAULT_RATE_LIMIT = 2.0  # seconds between requests
DEFAULT_MAX_RETRIES = 3
DEFAULT_TIMEOUT = 30  # seconds

# User agents for rotation
USER_AGENTS = [
    "IndianNewsResearch/1.0 (Academic Research; contact@example.com)",
    "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
]

# Wayback Machine
WAYBACK_CDX_URL = "http://web.archive.org/cdx/search/cdx"

# Common Crawl
CC_INDEX_URL = "https://index.commoncrawl.org"

# GDELT
GDELT_BASE_URL = "https://api.gdeltproject.org/api/v2"

# NewsAPI (requires API key)
NEWSAPI_KEY = os.environ.get("NEWSAPI_KEY", "")

# Analysis
ALIGNMENT_DIMENSIONS = [
    "framing",
    "source_selection",
    "headlining",
    "amplification",
    "suppression",
    "whataboutery",
    "fact_distortion",
]

# Logging
LOG_FORMAT = "%(asctime)s [%(name)s] %(levelname)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
