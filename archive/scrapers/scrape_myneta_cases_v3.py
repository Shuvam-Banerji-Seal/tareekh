"""Scrape Indian politician criminal case data from MyNeta.info (ADR).

Uses Playwright for JS rendering. Scrapes summary pages for candidates with
criminal cases, then follows profile links for case details.
"""

import sqlite3
import re
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "/home/shuvam/codes/indian_news/data/news.db"
MYNETA_BASE = "https://www.myneta.info"

# Correct URL paths for each election (verified from myneta.info)
ELECTIONS = [
    # Lok Sabha
    ("LokSabha2024", "MP", None),
    ("LokSabha2019", "MP", None),
    ("ls2014", "MP", None),
    ("ls2009", "MP", None),
    ("loksabha2004", "MP", None),
    # State Assemblies - verified URL patterns
    ("uttarpradesh2022", "MLA", "Uttar Pradesh"),
    ("uttarpradesh2017", "MLA", "Uttar Pradesh"),
    ("up2012", "MLA", "Uttar Pradesh"),
    ("maharashtra2024", "MLA", "Maharashtra"),
    ("maharashtra2019", "MLA", "Maharashtra"),
    ("bihar2020", "MLA", "Bihar"),
    ("bihar2015", "MLA", "Bihar"),
    ("westbengal2021", "MLA", "West Bengal"),
    ("westbengal2016", "MLA", "West Bengal"),
    ("tamilnadu2021", "MLA", "Tamil Nadu"),
    ("tamilnadu2016", "MLA", "Tamil Nadu"),
    ("karnataka2023", "MLA", "Karnataka"),
    ("karnataka2018", "MLA", "Karnataka"),
    ("gujarat2022", "MLA", "Gujarat"),
    ("gujarat2017", "MLA", "Gujarat"),
    ("rajasthan2023", "MLA", "Rajasthan"),
    ("rajasthan2018", "MLA", "Rajasthan"),
    ("madhyapradesh2023", "MLA", "Madhya Pradesh"),
    ("madhyapradesh2018", "MLA", "Madhya Pradesh"),
    ("telangana2023", "MLA", "Telangana"),
    ("telangana2018", "MLA", "Telangana"),
    ("kerala2021", "MLA", "Kerala"),
    ("kerala2016", "MLA", "Kerala"),
    ("andhrapradesh2024", "MLA", "Andhra Pradesh"),
    ("andhrapradesh2019", "MLA", "Andhra Pradesh"),
    ("odisha2024", "MLA", "Odisha"),
    ("odisha2019", "MLA", "Odisha"),
    ("punjab2022", "MLA", "Punjab"),
    ("punjab2017", "MLA", "Punjab"),
    ("haryana2024", "MLA", "Haryana"),
    ("haryana2019", "MLA", "Haryana"),
    ("jharkhand2024", "MLA", "Jharkhand"),
    ("jharkhand2019", "MLA", "Jharkhand"),
    ("chhattisgarh2023", "MLA", "Chhattisgarh"),
    ("chhattisgarh2018", "MLA", "Chhattisgarh"),
    ("assam2021", "MLA", "Assam"),
    ("assam2016", "MLA", "Assam"),
    ("delhi2020", "MLA", "Delhi"),
    ("delhi2015", "MLA", "Delhi"),
    ("goa2022", "MLA", "Goa"),
    ("goa2017", "MLA", "Goa"),
    ("uttarakhand2022", "MLA", "Uttarakhand"),
    ("uttarakhand2017", "MLA", "Uttarakhand"),
    ("himachalpradesh2022", "MLA", "Himachal Pradesh"),
    ("himachalpradesh2017", "MLA", "Himachal Pradesh"),
]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def insert_politician(conn, name, party=None, constituency=None, state=None, position=None):
    if not name or len(name) < 3:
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
    except Exception as e:
        logger.debug(f"Insert politician error: {e}")
        return None


def insert_case(conn, pol_id, ipc_sections=None, fir_no=None, case_number=None,
                court=None, status=None, description=None):
    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (pol_id, fir_no or case_number, court, ipc_sections, status, description)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert case error: {e}")
        return False


