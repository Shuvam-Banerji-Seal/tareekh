"""Scrape MyNeta.info politician data with criminal cases using Playwright.

Covers Lok Sabha and all state assembly elections. Uses Playwright for
JS-rendered constituency listing pages, then requests for profile detail pages.
Skips elections already fully scraped to allow resuming.
"""

import sqlite3
import re
import time
import logging

from playwright.sync_api import sync_playwright

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

ELECTIONS = [
    ("LokSabha2024", "MP (Lok Sabha)", None),
    ("LokSabha2019", "MP (Lok Sabha)", None),
    ("LokSabha2014", "MP (Lok Sabha)", None),
    ("LokSabha2009", "MP (Lok Sabha)", None),
    ("LokSabha2004", "MP (Lok Sabha)", None),
    ("LokSabha1999", "MP (Lok Sabha)", None),
    ("Uttar_Pradesh/2022", "MLA", "Uttar Pradesh"),
    ("Uttar_Pradesh/2017", "MLA", "Uttar Pradesh"),
    ("Maharashtra/2024", "MLA", "Maharashtra"),
    ("Maharashtra/2019", "MLA", "Maharashtra"),
    ("Bihar/2020", "MLA", "Bihar"),
    ("Bihar/2015", "MLA", "Bihar"),
    ("West_Bengal/2021", "MLA", "West Bengal"),
    ("West_Bengal/2016", "MLA", "West Bengal"),
    ("Tamil_Nadu/2021", "MLA", "Tamil Nadu"),
    ("Tamil_Nadu/2016", "MLA", "Tamil Nadu"),
    ("Karnataka/2023", "MLA", "Karnataka"),
    ("Karnataka/2018", "MLA", "Karnataka"),
    ("Gujarat/2022", "MLA", "Gujarat"),
    ("Gujarat/2017", "MLA", "Gujarat"),
    ("Rajasthan/2023", "MLA", "Rajasthan"),
    ("Rajasthan/2018", "MLA", "Rajasthan"),
    ("Madhya_Pradesh/2023", "MLA", "Madhya Pradesh"),
    ("Madhya_Pradesh/2018", "MLA", "Madhya Pradesh"),
    ("Telangana/2023", "MLA", "Telangana"),
    ("Telangana/2018", "MLA", "Telangana"),
    ("Kerala/2021", "MLA", "Kerala"),
    ("Kerala/2016", "MLA", "Kerala"),
    ("Andhra_Pradesh/2024", "MLA", "Andhra Pradesh"),
    ("Andhra_Pradesh/2019", "MLA", "Andhra Pradesh"),
    ("Odisha/2024", "MLA", "Odisha"),
    ("Odisha/2019", "MLA", "Odisha"),
    ("Punjab/2022", "MLA", "Punjab"),
    ("Punjab/2017", "MLA", "Punjab"),
    ("Haryana/2024", "MLA", "Haryana"),
    ("Haryana/2019", "MLA", "Haryana"),
    ("Jharkhand/2024", "MLA", "Jharkhand"),
    ("Jharkhand/2019", "MLA", "Jharkhand"),
    ("Chhattisgarh/2023", "MLA", "Chhattisgarh"),
    ("Chhattisgarh/2018", "MLA", "Chhattisgarh"),
    ("Assam/2021", "MLA", "Assam"),
    ("Assam/2016", "MLA", "Assam"),
    ("Delhi/2020", "MLA", "Delhi"),
    ("Delhi/2015", "MLA", "Delhi"),
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def insert_politician(conn, name, party=None, constituency=None, state=None, position=None):
    if not name or len(name.strip()) < 2:
        return None
    name = re.sub(r"\s+", " ", name).strip()
    name = re.sub(r'\s*Winner\s*$', '', name, flags=re.IGNORECASE)
    row = conn.execute("SELECT politician_id FROM politicians WHERE name = ?", (name,)).fetchone()
    if row:
        pid = row[0]
        # Update fields if they are currently NULL
        conn.execute(
            "UPDATE politicians SET party=COALESCE(?,party), constituency=COALESCE(?,constituency), state=COALESCE(?,state), position=COALESCE(?,position) WHERE politician_id=?",
            (party, constituency, state, position, pid)
        )
        conn.commit()
        return pid
    try:
        cur = conn.execute(
            "INSERT INTO politicians (name, party, constituency, state, position) VALUES (?, ?, ?, ?, ?)",
            (name, party, constituency, state, position)
        )
        conn.commit()
        return cur.lastrowid
    except Exception:
        return None


def insert_case(conn, pol_id, case_number=None, court=None, ipc_sections=None,
                case_type="criminal", case_status=None, charges_summary=None,
                source_url=None):
    try:
        conn.execute(
            "INSERT OR IGNORE INTO politician_cases (politician_id, case_number, court, case_type, case_status, ipc_sections, charges_summary, source, source_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pol_id, case_number, court, case_type, case_status, ipc_sections, charges_summary, "myneta.info", source_url)
        )
        conn.commit()
        return True
    except Exception:
        return False


def insert_property(conn, pol_id, year, total_assets=None, liabilities=None):
    try:
        if total_assets:
            conn.execute(
                "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
                (pol_id, year, "total_assets", "Election affidavit", total_assets)
            )
        if liabilities:
            conn.execute(
                "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
                (pol_id, year, "liabilities", "Election affidavit", liabilities)
            )
        conn.commit()
        return True
    except Exception:
        return False


def parse_amount(value):
    if not value:
        return None
    cleaned = re.sub(r"[Rs\$\s,~]", "", str(value))
    m = re.search(r'([\d.]+)', cleaned)
    if m:
        return float(m.group(1))
    return None


def extract_year_from_path(election_path):
    m = re.search(r'(\d{4})', election_path)
    return int(m.group(1)) if m else 2024


def get_constituency_links(page, base_url):
    """Get all constituency links from an election listing page using Playwright."""
    links = []
    try:
        page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)
        # Find links to constituency pages
        anchors = page.query_selector_all("a[href*='constituency_id']")
        seen = set()
        for a in anchors:
            href = a.get_attribute("href")
            if href and "constituency_id" in href:
                if not href.startswith("http"):
                    href = base_url.rstrip("/") + "/" + href.lstrip("/")
                if href not in seen:
                    seen.add(href)
                    links.append(href)
    except Exception as e:
        logger.debug(f"Error getting constituencies from {base_url}: {e}")
    return links


