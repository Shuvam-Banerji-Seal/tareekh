"""Scrape criminal cases of Indian politicians from MyNeta.info using Playwright."""

import sqlite3
import time
import logging
import re
import sys

from playwright.sync_api import sync_playwright

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB = "data/news.db"
MYNETA_BASE = "https://www.myneta.info"

# All elections to scrape
ELECTIONS = [
    # Lok Sabha
    ("LokSabha2024", "Lok Sabha 2024", "MP"),
    ("LokSabha2019", "Lok Sabha 2019", "MP"),
    ("LokSabha2014", "Lok Sabha 2014", "MP"),
    ("LokSabha2009", "Lok Sabha 2009", "MP"),
    ("LokSabha2004", "Lok Sabha 2004", "MP"),
    # State Assemblies - major states
    ("Uttar_Pradesh/2022", "UP 2022", "MLA"),
    ("Uttar_Pradesh/2017", "UP 2017", "MLA"),
    ("Uttar_Pradesh/2012", "UP 2012", "MLA"),
    ("Maharashtra/2024", "Maharashtra 2024", "MLA"),
    ("Maharashtra/2019", "Maharashtra 2019", "MLA"),
    ("Maharashtra/2014", "Maharashtra 2014", "MLA"),
    ("Bihar/2020", "Bihar 2020", "MLA"),
    ("Bihar/2015", "Bihar 2015", "MLA"),
    ("Bihar/2010", "Bihar 2010", "MLA"),
    ("West_Bengal/2021", "WB 2021", "MLA"),
    ("West_Bengal/2016", "WB 2016", "MLA"),
    ("West_Bengal/2011", "WB 2011", "MLA"),
    ("Tamil_Nadu/2021", "TN 2021", "MLA"),
    ("Tamil_Nadu/2016", "TN 2016", "MLA"),
    ("Tamil_Nadu/2011", "TN 2011", "MLA"),
    ("Karnataka/2023", "Karnataka 2023", "MLA"),
    ("Karnataka/2018", "Karnataka 2018", "MLA"),
    ("Karnataka/2013", "Karnataka 2013", "MLA"),
    ("Gujarat/2022", "Gujarat 2022", "MLA"),
    ("Gujarat/2017", "Gujarat 2017", "MLA"),
    ("Gujarat/2012", "Gujarat 2012", "MLA"),
    ("Rajasthan/2023", "Rajasthan 2023", "MLA"),
    ("Rajasthan/2018", "Rajasthan 2018", "MLA"),
    ("Rajasthan/2013", "Rajasthan 2013", "MLA"),
    ("Madhya_Pradesh/2023", "MP 2023", "MLA"),
    ("Madhya_Pradesh/2018", "MP 2018", "MLA"),
    ("Madhya_Pradesh/2013", "MP 2013", "MLA"),
    ("Kerala/2021", "Kerala 2021", "MLA"),
    ("Kerala/2016", "Kerala 2016", "MLA"),
    ("Kerala/2011", "Kerala 2011", "MLA"),
    ("Telangana/2023", "Telangana 2023", "MLA"),
    ("Telangana/2018", "Telangana 2018", "MLA"),
    ("Andhra_Pradesh/2024", "AP 2024", "MLA"),
    ("Andhra_Pradesh/2019", "AP 2019", "MLA"),
    ("Odisha/2024", "Odisha 2024", "MLA"),
    ("Odisha/2019", "Odisha 2019", "MLA"),
    ("Punjab/2022", "Punjab 2022", "MLA"),
    ("Punjab/2017", "Punjab 2017", "MLA"),
    ("Haryana/2024", "Haryana 2024", "MLA"),
    ("Haryana/2019", "Haryana 2019", "MLA"),
    ("Jharkhand/2024", "Jharkhand 2024", "MLA"),
    ("Jharkhand/2019", "Jharkhand 2019", "MLA"),
    ("Chhattisgarh/2023", "Chhattisgarh 2023", "MLA"),
    ("Chhattisgarh/2018", "Chhattisgarh 2018", "MLA"),
    ("Assam/2021", "Assam 2021", "MLA"),
    ("Assam/2016", "Assam 2016", "MLA"),
]


