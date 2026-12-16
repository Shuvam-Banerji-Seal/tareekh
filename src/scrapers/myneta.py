"""Scraper for MyNeta.info (myneta.info).

MyNeta is a project by the Association for Democratic Reforms (ADR)
that provides data on Indian politicians' assets, criminal cases,
and election affidavits. This is the primary source for politician data.
"""

import re
import json
import logging
from typing import Optional, Iterator
from urllib.parse import urljoin, urlencode

from bs4 import BeautifulSoup

from src.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)

# MyNeta URL patterns
MYNETA_BASE = "https://www.myneta.info"
LOKSABHA_URL = f"{MYNETA_BASE}/LokSabha"
RAJYASABHA_URL = f"{MYNETA_BASE}/RajyaSabha"
STATE_ASSEMBLY_URL = f"{MYNETA_BASE}/state_assembly"

# State slugs for state assemblies
STATES = [
    "Andhra_Pradesh", "Arunachal_Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Himachal_Pradesh", "Jharkhand", "Karnataka",
    "Kerala", "Madhya_Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram",
    "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil_Nadu",
    "Telangana", "Tripura", "Uttar_Pradesh", "Uttarakhand", "West_Bengal",
]


class MyNetaScraper:
    """Scraper for MyNeta.info politician data."""

    def __init__(self, db, rate_limit: float = 3.0):
        self.db = db
        self.rate_limit = rate_limit
        self.base_url = MYNETA_BASE
        self._session = None

    @property
    def session(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
            self._session.headers.update({
                "User-Agent": "IndianNewsResearch/1.0 (Academic Research)",
                "Accept": "text/html,application/xhtml+xml",
            })
        return self._session

    def _request(self, url: str, max_retries: int = 3):
        """HTTP GET with rate limiting."""
        import time
        for attempt in range(max_retries):
            time.sleep(self.rate_limit)
            try:
                resp = self.session.get(url, timeout=30)
                resp.raise_for_status()
                return resp
            except Exception as e:
                if attempt == max_retries - 1:
                    logger.error(f"Failed to fetch {url}: {e}")
                    return None
                time.sleep(2 ** attempt)
        return None

    def scrape_loksabha(self, year: int = None) -> dict:
        """Scrape Lok Sabha MP data."""
        stats = {"found": 0, "new": 0, "cases": 0, "properties": 0}

        # MyNeta Lok Sabha pages: /LokSabha/ or /LokSabha/Year/
        years = [year] if year else [2024, 2019, 2014, 2009, 2004, 1999]
        for yr in years:
            url = f"{MYNETA_BASE}/LokSabha{yr}/"
            logger.info(f"Scraping Lok Sabha {yr}: {url}")
            stats.update(self._scrape_election_page(url, "lok_sabha", yr))

        return stats

    def scrape_rajyasabha(self) -> dict:
        """Scrape Rajya Sabha MP data."""
        stats = {"found": 0, "new": 0, "cases": 0, "properties": 0}
        url = f"{MYNETA_BASE}/RajyaSabha/"
        logger.info(f"Scraping Rajya Sabha: {url}")
        stats.update(self._scrape_election_page(url, "rajya_sabha"))
        return stats

    def scrape_state_assembly(self, state: str, year: int = None) -> dict:
        """Scrape state assembly MLA data."""
        stats = {"found": 0, "new": 0, "cases": 0, "properties": 0}
        state_slug = state.replace(" ", "_")

        if year:
            url = f"{MYNETA_BASE}/{state_slug}/{year}/"
        else:
            url = f"{MYNETA_BASE}/{state_slug}/"

        logger.info(f"Scraping {state} assembly: {url}")
        stats.update(self._scrape_election_page(url, "state_assembly", year, state))
        return stats

    def _scrape_election_page(self, url: str, election_type: str,
                               year: int = None, state: str = None) -> dict:
        """Scrape an election page listing candidates/MPs/MLAs."""
        stats = {"found": 0, "new": 0, "cases": 0, "properties": 0}

        resp = self._request(url)
        if not resp:
            return stats

        soup = BeautifulSoup(resp.text, "lxml")

        # Find candidate/MP links in the table
        links = self._extract_candidate_links(soup)
        stats["found"] = len(links)

        for link in links:
            try:
                politician_data = self._scrape_candidate_page(link)
                if not politician_data:
                    continue

                # Insert politician
                pol_id = self.db.insert_politician(politician_data["politician"])
                if pol_id:
                    stats["new"] += 1
                else:
                    # Find existing politician
                    existing = self.db.get_politician_by_name(
                        politician_data["politician"]["name"]
                    )
                    pol_id = existing["politician_id"] if existing else None

                if not pol_id:
                    continue

                # Insert properties
                for prop in politician_data.get("properties", []):
                    prop["politician_id"] = pol_id
                    if self.db.insert_property(prop):
                        stats["properties"] += 1

                # Insert cases
                for case in politician_data.get("cases", []):
                    case["politician_id"] = pol_id
                    if self.db.insert_case(case):
                        stats["cases"] += 1

            except Exception as e:
                logger.error(f"Error processing candidate {link}: {e}")

        return stats

    def _extract_candidate_links(self, soup: BeautifulSoup) -> list[str]:
        """Extract candidate profile links from an election page."""
        links = []
        # MyNeta uses tables with candidate links
        for a in soup.find_all("a", href=True):
            href = a["href"]
            # Candidate profile URLs typically contain /candidate/
            if "/candidate/" in href or "/profile/" in href:
                full_url = urljoin(self.base_url, href)
                if full_url not in links:
                    links.append(full_url)
        return links

    def _scrape_candidate_page(self, url: str) -> Optional[dict]:
        """Scrape a candidate/MP profile page for details."""
        resp = self._request(url)
        if not resp:
            return None

        soup = BeautifulSoup(resp.text, "lxml")
        result = {"politician": {}, "properties": [], "cases": []}

        # Extract basic info
        result["politician"] = self._extract_politician_info(soup, url)

        # Extract property declarations
        result["properties"] = self._extract_properties(soup, url)

        # Extract criminal cases
        result["cases"] = self._extract_cases(soup, url)

        return result

    def _extract_politician_info(self, soup: BeautifulSoup, url: str) -> dict:
        """Extract basic politician information."""
        info = {"source": "myneta", "source_url": url}

        # Name
        name_el = soup.find("h1") or soup.find("h2")
        if name_el:
            info["name"] = name_el.get_text(strip=True)

        # Try to extract structured data from tables
        for table in soup.find_all("table"):
            rows = table.find_all("tr")
            for row in rows:
                cells = row.find_all(["td", "th"])
                if len(cells) >= 2:
                    label = cells[0].get_text(strip=True).lower()
                    value = cells[1].get_text(strip=True)

                    if "party" in label:
                        info["party"] = value
                    elif "constituency" in label:
                        info["constituency"] = value
                    elif "state" in label:
                        info["state"] = value
                    elif "age" in label:
                        info["date_of_birth"] = value  # approximate
                    elif "education" in label or "qualification" in label:
                        info["education"] = value
                    elif "gender" in label:
                        info["gender"] = value
                    elif "profession" in label or "occupation" in label:
                        info["profession"] = value

        # Extract position from context
        if "mp" in url.lower() or "lok" in url.lower():
            info["position"] = "MP"
        elif "mla" in url.lower() or "assembly" in url.lower():
            info["position"] = "MLA"
        elif "rajya" in url.lower():
            info["position"] = "MP (Rajya Sabha)"

        return info

    def _extract_properties(self, soup: BeautifulSoup, url: str) -> list[dict]:
        """Extract property/asset declarations from profile page."""
        properties = []

        # Look for assets/liabilities section
        asset_section = None
        for heading in soup.find_all(["h2", "h3", "h4"]):
            text = heading.get_text(strip=True).lower()
            if "asset" in text or "liabilit" in text or "property" in text:
                asset_section = heading
                break

        if not asset_section:
            return properties

        # Find the table after the heading
        table = asset_section.find_next("table")
        if not table:
            return properties

        prop = {
            "source": "myneta",
            "source_url": url,
            "declaration_type": "election_affidavit",
        }

        for row in table.find_all("tr"):
            cells = row.find_all(["td", "th"])
            if len(cells) >= 2:
                label = cells[0].get_text(strip=True).lower()
                value = cells[1].get_text(strip=True)

                # Parse monetary values (remove commas, currency symbols)
                amount = self._parse_amount(value)

                if "total asset" in label:
                    prop["total_assets"] = amount
                elif "movable" in label:
                    prop["movable_assets"] = amount
                elif "immovable" in label or "immov" in label:
                    prop["immovable_assets"] = amount
                elif "liabilit" in label:
                    prop["total_liabilities"] = amount

        if prop.get("total_assets") or prop.get("movable_assets"):
            properties.append(prop)

        return properties

    def _extract_cases(self, soup: BeautifulSoup, url: str) -> list[dict]:
        """Extract criminal/legal cases from profile page."""
        cases = []

        # Look for cases section
        case_section = None
        for heading in soup.find_all(["h2", "h3", "h4"]):
            text = heading.get_text(strip=True).lower()
            if "criminal" in text or "case" in text or "charge" in text:
                case_section = heading
                break

        if not case_section:
            return cases

        # Find the table after the heading
        table = case_section.find_next("table")
        if not table:
            return cases

        # Parse table rows
        headers = []
        for row in table.find_all("tr"):
            cells = row.find_all(["td", "th"])
            if not headers:
                headers = [c.get_text(strip=True).lower() for c in cells]
                continue

            if len(cells) >= 2:
                case = {"source": "myneta", "source_url": url}

                for i, cell in enumerate(cells):
                    if i >= len(headers):
                        break
                    header = headers[i]
                    value = cell.get_text(strip=True)

                    if "ipc" in header or "section" in header:
                        case["ipc_sections"] = value
                    elif "case" in header and "no" in header:
                        case["case_number"] = value
                    elif "court" in header:
                        case["court"] = value
                    elif "status" in header:
                        case["case_status"] = self._normalize_status(value)
                    elif "charge" in header or "detail" in header:
                        case["charges_summary"] = value
                    elif "fir" in header:
                        case["fir_number"] = value
                    elif "police" in header:
                        case["police_station"] = value

                if case.get("ipc_sections") or case.get("charges_summary"):
                    case["case_type"] = "criminal"
                    cases.append(case)

        return cases

    @staticmethod
    def _parse_amount(value: str) -> Optional[float]:
        """Parse monetary amount from string like 'Rs 1,23,45,678' or '12345678'."""
        if not value or value.lower() in ["nil", "none", "-", "n/a", "not available"]:
            return None
        # Remove currency symbols, commas, spaces
        cleaned = re.sub(r"[Rs\$\s,]", "", value)
        try:
            return float(cleaned)
        except ValueError:
            return None

    @staticmethod
    def _normalize_status(status: str) -> str:
        """Normalize case status."""
        status = status.lower().strip()
        if "convict" in status:
            return "convicted"
        if "acquit" in status:
            return "acquitted"
        if "pend" in status:
            return "pending"
        if "withdraw" in status:
            return "withdrawn"
        if "discharge" in status:
            return "discharged"
        return status