def scrape_constituency(page, url, conn, position, state, year):
    """Scrape candidates from a constituency page."""
    stats = {"politicians": 0, "cases": 0, "properties": 0}

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(1.5)
    except Exception as e:
        logger.debug(f"Error loading {url}: {e}")
        return stats

    content = page.content()
    if "Page Not Found" in content[:500]:
        return stats

    # Find the candidates table
    table_match = re.search(
        r'<table[^>]*>.*?SNo.*?Candidate.*?Party.*?Criminal Cases.*?</table>',
        content, re.DOTALL
    )
    if not table_match:
        table_match = re.search(
            r'<table[^>]*>.*?Candidate.*?Party.*?Criminal.*?</table>',
            content, re.DOTALL
        )
    if not table_match:
        return stats

    table_html = table_match.group(0)
    rows = re.findall(r'<tr[^>]*>(.*?)</tr>', table_html, re.DOTALL)

    # Extract constituency name from page
    title_match = re.search(r'List of Candidates in (.*?) :', content)
    constituency = title_match.group(1) if title_match else None

    for row_html in rows[1:]:
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row_html, re.DOTALL)
        if len(cells) < 7:
            continue

        clean = [re.sub(r'<[^>]+>', '', c).strip() for c in cells]

        sno, name, party = clean[0], clean[1], clean[2]
        criminal_text = clean[3]
        education = clean[4]
        age_text = clean[5]
        assets_text = clean[6]
        liabilities_text = clean[7] if len(clean) > 7 else None

        if not name or len(name) < 2:
            continue
        if name.lower() in ['name', 'candidate', '#', 'sno', 's.no', '']:
            continue

        pol_id = insert_politician(conn, name, party=party, constituency=constituency, state=state, position=position)
        if not pol_id:
            continue
        stats["politicians"] += 1

        # Criminal cases
        criminal_count = 0
        try:
            criminal_count = int(re.search(r'\d+', criminal_text).group()) if criminal_text else 0
        except (ValueError, AttributeError):
            pass

        if criminal_count > 0:
            # Try to find profile link
            profile_match = re.search(
                r'href="(index\.php\?action=show_candidates&constituency_id=\d+&candidate_id=\d+)"',
                row_html
            )
            if profile_match:
                # Build profile URL from current page URL
                path_part = url.split('?')[0]
                profile_url = f"{path_part}?{profile_match.group(1).split('?')[1] if '?' in profile_match.group(1) else profile_match.group(1)}"
                # Simpler: just use the base + href
                base = url.rsplit('index.php', 1)[0] if 'index.php' in url else url.rsplit('?', 1)[0]
                profile_url = f"{base}{profile_match.group(1)}"

                case_details = scrape_profile(page, profile_url)
                for case in case_details:
                    if insert_case(conn, pol_id, **case):
                        stats["cases"] += 1
            else:
                # Record count without details
                for _ in range(criminal_count):
                    insert_case(conn, pol_id, charges_summary="Criminal case (count from summary table)")
                    stats["cases"] += 1

        # Assets
        assets_amount = parse_amount(assets_text)
        liabilities_amount = parse_amount(liabilities_text)
        if assets_amount and assets_amount > 0:
            if insert_property(conn, pol_id, year, total_assets=assets_amount, liabilities=liabilities_amount):
                stats["properties"] += 1

    return stats