def insert_property(conn, pol_id, total_assets=None, liabilities=None):
    try:
        if total_assets:
            conn.execute(
                "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) "
                "VALUES (?, ?, ?, ?, ?)",
                (pol_id, 2024, "total_assets", "Election affidavit", total_assets)
            )
        if liabilities:
            conn.execute(
                "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) "
                "VALUES (?, ?, ?, ?, ?)",
                (pol_id, 2024, "liabilities", "Election affidavit", liabilities)
            )
        conn.commit()
        return True
    except Exception as e:
        logger.debug(f"Insert property error: {e}")
        return False


def parse_amount(text):
    if not text:
        return None
    cleaned = re.sub(r"[Rs\s,~\xa0]", "", text)
    match = re.search(r"([\d.]+)", cleaned)
    if match:
        val = float(match.group(1))
        if "crore" in text.lower():
            return val * 10000000
        elif "lac" in text.lower():
            return val * 100000
        return val
    return None


def scrape_candidate_profile(page, election_path, candidate_url, conn):
    """Scrape criminal case details from a candidate's profile page."""
    cases = []
    try:
        # Build full URL
        if candidate_url.startswith("http"):
            full_url = candidate_url
        else:
            full_url = f"{MYNETA_BASE}/{election_path}/{candidate_url}"

        page.goto(full_url, wait_until="domcontentloaded", timeout=20000)
        time.sleep(1)

        body_text = page.inner_text("body")
        lines = body_text.split("\n")

        # Find "Details of Criminal Cases" section
        in_case_section = False
        in_pending = False
        in_convicted = False

        for i, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue

            if "Details of Criminal Cases" in line:
                in_case_section = True
                continue

            if in_case_section:
                if "Cases where Pending" in line:
                    in_pending = True
                    in_convicted = False
                    continue
                elif "Cases where Convicted" in line:
                    in_pending = False
                    in_convicted = True
                    continue
                elif "Disclaimer" in line or "Details of Movable" in line or "Data Readability" in line:
                    break

                if in_pending or in_convicted:
                    if "Serial No" in line or "No Cases" in line:
                        continue

                    parts = line.split("\t")
                    if len(parts) >= 4:
                        fir_no = parts[1].strip() if len(parts) > 1 else None
                        case_no = parts[2].strip() if len(parts) > 2 else None
                        court = parts[3].strip() if len(parts) > 3 else None
                        ipc = parts[4].strip() if len(parts) > 4 else None
                        details = parts[5].strip() if len(parts) > 5 else None

                        status = "pending" if in_pending else "convicted"
                        cases.append({
                            "ipc_sections": ipc,
                            "fir_no": fir_no or case_no,
                            "court": court,
                            "status": status,
                            "description": details,
                        })

        # Fallback: extract from IPC summary section
        if not cases:
            for i, line in enumerate(lines):
                if "Brief Details of IPC" in line or "Brief Details of BNS" in line:
                    for j in range(i+1, min(i+30, len(lines))):
                        charge_line = lines[j].strip()
                        if not charge_line or "Cases where" in charge_line or "Details of" in charge_line:
                            break
                        ipc_match = re.search(r"IPC Section-?(\d+)", charge_line)
                        if ipc_match:
                            cases.append({
                                "ipc_sections": f"IPC Section-{ipc_match.group(1)}",
                                "fir_no": None,
                                "court": None,
                                "status": "pending",
                                "description": charge_line,
                            })
                    break

    except Exception as e:
        logger.debug(f"Error scraping profile: {e}")

    return cases