def insert_politician(conn, name, party=None, constituency=None, state=None, position=None):
    if not name or len(name) < 3:
        return None
    name = re.sub(r"\s+", " ", name).strip()
    # Clean common noise
    for noise in ["Winner", "Runner", "CRIMINAL", "CASES", "ASSETS", "Rs."]:
        name = name.replace(noise, "").strip()
    if not name or len(name) < 3:
        return None

    row = conn.execute("SELECT politician_id FROM politicians WHERE name = ?", (name,)).fetchone()
    if row:
        # Update party/constituency if missing
        pol_id = row[0]
        if party:
            conn.execute("UPDATE politicians SET party = ? WHERE politician_id = ? AND (party IS NULL OR party = '')", (party, pol_id))
        if constituency:
            conn.execute("UPDATE politicians SET constituency = ? WHERE politician_id = ? AND (constituency IS NULL OR constituency = '')", (constituency, pol_id))
        conn.commit()
        return pol_id

    try:
        cur = conn.execute(
            "INSERT INTO politicians (name, party, constituency, state, position) VALUES (?, ?, ?, ?, ?)",
            (name, party, constituency, state, position)
        )
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Insert politician error: {e}")
        return None


def insert_case(conn, pol_id, ipc_sections=None, case_number=None, court=None, status=None, description=None):
    # Check for duplicate
    if ipc_sections:
        existing = conn.execute(
            "SELECT 1 FROM politician_cases WHERE politician_id = ? AND ipc_sections = ?",
            (pol_id, ipc_sections)
        ).fetchone()
        if existing:
            return False

    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) VALUES (?, ?, ?, ?, ?, ?)",
            (pol_id, case_number, court, ipc_sections, status, description)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert case error: {e}")
        return False


