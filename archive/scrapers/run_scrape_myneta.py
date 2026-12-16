"""Scrape MyNeta.info politician data using Playwright for JS rendering.

Covers: Lok Sabha, Rajya Sabha, and all State Assembly elections.
Extracts: politicians, criminal cases, asset declarations.
"""

import sqlite3
import re
import time
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
MYNETA_BASE = "https://www.myneta.info"

STATES = {
    "Andhra_Pradesh": [2024, 2019, 2014, 2009],
    "Arunachal_Pradesh": [2024, 2019, 2014],
    "Assam": [2021, 2016, 2011],
    "Bihar": [2020, 2015, 2010],
    "Chhattisgarh": [2023, 2018, 2013],
    "Goa": [2022, 2017, 2012],
    "Gujarat": [2022, 2017, 2012],
    "Haryana": [2024, 2019, 2014],
    "Himachal_Pradesh": [2022, 2017, 2012],
    "Jharkhand": [2024, 2019, 2014],
    "Karnataka": [2023, 2018, 2013],
    "Kerala": [2021, 2016, 2011],
    "Madhya_Pradesh": [2023, 2018, 2013],
    "Maharashtra": [2024, 2019, 2014],
    "Manipur": [2022, 2017, 2012],
    "Meghalaya": [2023, 2018, 2013],
    "Mizoram": [2023, 2018, 2013],
    "Nagaland": [2023, 2018, 2013],
    "Odisha": [2024, 2019, 2014],
    "Punjab": [2022, 2017, 2012],
    "Rajasthan": [2023, 2018, 2013],
    "Sikkim": [2024, 2019, 2014],
    "Tamil_Nadu": [2021, 2016, 2011],
    "Telangana": [2023, 2018, 2014],
    "Tripura": [2023, 2018, 2013],
    "Uttar_Pradesh": [2022, 2017, 2012],
    "Uttarakhand": [2022, 2017, 2012],
    "West_Bengal": [2021, 2016, 2011],
}


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def insert_politician(conn, name, party=None, constituency=None, state=None, position=None):
    if not name:
        return None
    name = re.sub(r"\s+", " ", name).strip()
    row = conn.execute("SELECT politician_id FROM politicians WHERE name = ?", (name,)).fetchone()
    if row:
        return row[0]
    try:
        cur = conn.execute(
            "INSERT INTO politicians (name, party, constituency, state, position) VALUES (?, ?, ?, ?, ?)",
            (name, party, constituency, state, position)
        )
        conn.commit()
        return cur.lastrowid
    except:
        return None


def insert_case(conn, pol_id, ipc_sections=None, case_number=None, court=None, status=None, description=None):
    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) VALUES (?, ?, ?, ?, ?, ?)",
            (pol_id, case_number, court, ipc_sections, status, description)
        )
        conn.commit()
        return True
    except:
        return False


def insert_property(conn, pol_id, total_assets=None, movable=None, immovable=None, liabilities=None):
    try:
        conn.execute(
            "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
            (pol_id, 2024, "total_assets", "Election affidavit", total_assets)
        )
        conn.commit()
        return True
    except:
        return False


def parse_amount(value):
    if not value:
        return None
    cleaned = re.sub(r"[Rs\$\s,]", "", str(value))
    try:
        return float(cleaned)
    except:
        return None


def scrape_election(page, url, conn, position="MLA", state=None):
    """Scrape all candidates from an election page."""
    stats = {"found": 0, "new": 0, "cases": 0, "properties": 0}

    page.goto(url, wait_until="networkidle", timeout=30000)
    time.sleep(2)

    # Get constituency links
    links = page.query_selector_all("a[href*='show_candidates']")
    constituency_urls = []
    for link in links:
        href = link.get_attribute("href")
        if href and "show_candidates" in href:
            full = href if href.startswith("http") else f"{MYNETA_BASE}/{href}"
            if full not in constituency_urls:
                constituency_urls.append(full)

    logger.info(f"  Found {len(constituency_urls)} constituencies")

    for const_url in constituency_urls:
        try:
            page.goto(const_url, wait_until="networkidle", timeout=30000)
            time.sleep(1)

            # Extract candidate data from the rendered table
            rows = page.query_selector_all("table tr")
            for row in rows:
                cells = row.query_selector_all("td")
                if len(cells) < 5:
                    continue

                texts = [c.inner_text().strip() for c in cells]
                # Typical columns: #, Name, Party, Criminal Cases, Total Assets, Education
                if not texts[1] or texts[1] == "Name":
                    continue

                name = texts[1]
                party = texts[2] if len(texts) > 2 else None
                criminal_cases = texts[3] if len(texts) > 3 else None
                total_assets = texts[4] if len(texts) > 4 else None

                # Check if this looks like a candidate row
                if not name or len(name) < 3:
                    continue

                # Insert politician
                pol_id = insert_politician(conn, name, party=party, state=state, position=position)
                if pol_id:
                    stats["new"] += 1

                # Insert criminal cases
                if criminal_cases and criminal_cases not in ["0", "Nil", "-", ""]:
                    try:
                        num_cases = int(re.search(r"\d+", criminal_cases).group())
                        if num_cases > 0:
                            # Try to get case details from the candidate page
                            candidate_link = None
                            for a in row.query_selector_all("a"):
                                href = a.get_attribute("href")
                                if href and ("candidate" in href.lower() or "profile" in href.lower()):
                                    candidate_link = href if href.startswith("http") else f"{MYNETA_BASE}/{href}"
                                    break

                            if candidate_link:
                                case_details = scrape_candidate_cases(page, candidate_link)
                                for case in case_details:
                                    if insert_case(conn, pol_id, **case):
                                        stats["cases"] += 1
                            else:
                                # Just record the count
                                for _ in range(num_cases):
                                    insert_case(conn, pol_id, description=f"Criminal case (details not available)")
                                    stats["cases"] += 1
                    except (ValueError, AttributeError):
                        pass

                # Insert assets
                if total_assets and total_assets not in ["0", "Nil", "-", ""]:
                    amount = parse_amount(total_assets)
                    if amount and amount > 0:
                        if insert_property(conn, pol_id, total_assets=amount):
                            stats["properties"] += 1

                stats["found"] += 1

        except Exception as e:
            logger.debug(f"Error on {const_url}: {e}")

    return stats


