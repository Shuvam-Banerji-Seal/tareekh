"""Scrape MyNeta.info politician data with criminal cases using Playwright."""

import sqlite3
import re
import time
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

LOK_SABHA_URLS = [
    "https://www.myneta.info/LokSabha2024/",
    "https://www.myneta.info/LokSabha2019/",
    "https://www.myneta.info/LokSabha2014/",
    "https://www.myneta.info/LokSabha2009/",
    "https://www.myneta.info/LokSabha2004/",
    "https://www.myneta.info/LokSabha1999/",
]

STATE_URLS = [
    "https://www.myneta.info/Uttar_Pradesh/2022/",
    "https://www.myneta.info/Uttar_Pradesh/2017/",
    "https://www.myneta.info/Maharashtra/2024/",
    "https://www.myneta.info/Maharashtra/2019/",
    "https://www.myneta.info/Bihar/2020/",
    "https://www.myneta.info/Bihar/2015/",
    "https://www.myneta.info/West_Bengal/2021/",
    "https://www.myneta.info/West_Bengal/2016/",
    "https://www.myneta.info/Tamil_Nadu/2021/",
    "https://www.myneta.info/Tamil_Nadu/2016/",
    "https://www.myneta.info/Karnataka/2023/",
    "https://www.myneta.info/Karnataka/2018/",
    "https://www.myneta.info/Gujarat/2022/",
    "https://www.myneta.info/Gujarat/2017/",
    "https://www.myneta.info/Rajasthan/2023/",
    "https://www.myneta.info/Rajasthan/2018/",
    "https://www.myneta.info/Madhya_Pradesh/2023/",
    "https://www.myneta.info/Madhya_Pradesh/2018/",
    "https://www.myneta.info/Telangana/2023/",
    "https://www.myneta.info/Telangana/2018/",
    "https://www.myneta.info/Kerala/2021/",
    "https://www.myneta.info/Kerala/2016/",
    "https://www.myneta.info/Andhra_Pradesh/2024/",
    "https://www.myneta.info/Andhra_Pradesh/2019/",
    "https://www.myneta.info/Odisha/2024/",
    "https://www.myneta.info/Odisha/2019/",
    "https://www.myneta.info/Punjab/2022/",
    "https://www.myneta.info/Punjab/2017/",
    "https://www.myneta.info/Haryana/2024/",
    "https://www.myneta.info/Haryana/2019/",
    "https://www.myneta.info/Jharkhand/2024/",
    "https://www.myneta.info/Jharkhand/2019/",
    "https://www.myneta.info/Chhattisgarh/2023/",
    "https://www.myneta.info/Chhattisgarh/2018/",
    "https://www.myneta.info/Assam/2021/",
    "https://www.myneta.info/Assam/2016/",
    "https://www.myneta.info/Delhi/2020/",
    "https://www.myneta.info/Delhi/2015/",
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
    except Exception:
        return None


def insert_case(conn, pol_id, ipc_sections=None, case_number=None, court=None, status=None, description=None):
    try:
        conn.execute(
            "INSERT INTO politician_cases (politician_id, case_number, court, ipc_sections, status, verdict) VALUES (?, ?, ?, ?, ?, ?)",
            (pol_id, case_number, court, ipc_sections, status, description)
        )
        conn.commit()
        return True
    except Exception:
        return False


def insert_property(conn, pol_id, total_assets=None, year=None):
    try:
        conn.execute(
            "INSERT INTO politician_properties (politician_id, year, asset_type, description, value) VALUES (?, ?, ?, ?, ?)",
            (pol_id, year or 2024, "total_assets", "Election affidavit", total_assets)
        )
        conn.commit()
        return True
    except Exception:
        return False


def parse_amount(value):
    if not value:
        return None
    cleaned = re.sub(r"[Rs\$\s,]", "", str(value))
    try:
        return float(cleaned)
    except ValueError:
        return None


def determine_position(url):
    url_lower = url.lower()
    if "loksabha" in url_lower:
        return "MP (Lok Sabha)"
    elif "rajyasabha" in url_lower:
        return "MP (Rajya Sabha)"
    else:
        return "MLA"


def extract_state_from_url(url):
    m = re.search(r"myneta\.info/([A-Za-z_]+)/\d{4}", url)
    if m:
        return m.group(1).replace("_", " ")
    return None


def scrape_election_page(page, url, conn):
    """Scrape all candidates from a MyNeta election page."""
    stats = {"politicians": 0, "cases": 0, "properties": 0}
    position = determine_position(url)
    state = extract_state_from_url(url)

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        time.sleep(5)
    except Exception as e:
        logger.warning(f"Failed to load {url}: {e}")
        return stats

    # Find all tables
    tables = page.query_selector_all("table")
    if not tables:
        logger.warning(f"No tables found on {url}")
        return stats

    # Find the main candidates table (usually the largest one)
    best_table = None
    max_rows = 0
    for table in tables:
        rows = table.query_selector_all("tr")
        if len(rows) > max_rows:
            max_rows = len(rows)
            best_table = table

    if not best_table or max_rows < 3:
        logger.warning(f"No candidate table found on {url}")
        return stats

    # Get headers
    header_row = best_table.query_selector("tr")
    headers = []
    for th in header_row.query_selector_all("th, td"):
        text = th.inner_text().strip().lower()
        headers.append(text)

    # Map column indices
    col_map = {}
    for i, h in enumerate(headers):
        if "name" in h and "name" not in col_map:
            col_map["name"] = i
        elif "party" in h and "party" not in col_map:
            col_map["party"] = i
        elif "constituency" in h and "constituency" not in col_map:
            col_map["constituency"] = i
        elif "criminal" in h and "criminal" not in col_map:
            col_map["criminal"] = i
        elif "asset" in h and "total" in h and "asset" not in col_map:
            col_map["assets"] = i
        elif "asset" in h and "asset" not in col_map:
            col_map["assets"] = i

    if "name" not in col_map:
        # Try to find name column by position
        col_map["name"] = 1
        if len(headers) > 2:
            col_map["party"] = 2
        if len(headers) > 3:
            col_map["constituency"] = 3
        if len(headers) > 4:
            col_map["criminal"] = 4
        if len(headers) > 5:
            col_map["assets"] = 5

    # Get candidate links
    candidate_links = {}
    rows = best_table.query_selector_all("tr")
    for row in rows[1:]:  # Skip header
        cells = row.query_selector_all("td")
        if len(cells) < 2:
            continue

        # Get name and profile link
        name_cell = cells[col_map.get("name", 1)] if len(cells) > col_map.get("name", 1) else cells[1]
        name = name_cell.inner_text().strip()

        # Find profile link
        link_el = name_cell.query_selector("a")
        if link_el:
            href = link_el.get_attribute("href")
            if href:
                if not href.startswith("http"):
                    href = "https://www.myneta.info" + href
                candidate_links[name] = href

    # Process each row
    for row in rows[1:]:
        cells = row.query_selector_all("td")
        if len(cells) < 2:
            continue

        # Extract data
        name_idx = col_map.get("name", 1)
        party_idx = col_map.get("party", 2)
        const_idx = col_map.get("constituency", 3)
        criminal_idx = col_map.get("criminal", 4)
        assets_idx = col_map.get("assets", 5)

        name = cells[name_idx].inner_text().strip() if len(cells) > name_idx else None
        party = cells[party_idx].inner_text().strip() if len(cells) > party_idx else None
        constituency = cells[const_idx].inner_text().strip() if len(cells) > const_idx else None

        criminal_text = cells[criminal_idx].inner_text().strip() if len(cells) > criminal_idx else "0"
        assets_text = cells[assets_idx].inner_text().strip() if len(cells) > assets_idx else None

        if not name or len(name) < 2:
            continue

        # Skip if name looks like a header
        if name.lower() in ["name", "candidate", "#", "s.no", "sno"]:
            continue

        # Insert politician
        pol_id = insert_politician(conn, name, party=party, constituency=constituency, state=state, position=position)
        if not pol_id:
            continue

        stats["politicians"] += 1

        # Parse criminal cases
        criminal_count = 0
        try:
            criminal_count = int(re.search(r"\d+", criminal_text).group()) if criminal_text else 0
        except (ValueError, AttributeError):
            pass

        if criminal_count > 0:
            # Try to get case details from profile page
            profile_url = candidate_links.get(name)
            if profile_url:
                case_details = scrape_profile_cases(page, profile_url)
                for case in case_details:
                    if insert_case(conn, pol_id, **case):
                        stats["cases"] += 1
            else:
                # Just record the count
                for _ in range(criminal_count):
                    insert_case(conn, pol_id, description=f"Criminal case (count from summary)")
                    stats["cases"] += 1

        # Parse assets
        assets_amount = parse_amount(assets_text)
        if assets_amount and assets_amount > 0:
            if insert_property(conn, pol_id, total_assets=assets_amount):
                stats["properties"] += 1

    return stats


def scrape_profile_cases(page, url):
    """Scrape case details from a candidate profile page."""
    cases = []
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        time.sleep(2)

        # Find all tables
        tables = page.query_selector_all("table")
        for table in tables:
            headers = []
            header_row = table.query_selector("tr")
            if header_row:
                for th in header_row.query_selector_all("th, td"):
                    headers.append(th.inner_text().strip().lower())

            # Check if this is a criminal cases table
            header_text = " ".join(headers)
            if not any(kw in header_text for kw in ["ipc", "section", "criminal", "case", "charge"]):
                continue

            # Extract case rows
            rows = table.query_selector_all("tr")
            for row in rows[1:]:
                cells = row.query_selector_all("td")
                if len(cells) < 2:
                    continue

                texts = [c.inner_text().strip() for c in cells]
                case = {}

                for i, header in enumerate(headers):
                    if i >= len(texts):
                        break
                    value = texts[i]
                    if not value:
                        continue

                    if "ipc" in header or "section" in header:
                        case["ipc_sections"] = value
                    elif "case" in header and "no" in header:
                        case["case_number"] = value
                    elif "court" in header:
                        case["court"] = value
                    elif "status" in header:
                        case["status"] = value
                    elif "charge" in header or "detail" in header or "desc" in header:
                        case["description"] = value

                if case.get("ipc_sections") or case.get("description"):
                    cases.append(case)

    except Exception as e:
        logger.debug(f"Error scraping cases from {url}: {e}")

    return cases


def main():
    from playwright.sync_api import sync_playwright

    conn = get_db()
    total_stats = {"politicians": 0, "cases": 0, "properties": 0}

    all_urls = LOK_SABHA_URLS + STATE_URLS
    logger.info(f"Total election pages to scrape: {len(all_urls)}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(30000)

        for i, url in enumerate(all_urls):
            logger.info(f"\n[{i+1}/{len(all_urls)}] {url}")
            try:
                stats = scrape_election_page(page, url, conn)
                total_stats["politicians"] += stats["politicians"]
                total_stats["cases"] += stats["cases"]
                total_stats["properties"] += stats["properties"]
                logger.info(f"  Found: {stats['politicians']} politicians, {stats['cases']} cases, {stats['properties']} properties")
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
