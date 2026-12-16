"""Article extraction using trafilatura with outlet-specific fallbacks."""

import re
import logging
from typing import Optional
from datetime import datetime

import trafilatura
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class ArticleExtractor:
    """Extract article content from HTML."""

    def __init__(self):
        self._trafilatura_config = trafilatura.settings.use_config()
        self._trafilatura_config.set("DEFAULT", "MIN_OUTPUT_SIZE", "100")
        self._trafilatura_config.set("DEFAULT", "MIN_EXTRACTED_SIZE", "100")

    def extract(self, html: str, url: str = None) -> dict:
        """Extract article fields from HTML.

        Returns dict with keys: title, body_text, author, published_date, etc.
        """
        result = {}

        # Use trafilatura for main extraction
        extracted = trafilatura.extract(
            html,
            config=self._trafilatura_config,
            include_comments=False,
            include_tables=True,
            include_links=False,
            output_format="txt",
            url=url,
            with_metadata=True,
        )

        if not extracted:
            logger.warning(f"Trafilatura extraction failed for {url}")
            return self._fallback_extract(html, url)

        # Extract metadata from trafilatura
        metadata = trafilatura.extract(
            html,
            config=self._trafilatura_config,
            output_format="json",
            url=url,
        )

        if metadata:
            import json
            try:
                meta = json.loads(metadata)
                result["title"] = meta.get("title")
                result["author"] = meta.get("author")
                result["published_date"] = meta.get("date")
                result["body_text"] = meta.get("text", extracted)
            except (json.JSONDecodeError, TypeError):
                result["body_text"] = extracted
        else:
            result["body_text"] = extracted

        # Fallback title extraction
        if not result.get("title"):
            result["title"] = self._extract_title(html)

        # Fallback author extraction
        if not result.get("author"):
            result["author"] = self._extract_author(html)

        # Fallback date extraction
        if not result.get("published_date"):
            result["published_date"] = self._extract_date(html)

        # Extract section/category
        result["section"] = self._extract_section(html, url)

        # Determine article type
        result["article_type"] = self._classify_type(html, url, result)

        # Language detection
        result["language"] = self._detect_language(result.get("body_text", ""))

        # Word count
        if result.get("body_text"):
            result["word_count"] = len(result["body_text"].split())

        return result

    def _fallback_extract(self, html: str, url: str = None) -> dict:
        """Fallback extraction using BeautifulSoup when trafilatura fails."""
        soup = BeautifulSoup(html, "lxml")
        result = {}

        # Title
        result["title"] = self._extract_title(html)

        # Body text - try common article containers
        for selector in [
            "article", ".article-body", ".story-content", ".content",
            ".post-content", ".entry-content", "#article-body",
            "[itemprop='articleBody']", ".article__body"
        ]:
            container = soup.select_one(selector)
            if container:
                # Remove unwanted elements
                for tag in container.select("script, style, .ad, .advertisement, .social-share"):
                    tag.decompose()
                result["body_text"] = container.get_text(separator="\n", strip=True)
                break

        if not result.get("body_text"):
            # Last resort: get all <p> tags
            paragraphs = soup.find_all("p")
            if paragraphs:
                result["body_text"] = "\n\n".join(p.get_text(strip=True) for p in paragraphs)

        # Author
        result["author"] = self._extract_author(html)

        # Date
        result["published_date"] = self._extract_date(html)

        # Section
        result["section"] = self._extract_section(html, url)

        # Article type
        result["article_type"] = self._classify_type(html, url, result)

        # Language
        result["language"] = self._detect_language(result.get("body_text", ""))

        # Word count
        if result.get("body_text"):
            result["word_count"] = len(result["body_text"].split())

        return result

    def _extract_title(self, html: str) -> Optional[str]:
        """Extract article title from HTML."""
        soup = BeautifulSoup(html, "lxml")

        # Try og:title first (most reliable)
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            return og["content"].strip()

        # Try h1
        h1 = soup.find("h1")
        if h1:
            return h1.get_text(strip=True)

        # Try title tag
        title = soup.find("title")
        if title:
            # Remove site name suffix
            text = title.get_text(strip=True)
            for sep in [" | ", " - ", " :: ", " — "]:
                if sep in text:
                    text = text.split(sep)[0].strip()
            return text

        return None

    def _extract_author(self, html: str) -> Optional[str]:
        """Extract author name from HTML."""
        soup = BeautifulSoup(html, "lxml")

        # Try meta tags
        for meta_name in ["author", "article:author", "sailthru.author"]:
            meta = soup.find("meta", attrs={"name": meta_name}) or \
                   soup.find("meta", property=meta_name)
            if meta and meta.get("content"):
                return meta["content"].strip()

        # Try structured data
        author_meta = soup.find("meta", attrs={"name": "author"})
        if author_meta and author_meta.get("content"):
            return author_meta["content"].strip()

        # Try common author selectors
        for selector in [
            ".author", ".byline", "[rel='author']", ".writer",
            ".article-author", ".story-byline", "[itemprop='author']"
        ]:
            el = soup.select_one(selector)
            if el:
                text = el.get_text(strip=True)
                # Clean up common prefixes
                for prefix in ["By ", "by ", "BY ", "Written by ", "Author: "]:
                    if text.startswith(prefix):
                        text = text[len(prefix):]
                if text and len(text) < 100:  # Sanity check
                    return text.strip()

        return None

    def _extract_date(self, html: str) -> Optional[str]:
        """Extract publication date from HTML."""
        soup = BeautifulSoup(html, "lxml")

        # Try meta tags first
        for meta_name in [
            "article:published_time", "datePublished", "publish-date",
            "date", "sailthru.date", "og:article:published_time"
        ]:
            meta = soup.find("meta", property=meta_name) or \
                   soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                return self._normalize_date(meta["content"])

        # Try time element
        time_el = soup.find("time", attrs={"datetime": True})
        if time_el:
            return self._normalize_date(time_el["datetime"])

        # Try JSON-LD
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                import json
                data = json.loads(script.string)
                if isinstance(data, dict):
                    date = data.get("datePublished") or data.get("dateCreated")
                    if date:
                        return self._normalize_date(date)
                elif isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            date = item.get("datePublished") or item.get("dateCreated")
                            if date:
                                return self._normalize_date(date)
            except (json.JSONDecodeError, TypeError):
                continue

        return None

    def _normalize_date(self, date_str: str) -> Optional[str]:
        """Normalize date string to ISO format."""
        if not date_str:
            return None

        import dateparser
        try:
            parsed = dateparser.parse(date_str)
            if parsed:
                return parsed.strftime("%Y-%m-%d")
        except Exception:
            pass

        # Try common formats
        for fmt in [
            "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S",
            "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y",
            "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d",
        ]:
            try:
                return datetime.strptime(date_str.strip(), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue

        return date_str[:10] if len(date_str) >= 10 else date_str

    def _extract_section(self, html: str, url: str = None) -> Optional[str]:
        """Extract section/category from HTML or URL."""
        soup = BeautifulSoup(html, "lxml")

        # Try meta tags
        for meta_name in ["section", "category", "article:section"]:
            meta = soup.find("meta", property=meta_name) or \
                   soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                return meta["content"].strip()

        # Try breadcrumb
        breadcrumb = soup.select_one("[itemtype='http://schema.org/BreadcrumbList']")
        if breadcrumb:
            items = breadcrumb.select("[itemprop='name']")
            if len(items) > 1:
                return items[1].get_text(strip=True)

        # Extract from URL
        if url:
            from urllib.parse import urlparse
            path = urlparse(url).path
            parts = [p for p in path.split("/") if p]
            # Common section patterns: /section/article-slug
            if len(parts) >= 2:
                candidate = parts[0].replace("-", " ").title()
                if len(candidate) < 30:  # Sanity check
                    return candidate

        return None

    def _classify_type(self, html: str, url: str = None, content: dict = None) -> str:
        """Classify article type."""
        soup = BeautifulSoup(html, "lxml")

        # Check meta tags
        for meta_name in ["article:type", "type", "sailthru.type"]:
            meta = soup.find("meta", property=meta_name) or \
                   soup.find("meta", attrs={"name": meta_name})
            if meta and meta.get("content"):
                val = meta["content"].lower()
                if "opinion" in val or "editorial" in val:
                    return "opinion"
                if "interview" in val:
                    return "interview"

        # Check URL patterns
        if url:
            url_lower = url.lower()
            if any(kw in url_lower for kw in ["/opinion", "/editorial", "/column", "/blog"]):
                return "opinion"
            if "/interview" in url_lower:
                return "interview"
            if "/analysis" in url_lower:
                return "analysis"

        # Check title/content patterns
        title = (content or {}).get("title", "").lower()
        if "opinion" in title or "editorial" in title:
            return "opinion"
        if "interview" in title:
            return "interview"

        return "news"

    def _detect_language(self, text: str) -> str:
        """Detect language of text."""
        if not text or len(text) < 50:
            return "en"
        try:
            from langdetect import detect
            return detect(text[:1000])
        except Exception:
            return "en"
