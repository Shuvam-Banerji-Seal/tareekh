"""Scrape Indian politician data from MyNeta.info using Playwright."""

import sqlite3
import re
import time
import logging
import sys

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
MYNETA_BASE = "https://www.myneta.info"

ELECTIONS = [
    ("LokSabha2024", "MP", "Lok Sabha"),
    ("LokSabha2019", "MP", "Lok Sabha"),
    ("LokSabha2014", "MP", "Lok Sabha"),
    ("LokSabha2009", "MP", "Lok Sabha"),
    ("LokSabha2004", "MP", "Lok Sabha"),
    ("LokSabha1999", "MP", "Lok Sabha"),
    ("Uttar_Pradesh2022", "MLA", "Uttar Pradesh"),
    ("Uttar_Pradesh2017", "MLA", "Uttar Pradesh"),
    ("Maharashtra2024", "MLA", "Maharashtra"),
    ("Maharashtra2019", "MLA", "Maharashtra"),
    ("Bihar2020", "MLA", "Bihar"),
    ("Bihar2015", "MLA", "Bihar"),
    ("West_Bengal2021", "MLA", "West Bengal"),
    ("West_Bengal2016", "MLA", "West Bengal"),
    ("Tamil_Nadu2021", "MLA", "Tamil Nadu"),
    ("Tamil_Nadu2016", "MLA", "Tamil Nadu"),
    ("Karnataka2023", "MLA", "Karnataka"),
    ("Karnataka2018", "MLA", "Karnataka"),
    ("Gujarat2022", "MLA", "Gujarat"),
    ("Gujarat2017", "MLA", "Gujarat"),
    ("Rajasthan2023", "MLA", "Rajasthan"),
    ("Rajasthan2018", "MLA", "Rajasthan"),
    ("Madhya_Pradesh2023", "MLA", "Madhya Pradesh"),
    ("Madhya_Pradesh2018", "MLA", "Madhya Pradesh"),
    ("Telangana2023", "MLA", "Telangana"),
    ("Telangana2018", "MLA", "Telangana"),
    ("Kerala2021", "MLA", "Kerala"),
    ("Kerala2016", "MLA", "Kerala"),
    ("Andhra_Pradesh2024", "MLA", "Andhra Pradesh"),
    ("Andhra_Pradesh2019", "MLA", "Andhra Pradesh"),
    ("Odisha2024", "MLA", "Odisha"),
    ("Odisha2019", "MLA", "Odisha"),
    ("Punjab2022", "MLA", "Punjab"),
    ("Punjab2017", "MLA", "Punjab"),
    ("Haryana2024", "MLA", "Haryana"),
    ("Haryana2019", "MLA", "Haryana"),
    ("Jharkhand2024", "MLA", "Jharkhand"),
    ("Jharkhand2019", "MLA", "Jharkhand"),
    ("Chhattisgarh2023", "MLA", "Chhattisgarh"),
    ("Chhattisgarh2018", "MLA", "Chhattisgarh"),
    ("Assam2021", "MLA", "Assam"),
    ("Assam2016", "MLA", "Assam"),
    ("Delhi2020", "MLA", "Delhi"),
    ("Delhi2015", "MLA", "Delhi"),
    ("Goa2022", "MLA", "Goa"),
    ("Goa2017", "MLA", "Goa"),
    ("Uttarakhand2022", "MLA", "Uttarakhand"),
    ("Uttarakhand2017", "MLA", "Uttarakhand"),
    ("Himachal_Pradesh2022", "MLA", "Himachal Pradesh"),
    ("Himachal_Pradesh2017", "MLA", "Himachal Pradesh"),
    ("Manipur2022", "MLA", "Manipur"),
    ("Meghalaya2023", "MLA", "Meghalaya"),
    ("Nagaland2023", "MLA", "Nagaland"),
    ("Mizoram2023", "MLA", "Mizoram"),
    ("Tripura2023", "MLA", "Tripura"),
    ("Sikkim2024", "MLA", "Sikkim"),
]


def parse_amount(text):
    if not text:
        return None
    cleaned = re.sub(r"[Rs\s,]", "", text.split("\n")[0])
    try:
        return float(cleaned)
    except ValueError:
        return None


def insert_politician(conn, name, party, constituency, state, position):
    if not name or len(name.strip()) < 2:
        return None
    name = re.sub(r"\s+", " ", name).strip()
    existing = conn.execute("SELECT politician_id FROM politicians WHERE name = ?", (name,)).fetchone()
    if existing:
        return existing[0]
    try:
        cur = conn.execute(
            "INSERT INTO politicians (name, party, constituency, state, position) VALUES (?, ?, ?, ?, ?)",
            (name, party, constituency, state, position),
        )
        conn.commit()
        return cur.lastrowid
    except Exception as e:
        logger.debug(f"Insert politician error: {e}")
        return None


def insert_case(conn, politician_id, fir_no, case_no, court, ipc_sections, other_details):
    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) VALUES (?, ?, ?, ?, ?, ?)",
            (politician_id, fir_no or case_no, court, ipc_sections, "pending", other_details),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert case error: {e}")
        return False


