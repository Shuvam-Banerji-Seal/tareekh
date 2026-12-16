"""Database abstraction layer for the Indian News Database."""

import sqlite3
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.config import DB_PATH, PROJECT_ROOT


class Database:
    """SQLite database manager."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or str(DB_PATH)
        self._conn = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    def init_schema(self):
        """Initialize database with schema."""
        schema_path = PROJECT_ROOT / "db" / "schema.sql"
        with open(schema_path) as f:
            self.conn.executescript(f.read())
        self.conn.commit()

    def seed_data(self):
        """Load seed data."""
        seed_path = PROJECT_ROOT / "db" / "seed.sql"
        with open(seed_path) as f:
            self.conn.executescript(f.read())
        self.conn.commit()

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    # --- Outlet methods ---

    def get_outlets(self) -> list[dict]:
        """Get all outlets."""
        rows = self.conn.execute("SELECT * FROM outlets ORDER BY scrape_priority").fetchall()
        return [dict(r) for r in rows]

    def get_outlet_by_slug(self, slug: str) -> Optional[dict]:
        """Get outlet by slug."""
        row = self.conn.execute("SELECT * FROM outlets WHERE slug = ?", (slug,)).fetchone()
        return dict(row) if row else None

    # --- Article methods ---

    def article_exists(self, canonical_url: str, outlet_id: int) -> bool:
        """Check if article already exists by URL + outlet."""
        row = self.conn.execute(
            "SELECT 1 FROM articles WHERE canonical_url = ? AND outlet_id = ?",
            (canonical_url, outlet_id)
        ).fetchone()
        return row is not None

    def article_exists_by_hash(self, content_hash: str) -> bool:
        """Check if article exists by content hash (for dedup)."""
        row = self.conn.execute(
            "SELECT 1 FROM articles WHERE content_hash = ?",
            (content_hash,)
        ).fetchone()
        return row is not None

    def insert_article(self, article: dict) -> Optional[int]:
        """Insert a new article. Returns article_id or None if duplicate."""
        # Check for URL duplicate
        if self.article_exists(article.get("canonical_url"), article.get("outlet_id")):
            return None

        # Compute content hash if not provided
        if not article.get("content_hash") and article.get("body_text"):
            article["content_hash"] = self._compute_hash(article["body_text"])

        # Check for content hash duplicate
        if article.get("content_hash") and self.article_exists_by_hash(article["content_hash"]):
            return None

        # Set defaults
        article.setdefault("collection_date", datetime.utcnow().isoformat())
        article.setdefault("is_complete", 1)
        if article.get("body_text") and not article.get("word_count"):
            article["word_count"] = len(article["body_text"].split())
        if article.get("word_count") and not article.get("quality_score"):
            article["quality_score"] = self._compute_quality(article)

        # Insert
        fields = [
            "canonical_url", "content_hash", "outlet_id", "published_date",
            "published_date_precision", "title", "subtitle", "author",
            "section", "article_type", "body_text", "body_html",
            "source_type", "collection_date", "wayback_timestamp",
            "language", "word_count", "is_complete", "quality_score"
        ]
        values = [article.get(f) for f in fields]
        placeholders = ", ".join(["?"] * len(fields))
        field_names = ", ".join(fields)

        try:
            cursor = self.conn.execute(
                f"INSERT INTO articles ({field_names}) VALUES ({placeholders})",
                values
            )
            self.conn.commit()
            return cursor.lastrowid
        except sqlite3.IntegrityError:
            return None

    def bulk_insert_articles(self, articles: list[dict]) -> dict:
        """Insert multiple articles. Returns stats."""
        stats = {"new": 0, "duplicate": 0, "error": 0}
        for article in articles:
            try:
                result = self.insert_article(article)
                if result:
                    stats["new"] += 1
                else:
                    stats["duplicate"] += 1
            except Exception as e:
                stats["error"] += 1
        return stats

    # --- Job tracking ---

    def create_job(self, outlet_id: int, job_type: str, config: dict = None) -> int:
        """Create a new scrape job."""
        cursor = self.conn.execute(
            """INSERT INTO scrape_jobs (outlet_id, job_type, status, started_at, config_snapshot)
               VALUES (?, ?, 'running', ?, ?)""",
            (outlet_id, job_type, datetime.utcnow().isoformat(), str(config) if config else None)
        )
        self.conn.commit()
        return cursor.lastrowid

    def update_job(self, job_id: int, **kwargs):
        """Update job fields."""
        allowed = [
            "status", "completed_at", "articles_found", "articles_new",
            "articles_duplicate", "articles_error", "error_message",
            "last_url", "last_page"
        ]
        updates = []
        values = []
        for k, v in kwargs.items():
            if k in allowed:
                updates.append(f"{k} = ?")
                values.append(v)
        if not updates:
            return
        values.append(job_id)
        self.conn.execute(
            f"UPDATE scrape_jobs SET {', '.join(updates)} WHERE job_id = ?",
            values
        )
        self.conn.commit()

    def complete_job(self, job_id: int, stats: dict = None):
        """Mark job as completed."""
        kwargs = {"status": "completed", "completed_at": datetime.utcnow().isoformat()}
        if stats:
            kwargs.update(stats)
        self.update_job(job_id, **kwargs)

    def fail_job(self, job_id: int, error: str):
        """Mark job as failed."""
        self.update_job(job_id, status="failed", error_message=error)

    # --- Provenance ---

    def insert_provenance(self, article_id: int, source_url: str, source_type: str,
                          crawl_id: str = None, response_code: int = None,
                          content_type: str = None, parser_version: str = None):
        """Record provenance for an article."""
        self.conn.execute(
            """INSERT OR IGNORE INTO provenance
               (article_id, source_url, source_type, crawl_id, raw_response_code,
                content_type, fetched_at, parser_version)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (article_id, source_url, source_type, crawl_id, response_code,
             content_type, datetime.utcnow().isoformat(), parser_version)
        )
        self.conn.commit()

    # --- Politician methods ---

    def insert_politician(self, politician: dict) -> Optional[int]:
        """Insert a new politician. Returns politician_id or None if duplicate."""
        # Normalize name
        if politician.get("name") and not politician.get("canonical_name"):
            politician["canonical_name"] = self._normalize_name(politician["name"])

        fields = [
            "name", "canonical_name", "gender", "date_of_birth", "education",
            "profession", "position", "constituency", "party", "state",
            "term_start", "term_end", "source", "source_id"
        ]
        values = [politician.get(f) for f in fields]
        placeholders = ", ".join(["?"] * len(fields))
        field_names = ", ".join(fields)

        try:
            cursor = self.conn.execute(
                f"INSERT OR IGNORE INTO politicians ({field_names}) VALUES ({placeholders})",
                values
            )
            self.conn.commit()
            return cursor.lastrowid if cursor.lastrowid else None
        except sqlite3.IntegrityError:
            return None

    def insert_property(self, prop: dict) -> Optional[int]:
        """Insert property declaration for a politician."""
        fields = [
            "politician_id", "declaration_year", "declaration_type",
            "total_assets", "movable_assets", "immovable_assets",
            "total_liabilities", "asset_details", "liability_details",
            "source", "source_url"
        ]
        values = [prop.get(f) for f in fields]
        placeholders = ", ".join(["?"] * len(fields))
        field_names = ", ".join(fields)

        try:
            cursor = self.conn.execute(
                f"INSERT OR IGNORE INTO politician_properties ({field_names}) VALUES ({placeholders})",
                values
            )
            self.conn.commit()
            return cursor.lastrowid if cursor.lastrowid else None
        except sqlite3.IntegrityError:
            return None

    def insert_case(self, case: dict) -> Optional[int]:
        """Insert criminal/legal case for a politician."""
        fields = [
            "politician_id", "case_number", "court", "case_type", "case_status",
            "ipc_sections", "other_sections", "charges_summary",
            "fir_number", "police_station", "date_of_filing", "date_of_last_hearing",
            "verdict", "sentence", "source", "source_url"
        ]
        values = [case.get(f) for f in fields]
        placeholders = ", ".join(["?"] * len(fields))
        field_names = ", ".join(fields)

        try:
            cursor = self.conn.execute(
                f"INSERT OR IGNORE INTO politician_cases ({field_names}) VALUES ({placeholders})",
                values
            )
            self.conn.commit()
            return cursor.lastrowid if cursor.lastrowid else None
        except sqlite3.IntegrityError:
            return None

    def insert_election_result(self, result: dict) -> Optional[int]:
        """Insert election result."""
        fields = [
            "politician_id", "election_type", "election_year", "constituency",
            "state", "party", "votes_received", "vote_share", "position", "won",
            "winner_name", "winner_party", "margin", "source", "source_url"
        ]
        values = [result.get(f) for f in fields]
        placeholders = ", ".join(["?"] * len(fields))
        field_names = ", ".join(fields)

        try:
            cursor = self.conn.execute(
                f"INSERT OR IGNORE INTO election_results ({field_names}) VALUES ({placeholders})",
                values
            )
            self.conn.commit()
            return cursor.lastrowid if cursor.lastrowid else None
        except sqlite3.IntegrityError:
            return None

    def link_article_politician(self, article_id: int, politician_id: int,
                                 role: str = "mentioned", mention_count: int = 1):
        """Link an article to a politician."""
        self.conn.execute(
            """INSERT OR REPLACE INTO article_politicians
               (article_id, politician_id, role, mention_count)
               VALUES (?, ?, ?, ?)""",
            (article_id, politician_id, role, mention_count)
        )
        self.conn.commit()

    def get_politician_by_name(self, name: str) -> Optional[dict]:
        """Find politician by name (fuzzy match)."""
        normalized = self._normalize_name(name)
        row = self.conn.execute(
            "SELECT * FROM politicians WHERE canonical_name = ?",
            (normalized,)
        ).fetchone()
        return dict(row) if row else None

    def search_politicians(self, query: str, party: str = None, state: str = None) -> list[dict]:
        """Search politicians by name, optionally filtered by party/state."""
        sql = "SELECT * FROM politicians WHERE canonical_name LIKE ?"
        params = [f"%{self._normalize_name(query)}%"]

        if party:
            sql += " AND party = ?"
            params.append(party)
        if state:
            sql += " AND state = ?"
            params.append(state)

        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    # --- Stats ---

    def get_stats(self) -> dict:
        """Get database statistics."""
        total_articles = self.conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        total_politicians = self.conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
        total_cases = self.conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
        total_properties = self.conn.execute("SELECT COUNT(*) FROM politician_properties").fetchone()[0]

        by_outlet = self.conn.execute(
            """SELECT o.name, COUNT(a.article_id) as count
               FROM outlets o LEFT JOIN articles a ON o.outlet_id = a.outlet_id
               GROUP BY o.outlet_id ORDER BY count DESC"""
        ).fetchall()
        by_year = self.conn.execute(
            """SELECT SUBSTR(published_date, 1, 4) as year, COUNT(*) as count
               FROM articles WHERE year IS NOT NULL
               GROUP BY year ORDER BY year"""
        ).fetchall()
        by_party = self.conn.execute(
            """SELECT party, COUNT(*) as count FROM politicians
               WHERE party IS NOT NULL GROUP BY party ORDER BY count DESC"""
        ).fetchall()
        cases_by_status = self.conn.execute(
            """SELECT case_status, COUNT(*) as count FROM politician_cases
               GROUP BY case_status ORDER BY count DESC"""
        ).fetchall()

        return {
            "total_articles": total_articles,
            "total_politicians": total_politicians,
            "total_cases": total_cases,
            "total_properties": total_properties,
            "by_outlet": {r["name"]: r["count"] for r in by_outlet},
            "by_year": {r["year"]: r["count"] for r in by_year},
            "politicians_by_party": {r["party"]: r["count"] for r in by_party},
            "cases_by_status": {r["case_status"]: r["count"] for r in cases_by_status},
        }

    # --- Helpers ---

    @staticmethod
    def _normalize_name(name: str) -> str:
        """Normalize politician name for deduplication."""
        if not name:
            return ""
        # Lowercase, strip titles, collapse whitespace
        import re
        name = name.lower().strip()
        titles = ["shri", "smt", "dr", "mr", "mrs", "ms", "prof", "adv"]
        for title in titles:
            name = re.sub(rf"\b{title}\.?\s*", "", name)
        name = re.sub(r"\s+", " ", name).strip()
        return name

    @staticmethod
    def _compute_hash(text: str) -> str:
        """Compute SHA-256 hash of normalized text."""
        normalized = " ".join(text.lower().split())
        return hashlib.sha256(normalized.encode()).hexdigest()

    @staticmethod
    def _compute_quality(article: dict) -> float:
        """Compute quality score for an article."""
        score = 1.0
        wc = article.get("word_count", 0)

        if wc < 50:
            score -= 0.5
        elif wc < 150:
            score -= 0.2

        if not article.get("author"):
            score -= 0.1
        if article.get("published_date_precision") != "exact":
            score -= 0.2
        if not article.get("is_complete"):
            score -= 0.3

        atype = article.get("article_type")
        if atype in ("opinion", "editorial", "column"):
            score += 0.1

        return max(0.0, min(1.0, score))