def scrape_election_summary(page, election_path, position, state, conn):
    """Scrape the candidates-with-criminal-cases summary page for an election."""
    stats = {"politicians": 0, "cases": 0, "properties": 0}

    url = f"{MYNETA_BASE}/{election_path}/index.php?action=summary&subAction=crime&sort=candidate"
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        time.sleep(2)
    except Exception as e:
        logger.warning(f"  Timeout loading {election_path}: {e}")
        return stats

    title = page.title()
    if "Page Not Found" in title or "404" in title:
        logger.warning(f"  Page not found: {election_path}")
        return stats

    # Find candidates table
    table = None
    tables = page.query_selector_all("table")
    for t in tables:
        header = t.query_selector("tr")
        if header:
            ht = header.inner_text()
            if "Candidate" in ht and ("Criminal" in ht or "Crime" in ht):
                table = t
                break

    if not table:
        logger.warning(f"  No table found for {election_path}")
        return stats

    # Get max page
    pag_links = page.query_selector_all("a[href*='page=']")
    max_page = 1
    for link in pag_links:
        href = link.get_attribute("href") or ""
        m = re.search(r"page=(\d+)", href)
        if m:
            max_page = max(max_page, int(m.group(1)))

    logger.info(f"  {election_path}: {max_page} pages")

    for page_num in range(1, max_page + 1):
        try:
            if page_num > 1:
                page.goto(f"{url}&page={page_num}", wait_until="domcontentloaded", timeout=20000)
                time.sleep(2)
                tables = page.query_selector_all("table")
                for t in tables:
                    header = t.query_selector("tr")
                    if header and "Candidate" in header.inner_text():
                        table = t
                        break

            rows = table.query_selector_all("tr")
            for row in rows[1:]:
                cells = row.query_selector_all("td")
                if len(cells) < 5:
                    continue

                texts = [c.inner_text().strip() for c in cells]

                # Get candidate link
                link_el = row.query_selector("a[href*='candidate']")
                candidate_url = link_el.get_attribute("href") if link_el else None

                # Parse: Sno, Candidate, Constituency, Party, Criminal Cases, Education, Assets, Liabilities
                name = texts[1] if len(texts) > 1 else None
                constituency = texts[2] if len(texts) > 2 else None
                party = texts[3] if len(texts) > 3 else None
                crim_text = texts[4] if len(texts) > 4 else "0"
                assets_text = texts[6] if len(texts) > 6 else None
                liab_text = texts[7] if len(texts) > 7 else None

                try:
                    criminal_cases = int(re.search(r"\d+", crim_text).group())
                except:
                    criminal_cases = 0

                if not name or len(name) < 3:
                    continue

                pol_id = insert_politician(conn, name, party=party, constituency=constituency,
                                           state=state, position=position)
                if not pol_id:
                    continue
                stats["politicians"] += 1

                # Insert assets
                assets = parse_amount(assets_text)
                liab = parse_amount(liab_text)
                if assets or liab:
                    if insert_property(conn, pol_id, assets, liab):
                        stats["properties"] += 1

                # Scrape profile for case details
                if criminal_cases > 0 and candidate_url:
                    time.sleep(2)
                    cases = scrape_candidate_profile(page, election_path, candidate_url, conn)
                    for case in cases:
                        if insert_case(conn, pol_id, **case):
                            stats["cases"] += 1

        except Exception as e:
            logger.debug(f"  Page {page_num} error: {e}")

        if page_num % 10 == 0:
            logger.info(f"  {election_path} p{page_num}/{max_page}: "
                        f"{stats['politicians']} pol, {stats['cases']} cases")

    return stats


def main():
    from playwright.sync_api import sync_playwright

    conn = get_db()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(20000)

        total = {"politicians": 0, "cases": 0, "properties": 0}

        for election_path, position, state in ELECTIONS:
            logger.info(f"\n=== {election_path} ===")
            try:
                stats = scrape_election_summary(page, election_path, position, state, conn)
                total["politicians"] += stats["politicians"]
                total["cases"] += stats["cases"]
                total["properties"] += stats["properties"]
                logger.info(f"  Result: {stats['politicians']} pol, {stats['cases']} cases, {stats['properties']} props")
            except Exception as e:
                logger.error(f"  Failed: {e}")

        browser.close()

    total_pol = conn.execute("SELECT COUNT(*) FROM politicians").fetchone()[0]
    total_cases = conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
    total_props = conn.execute("SELECT COUNT(*) FROM politician_properties").fetchone()[0]

    logger.info(f"\n{'='*60}")
    logger.info(f"DONE: {total_pol} politicians, {total_cases} cases, {total_props} properties")
    logger.info(f"This run: {total}")

    conn.close()


if __name__ == "__main__":
    main()