def insert_property(conn, pol_id, total_assets=None, year=2024):
    if not total_assets:
        return False
    try:
        conn.execute(
            "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
            (pol_id, year, "total_assets", "Election affidavit", total_assets)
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


def scrape_election_candidates(page, election_path, election_name, position, conn):
    """Scrape all candidates from an election summary page."""
    url = f"{MYNETA_BASE}/{election_path}"
    logger.info(f"\n=== {election_name} ({url}) ===")

    stats = {"found": 0, "with_cases": 0, "cases_inserted": 0, "new_politicians": 0}

    try:
        page.goto(url, wait_until="networkidle", timeout=30000)
        time.sleep(2)

        # Try to find the main candidates table
        tables = page.query_selector_all("table")

        for table in tables:
            headers = table.query_selector_all("th")
            header_texts = [h.inner_text().strip().lower() for h in headers]

            # Check if this is a candidates table
            if not any("name" in h or "candidate" in h for h in header_texts):
                continue

            # Find column indices
            name_idx = next((i for i, h in enumerate(header_texts) if "name" in h or "candidate" in h), None)
            party_idx = next((i for i, h in enumerate(header_texts) if "party" in h), None)
            cases_idx = next((i for i, h in enumerate(header_texts) if "criminal" in h or "case" in h), None)
            assets_idx = next((i for i, h in enumerate(header_texts) if "asset" in h), None)
            const_idx = next((i for i, h in enumerate(header_texts) if "constituency" in h), None)

            if name_idx is None:
                continue

            rows = table.query_selector_all("tr")
            for row in rows[1:]:  # Skip header
                cells = row.query_selector_all("td")
                if len(cells) <= name_idx:
                    continue

                texts = [c.inner_text().strip() for c in cells]
                if not texts[name_idx] or len(texts[name_idx]) < 3:
                    continue

                name = texts[name_idx]
                party = texts[party_idx] if party_idx is not None and party_idx < len(texts) else None
                criminal_cases = texts[cases_idx] if cases_idx is not None and cases_idx < len(texts) else None
                total_assets = texts[assets_idx] if assets_idx is not None and assets_idx < len(texts) else None
                constituency = texts[const_idx] if const_idx is not None and const_idx < len(texts) else None

                # Determine state from election path
                state = None
                if "/" in election_path:
                    state = election_path.split("/")[0].replace("_", " ")

                stats["found"] += 1

                # Insert politician
                pol_id = insert_politician(conn, name, party=party, constituency=constituency,
                                          state=state, position=position)
                if pol_id:
                    stats["new_politicians"] += 1

                # Insert criminal cases
                if criminal_cases and criminal_cases not in ["0", "Nil", "-", "", "No Cases"]:
                    try:
                        num_cases = int(re.search(r"\d+", criminal_cases).group())
                        if num_cases > 0:
                            stats["with_cases"] += 1

                            # Try to get case details from candidate profile link
                            profile_link = None
                            for a in row.query_selector_all("a"):
                                href = a.get_attribute("href")
                                if href and ("candidate" in href.lower() or "profile" in href.lower()):
                                    profile_link = href if href.startswith("http") else f"{MYNETA_BASE}/{href}"
                                    break

                            if profile_link:
                                cases = scrape_candidate_profile(page, profile_link)
                                for case in cases:
                                    if insert_case(conn, pol_id, **case):
                                        stats["cases_inserted"] += 1
                            else:
                                # Just record the count
                                for _ in range(min(num_cases, 10)):
                                    insert_case(conn, pol_id, description=f"Criminal case (from MyNeta)")
                                    stats["cases_inserted"] += 1
                    except (ValueError, AttributeError):
                        pass

                # Insert assets
                if total_assets:
                    amount = parse_amount(total_assets)
                    if amount and amount > 0:
                        insert_property(conn, pol_id, total_assets=amount)

        logger.info(f"  Found: {stats['found']}, With cases: {stats['with_cases']}, "
                    f"Cases inserted: {stats['cases_inserted']}, New politicians: {stats['new_politicians']}")

    except Exception as e:
        logger.error(f"  Error scraping {election_name}: {e}")

    return stats


def scrape_candidate_profile(page, url):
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

            if not any("ipc" in h or "section" in h or "criminal" in h or "charge" in h for h in header_texts):
                continue

            rows = table.query_selector_all("tr")
            for row in rows[1:]:
                cells = row.query_selector_all("td")
                if len(cells) < 2:
                    continue

                texts = [c.inner_text().strip() for c in cells]
                case = {}

                for i, header in enumerate(header_texts):
                    if i >= len(texts) or not texts[i]:
                        continue
                    if "ipc" in header or "section" in header:
                        case["ipc_sections"] = texts[i]
                    elif "case" in header and "no" in header:
                        case["case_number"] = texts[i]
                    elif "court" in header:
                        case["court"] = texts[i]
                    elif "status" in header:
                        case["status"] = texts[i]
                    elif "charge" in header or "detail" in header or "desc" in header:
                        case["description"] = texts[i]

                if case.get("ipc_sections") or case.get("description"):
                    cases.append(case)

    except Exception as e:
        logger.debug(f"Profile error: {url}: {e}")

    return cases


def main():
    conn = sqlite3.connect(DB, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(30000)

        total_stats = {"found": 0, "with_cases": 0, "cases_inserted": 0, "new_politicians": 0}

        for election_path, election_name, position in ELECTIONS:
            stats = scrape_election_candidates(page, election_path, election_name, position, conn)
            total_stats["found"] += stats["found"]
            total_stats["with_cases"] += stats["with_cases"]
            total_stats["cases_inserted"] += stats["cases_inserted"]
            total_stats["new_politicians"] += stats["new_politicians"]

            # Print running total
            total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
            total_cases = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
            logger.info(f"  Running total: {total_pol} politicians, {total_cases} cases")

        browser.close()

    # Final stats
    total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
    total_cases = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
    total_props = conn.execute("SELECT COUNT(*) FROM politician_properties").fetchone()[0]
    cases_with_ipc = conn.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections IS NOT NULL AND ipc_sections != ''").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE")
    logger.info(f"  Total politicians: {total_pol}")
    logger.info(f"  Total cases: {total_cases}")
    logger.info(f"  Cases with IPC sections: {cases_with_ipc}")
    logger.info(f"  Total properties: {total_props}")
    logger.info(f"  This run: {total_stats}")

    conn.close()


if __name__ == "__main__":
    main()