def scrape_candidate_cases(page, url):
    """Scrape case details from a candidate profile page."""
    cases = []
    try:
        page.goto(url, wait_until="networkidle", timeout=20000)
        time.sleep(1)

        # Find criminal cases table
        tables = page.query_selector_all("table")
        for table in tables:
            headers = table.query_selector_all("th")
            header_texts = [h.inner_text().strip().lower() for h in headers]

            if not any("ipc" in h or "section" in h or "criminal" in h for h in header_texts):
                continue

            rows = table.query_selector_all("tr")
            for row in rows[1:]:  # Skip header
                cells = row.query_selector_all("td")
                if len(cells) < 2:
                    continue

                texts = [c.inner_text().strip() for c in cells]
                case = {}

                for i, header in enumerate(header_texts):
                    if i >= len(texts):
                        break
                    if "ipc" in header or "section" in header:
                        case["ipc_sections"] = texts[i]
                    elif "case" in header and "no" in header:
                        case["case_number"] = texts[i]
                    elif "court" in header:
                        case["court"] = texts[i]
                    elif "status" in header:
                        case["status"] = texts[i]
                    elif "charge" in header or "detail" in header:
                        case["description"] = texts[i]

                if case.get("ipc_sections") or case.get("description"):
                    cases.append(case)

    except Exception as e:
        logger.debug(f"Error scraping cases from {url}: {e}")

    return cases


def main():
    from playwright.sync_api import sync_playwright

    conn = get_db()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(30000)

        total_stats = {"politicians": 0, "cases": 0, "properties": 0}

        # 1. Lok Sabha elections
        for year in [2024, 2019, 2014, 2009, 2004, 1999]:
            url = f"{MYNETA_BASE}/LokSabha{year}/"
            logger.info(f"\n=== Lok Sabha {year} ===")
            try:
                stats = scrape_election(page, url, conn, position="MP")
                total_stats["politicians"] += stats["new"]
                total_stats["cases"] += stats["cases"]
                total_stats["properties"] += stats["properties"]
                logger.info(f"Lok Sabha {year}: {stats['found']} found, {stats['new']} new, {stats['cases']} cases")
            except Exception as e:
                logger.error(f"Lok Sabha {year} failed: {e}")

        # 2. Rajya Sabha
        logger.info(f"\n=== Rajya Sabha ===")
        try:
            stats = scrape_election(page, f"{MYNETA_BASE}/RajyaSabha/", conn, position="MP (Rajya Sabha)")
            total_stats["politicians"] += stats["new"]
            total_stats["cases"] += stats["cases"]
            total_stats["properties"] += stats["properties"]
            logger.info(f"Rajya Sabha: {stats['found']} found, {stats['new']} new, {stats['cases']} cases")
        except Exception as e:
            logger.error(f"Rajya Sabha failed: {e}")

        # 3. State Assemblies
        for state, years in STATES.items():
            for year in years:
                url = f"{MYNETA_BASE}/{state}/{year}/"
                logger.info(f"\n=== {state} {year} ===")
                try:
                    stats = scrape_election(page, url, conn, position="MLA", state=state)
                    total_stats["politicians"] += stats["new"]
                    total_stats["cases"] += stats["cases"]
                    total_stats["properties"] += stats["properties"]
                    logger.info(f"{state} {year}: {stats['found']} found, {stats['new']} new, {stats['cases']} cases")
                except Exception as e:
                    logger.error(f"{state} {year} failed: {e}")

        browser.close()

    # Final stats
    total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
    total_cases = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
    total_props = conn.execute("SELECT COUNT(*) FROM politician_properties").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total politicians: {total_pol}")
    logger.info(f"  Total cases: {total_cases}")
    logger.info(f"  Total properties: {total_props}")
    logger.info(f"  This run: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
