"""Pipeline orchestrator for coordinating scraping jobs."""

import logging
from datetime import datetime, timedelta

from src.db import Database
from src.scrapers.outlets.the_wire import TheWireScraper
from src.scrapers.wayback import WaybackScraper
from src.scrapers.myneta import MyNetaScraper

logger = logging.getLogger(__name__)


class Orchestrator:
    """Coordinates scraping jobs across outlets and sources."""

    def __init__(self, db_path: str = None):
        self.db = Database(db_path)
        self._scrapers = {}

    def get_scraper(self, outlet_slug: str):
        """Get or create a scraper for an outlet."""
        if outlet_slug not in self._scrapers:
            if outlet_slug == "the_wire":
                self._scrapers[outlet_slug] = TheWireScraper(self.db)
            # Add more outlets here as scrapers are implemented
            else:
                raise ValueError(f"No scraper implemented for '{outlet_slug}'")
        return self._scrapers[outlet_slug]

    def run_outlet_scrape(self, outlet_slug: str, start_date: str, end_date: str):
        """Run a full archive scrape for an outlet."""
        scraper = self.get_scraper(outlet_slug)
        outlet = self.db.get_outlet_by_slug(outlet_slug)
        if not outlet:
            logger.error(f"Outlet '{outlet_slug}' not found")
            return

        job_id = self.db.create_job(outlet["outlet_id"], "full_archive", {
            "outlet": outlet_slug,
            "start_date": start_date,
            "end_date": end_date,
        })

        try:
            stats = scraper.scrape_archive(start_date, end_date, job_id)
            logger.info(f"Completed {outlet_slug}: {stats}")
            return stats
        except Exception as e:
            self.db.fail_job(job_id, str(e))
            logger.error(f"Failed {outlet_slug}: {e}")
            raise

    def run_rss_scrape(self, outlet_slug: str):
        """Run RSS feed scrape for an outlet."""
        scraper = self.get_scraper(outlet_slug)
        outlet = self.db.get_outlet_by_slug(outlet_slug)
        if not outlet:
            return

        job_id = self.db.create_job(outlet["outlet_id"], "incremental", {
            "source": "rss"
        })

        try:
            stats = scraper.scrape_rss(job_id)
            logger.info(f"RSS {outlet_slug}: {stats}")
            return stats
        except Exception as e:
            self.db.fail_job(job_id, str(e))
            logger.error(f"RSS failed {outlet_slug}: {e}")
            raise

    def run_wayback_scrape(self, outlet_slug: str, domain: str,
                            start_year: int = 1999, end_year: int = 2010,
                            samples_per_month: int = 1):
        """Run Wayback Machine scrape for an outlet."""
        outlet = self.db.get_outlet_by_slug(outlet_slug)
        if not outlet:
            logger.error(f"Outlet '{outlet_slug}' not found")
            return

        job_id = self.db.create_job(outlet["outlet_id"], "wayback", {
            "domain": domain,
            "start_year": start_year,
            "end_year": end_year,
        })

        try:
            wayback = WaybackScraper(self.db)
            stats = wayback.scrape_outlet_archive(
                outlet_slug, domain, start_year, end_year, samples_per_month
            )
            self.db.complete_job(job_id, stats)
            logger.info(f"Wayback {outlet_slug}: {stats}")
            return stats
        except Exception as e:
            self.db.fail_job(job_id, str(e))
            logger.error(f"Wayback failed {outlet_slug}: {e}")
            raise

    def run_myneta_scrape(self, scope: str = "all"):
        """Run MyNeta politician data scrape."""
        myneta = MyNetaScraper(self.db)
        stats = {"found": 0, "new": 0, "cases": 0, "properties": 0}

        try:
            if scope in ("all", "lok_sabha"):
                result = myneta.scrape_loksabha()
                for k in stats:
                    stats[k] += result.get(k, 0)

            if scope in ("all", "rajya_sabha"):
                result = myneta.scrape_rajyasabha()
                for k in stats:
                    stats[k] += result.get(k, 0)

            if scope in ("all", "states"):
                for state in ["Uttar_Pradesh", "Maharashtra", "Tamil_Nadu",
                              "Karnataka", "Gujarat", "Rajasthan", "Bihar",
                              "West_Bengal", "Madhya_Pradesh", "Kerala"]:
                    result = myneta.scrape_state_assembly(state)
                    for k in stats:
                        stats[k] += result.get(k, 0)

            logger.info(f"MyNeta complete: {stats}")
            return stats
        except Exception as e:
            logger.error(f"MyNeta failed: {e}")
            raise

    def run_all_rss(self):
        """Run RSS scrape for all outlets with RSS feeds."""
        results = {}
        for outlet in self.db.get_outlets():
            if outlet.get("rss_url"):
                try:
                    results[outlet["slug"]] = self.run_rss_scrape(outlet["slug"])
                except Exception as e:
                    results[outlet["slug"]] = {"error": str(e)}
        return results

    def get_status(self) -> dict:
        """Get current database status and stats."""
        return self.db.get_stats()