def insert_property(conn, politician_id, total_assets):
    if not total_assets or total_assets == 0:
        return False
    try:
        conn.execute(
            "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
            (politician_id, 2024, "total_assets", "Election affidavit", total_assets),
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert property error: {e}")
        return False


def scrape_candidate_cases(page, candidate_url, politician_id, conn):
    """Scrape criminal case details from a candidate profile page."""
    cases_inserted = 0
    try:
        page.goto(candidate_url, wait_until="networkidle", timeout=20000)
        time.sleep(1)

        tables = page.query_selector_all("table")
        for table in tables:
            header_text = table.inner_text()[:500].lower()
            if "ipc sections" not in header_text and "fir no" not in header_text:
                continue

            rows = table.query_selector_all("tr")
            header_cells = []
            for row in rows:
                cells = row.query_selector_all("th, td")
                if not cells:
                    continue
                texts = [c.inner_text().strip() for c in cells]

                if not header_cells:
                    header_cells = [t.lower() for t in texts]
                    continue

                if len(texts) < 3:
                    continue
                if "no cases" in " ".join(texts).lower():
                    continue

                fir_no = None
                case_no = None
                court = None
                ipc_sections = None
                other_details = None

                for idx, header in enumerate(header_cells):
                    if idx >= len(texts):
                        break
                    val = texts[idx]
                    if "fir" in header:
                        fir_no = val
                    elif "case no" in header:
                        case_no = val
                    elif "court" in header:
                        court = val
                    elif "ipc" in header:
                        ipc_sections = val
                    elif "other" in header and "detail" in header:
                        other_details = val

                if ipc_sections or fir_no or case_no:
                    if insert_case(conn, politician_id, fir_no, case_no, court, ipc_sections, other_details):
                        cases_inserted += 1

    except Exception as e:
        logger.debug(f"Error scraping cases from {candidate_url}: {e}")

    return cases_inserted


def scrape_election(page, election_slug, position, state, conn):
    """Scrape all candidates from an election summary page."""
    url = f"{MYNETA_BASE}/{election_slug}/index.php?action=summary&subAction=candidates_analyzed&sort=candidate"
    stats = {"candidates": 0, "with_cases": 0, "cases_inserted": 0, "properties": 0}

    try:
        page.goto(url, wait_until="networkidle", timeout=30000)
        time.sleep(2)

        tables = page.query_selector_all("table")
        candidate_table = None
        for table in tables:
            rows = table.query_selector_all("tr")
            if len(rows) < 3:
                continue
            header = rows[0].query_selector_all("th, td")
            header_texts = [h.inner_text().strip().lower() for h in header]
            if "candidate" in " ".join(header_texts) and "criminal" in " ".join(header_texts):
                candidate_table = table
                break

        if not candidate_table:
            logger.warning(f"  No candidate table found for {election_slug}")
            return stats

        rows = candidate_table.query_selector_all("tr")
        logger.info(f"  Found {len(rows) - 1} candidate rows")

        for row in rows[1:]:
            cells = row.query_selector_all("td")
            if len(cells) < 5:
                continue

            texts = [c.inner_text().strip() for c in cells]
            name = texts[1] if len(texts) > 1 else None
            constituency = texts[2] if len(texts) > 2 else None
            party = texts[3] if len(texts) > 3 else None
            criminal_cases_str = texts[4] if len(texts) > 4 else "0"
            total_assets_str = texts[6] if len(texts) > 6 else None

            if not name or len(name.strip()) < 2:
                continue

            try:
                criminal_cases = int(re.search(r"\d+", criminal_cases_str).group()) if criminal_cases_str else 0
            except (ValueError, AttributeError):
                criminal_cases = 0

            total_assets = parse_amount(total_assets_str)

            politician_id = insert_politician(conn, name, party, constituency, state, position)
            if not politician_id:
                continue

            stats["candidates"] += 1

            if total_assets and total_assets > 0:
                if insert_property(conn, politician_id, total_assets):
                    stats["properties"] += 1

            if criminal_cases > 0:
                stats["with_cases"] += 1
                profile_link = None
                links = row.query_selector_all("a")
                for link in links:
                    href = link.get_attribute("href")
                    if href and "candidate.php" in href:
                        profile_link = href if href.startswith("http") else f"{MYNETA_BASE}/{election_slug}/{href}"
                        break

                if profile_link:
                    cases = scrape_candidate_cases(page, profile_link, politician_id, conn)
                    stats["cases_inserted"] += cases
                    time.sleep(1)

    except Exception as e:
        logger.error(f"  Error scraping {election_slug}: {e}")

    return stats


def main():
    from playwright.sync_api import sync_playwright

    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(30000)

        total_stats = {"candidates": 0, "with_cases": 0, "cases_inserted": 0, "properties": 0}

        for i, (slug, position, state) in enumerate(ELECTIONS):
            logger.info(f"\n=== {slug} ({i+1}/{len(ELECTIONS)}) ===")
            stats = scrape_election(page, slug, position, state, conn)
            total_stats["candidates"] += stats["candidates"]
            total_stats["with_cases"] += stats["with_cases"]
            total_stats["cases_inserted"] += stats["cases_inserted"]
            total_stats["properties"] += stats["properties"]
            logger.info(f"  {slug}: {stats['candidates']} candidates, {stats['with_cases']} with cases, {stats['cases_inserted']} cases inserted, {stats['properties']} properties")

            if (i + 1) % 10 == 0:
                total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
                total_cases = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
                logger.info(f"  Running totals: {total_pol} politicians, {total_cases} cases")

        browser.close()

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