def scrape_profile(page, url):
    """Scrape case details from a candidate profile page."""
    cases = []
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        time.sleep(1)
        content = page.content()

        # Find criminal cases table
        table_match = re.search(
            r'<table[^>]*>.*?IPC.*?Section.*?</table>',
            content, re.DOTALL
        )
        if not table_match:
            table_match = re.search(
                r'<table[^>]*>.*?Criminal.*?Case.*?</table>',
                content, re.DOTALL
            )

        if not table_match:
            return cases

        table_html = table_match.group(0)
        rows = re.findall(r'<tr[^>]*>(.*?)</tr>', table_html, re.DOTALL)

        for row_html in rows[1:]:
            cells = re.findall(r'<td[^>]*>(.*?)</td>', row_html, re.DOTALL)
            if len(cells) < 2:
                continue
            clean = [re.sub(r'<[^>]+>', '', c).strip() for c in cells]

            case = {}
            if len(clean) >= 4:
                case["ipc_sections"] = clean[0] if clean[0] else None
                case["case_number"] = clean[1] if clean[1] else None
                case["court"] = clean[2] if clean[2] else None
                case["case_status"] = clean[3] if clean[3] else None
                if len(clean) > 4:
                    case["charges_summary"] = clean[4] if clean[4] else None
                case["source_url"] = url

            if case.get("ipc_sections") or case.get("charges_summary"):
                cases.append(case)

    except Exception as e:
        logger.debug(f"Error scraping profile {url}: {e}")

    return cases


def main():
    conn = get_db()

    # Check what's already scraped
    existing_elections = set()
    try:
        rows = conn.execute("""
            SELECT DISTINCT source_url FROM politician_cases
            WHERE source='myneta.info' AND source_url IS NOT NULL
        """).fetchall()
        for (url,) in rows:
            if url:
                # Extract election path
                m = re.search(r'myneta\.info/([^/]+(?:/\d{4})?)/', url)
                if m:
                    existing_elections.add(m.group(1))
    except Exception:
        pass

    logger.info(f"Total elections: {len(ELECTIONS)}")
    logger.info(f"Already have data for {len(existing_elections)} election paths")

    total_stats = {"politicians": 0, "cases": 0, "properties": 0}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
        )
        page = context.new_page()

        for i, (election_path, position, state) in enumerate(ELECTIONS):
            year = extract_year_from_path(election_path)
            base_url = f"https://www.myneta.info/{election_path}/"

            logger.info(f"\n[{i+1}/{len(ELECTIONS)}] {election_path}")

            try:
                const_links = get_constituency_links(page, base_url)
                logger.info(f"  Found {len(const_links)} constituencies")

                if not const_links:
                    logger.info(f"  No constituencies found, skipping")
                    continue

                election_stats = {"politicians": 0, "cases": 0, "properties": 0}

                for j, const_url in enumerate(const_links):
                    stats = scrape_constituency(page, const_url, conn, position, state, year)
                    election_stats["politicians"] += stats["politicians"]
                    election_stats["cases"] += stats["cases"]
                    election_stats["properties"] += stats["properties"]

                    if (j + 1) % 10 == 0:
                        logger.info(f"  [{j+1}/{len(const_links)}] +{election_stats['politicians']} pol, +{election_stats['cases']} cases, +{election_stats['properties']} props")

                    time.sleep(2)

                total_stats["politicians"] += election_stats["politicians"]
                total_stats["cases"] += election_stats["cases"]
                total_stats["properties"] += election_stats["properties"]

                logger.info(f"  {election_path}: {election_stats['politicians']} pol, {election_stats['cases']} cases, {election_stats['properties']} props")

            except Exception as e:
                logger.error(f"  Error: {e}")

            time.sleep(2)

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
