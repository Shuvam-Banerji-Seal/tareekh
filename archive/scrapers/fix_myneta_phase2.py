#!/usr/bin/env python3
"""Phase 2&3: Search MyNeta for unmatched politicians & extract case details.

Fast approach: use nish.space API for bulk matching, then scrape MyNeta
candidate pages for case details. Saves progress incrementally.
"""

import sqlite3, re, json, os, time, sys, logging
from datetime import datetime
from difflib import SequenceMatcher
from urllib.parse import quote
import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler("data/logs/myneta_fix_unmatched.log", mode='a'),
              logging.StreamHandler(sys.stdout)])
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
PROGRESS_PATH = "data/myneta_fix_progress.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
DELAY = 0.3
API_BASE = "https://nish.space/my_neta"

STATE_SLUGS = [
    "andhra_pradesh", "arunachal_pradesh", "assam", "bihar", "chattisgarh",
    "delhi", "goa", "gujarat", "haryana", "himachal_pradesh",
    "jammu_and_kashmir", "jharkhand", "karnataka", "kerala", "madhya_pradesh",
    "maharashtra", "manipur", "meghalaya", "mizoram", "nagaland", "odisha",
    "puducherry", "punjab", "rajasthan", "sikkim", "tamil_nadu", "telangana",
    "tripura", "uttarakhand", "uttar_pradesh", "west_bengal",
]


class FixScraper:
    def __init__(self):
        self.conn = sqlite3.connect(DB_PATH, timeout=60)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=OFF")
        self.progress = self._load_progress()
        self.api_cache = {}  # election/state -> [(name, party, criminal_cases, ...)]
        self.seen_myneta_urls = set()

    def _load_progress(self):
        if os.path.exists(PROGRESS_PATH):
            with open(PROGRESS_PATH) as f:
                return json.load(f)
        return {"phase2_start": datetime.now().isoformat(), "processed_pids": [], "unmatched": []}

    def _save_progress(self):
        self.progress["last_updated"] = datetime.now().isoformat()
        with open(PROGRESS_PATH, "w") as f:
            json.dump(self.progress, f, indent=2)

    def fetch(self, url, retries=3):
        for attempt in range(retries):
            try:
                r = requests.get(url, headers=HEADERS, timeout=20)
                if r.status_code == 200 and len(r.text) > 100:
                    return r.text
                time.sleep(2 ** attempt)
            except requests.RequestException:
                time.sleep(2 ** attempt)
        return None

    def fetch_json(self, url, retries=3):
        for attempt in range(retries):
            try:
                r = requests.get(url, headers=HEADERS, timeout=20)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                time.sleep(2 ** attempt)
        return None

    def normalize_name(self, name):
        if not name:
            return ""
        name = re.sub(r'\s+', ' ', name.strip())
        for p in [r'\bAdv\b\.?\s*', r'\bProf\b\.?\s*', r'\bDr\b\.?\s*', r'\bShri\b\.?\s*',
                  r'\bSmt\b\.?\s*', r'\bMr\.\s*', r'\bSri\b\.?\s*', r'\bSmt\.\s*', r'\bShri\.\s*']:
            name = re.sub(f'^{p}', '', name, flags=re.IGNORECASE)
        name = re.sub(r'\s+(Alias|Urf|S/O|W/O|D/O)\s+.*$', '', name, flags=re.IGNORECASE)
        name = re.sub(r'\s*\([^)]*\)\s*$', '', name)
        return name.strip()

    def name_sim(self, n1, n2):
        a, b = self.normalize_name(n1).lower(), self.normalize_name(n2).lower()
        if a == b:
            return 1.0
        if a in b or b in a:
            return 0.95
        return SequenceMatcher(None, a, b).ratio()

    def load_api_data(self):
        """Load all MP and MLA data from nish.space API into cache."""
        if self.api_cache:
            return
        logger.info("Loading API data...")

        # MPs
        data = self.fetch_json(f"{API_BASE}/mps")
        if data and "mps" in data:
            self.api_cache["mps"] = data["mps"]
            logger.info(f"  MPs: {len(data['mps'])}")

        # MLAs per state
        for slug in STATE_SLUGS:
            data = self.fetch_json(f"{API_BASE}/mlas/{slug}")
            if data and "mlas" in data:
                key = f"mlas_{slug}"
                self.api_cache[key] = data["mlas"]
                logger.info(f"  MLAs {slug}: {len(data['mlas'])}")
            time.sleep(0.1)

        logger.info(f"API cache loaded: {sum(len(v) for v in self.api_cache.values())} total records")

    def scrape_candidate_cases(self, url):
        """Extract criminal case details from MyNeta candidate page."""
        if url in self.seen_myneta_urls:
            return []
        self.seen_myneta_urls.add(url)

        html = self.fetch(url)
        if not html:
            return []

        cases = []
        soup = BeautifulSoup(html, 'html.parser')
        for table in soup.find_all('table'):
            text = table.get_text()
            if 'IPC' not in text and 'FIR' not in text and 'Punishment' not in text:
                continue
            rows = table.find_all('tr')
            if len(rows) < 2:
                continue
            is_conv = 'punishment' in text.lower()
            headers = [th.get_text(strip=True).lower() for th in rows[0].find_all(['th', 'td'])]

            def col_idx(kws):
                for i, h in enumerate(headers):
                    if any(k in h for k in kws):
                        return i
                return -1

            fi = col_idx(['fir', 'crime no'])
            cai = col_idx(['case no.', 'case no', 'case number'])
            coi = col_idx(['court'])
            ii = col_idx(['ipc'])
            oi = col_idx(['other'])
            pi = col_idx(['punishment'])

            for row in rows[1:]:
                cells = [c.get_text(' ', strip=True) for c in row.find_all('td')]
                if not any(cells):
                    continue
                case = {"source_url": url, "case_status": "convicted" if is_conv else "pending", "case_type": "criminal"}
                if fi >= 0 and fi < len(cells):
                    case["fir_number"] = cells[fi]
                    case["charges_summary"] = cells[fi]
                if cai >= 0 and cai < len(cells):
                    case["case_number"] = cells[cai]
                elif is_conv and len(cells) > 0:
                    case["case_number"] = cells[0]
                else:
                    case["case_number"] = case.get("fir_number", "")
                if coi >= 0 and coi < len(cells):
                    case["court"] = cells[coi]
                if ii >= 0 and ii < len(cells):
                    case["ipc_sections"] = cells[ii]
                if oi >= 0 and oi < len(cells):
                    case["other_sections"] = cells[oi]
                if pi >= 0 and pi < len(cells):
                    case["verdict"] = "convicted"
                    case["sentence"] = cells[pi]
                cases.append(case)
        return cases

    def search_myneta(self, name):
        """Search myneta.info by name, return (election, cid, url, cname) list.

        MyNeta search compresses spaces in candidate names (e.g. 'Narendra Modi'
        becomes 'NarendraModi'), so we use space-stripped comparison.
        """
        clean = self.normalize_name(name)
        if not clean or len(clean) < 3:
            return []
        url = f"https://www.myneta.info/search_myneta.php?q={quote(clean)}"
        html = self.fetch(url)
        if not html:
            return []

        results = []
        soup = BeautifulSoup(html, 'html.parser')
        seen_ids = set()
        seen_names = set()

        # Method 1: parse candidate links from search result table
        for a in soup.find_all('a', href=True):
            m = re.search(r'/([^/]+)/candidate\.php\?candidate_id=(\d+)', a['href'])
            if m:
                election = m.group(1)
                cid = int(m.group(2))
                cname_raw = a.get_text(strip=True)
                if cname_raw and len(cname_raw) > 2 and 'javascript' not in cname_raw.lower():
                    cname = cname_raw
                    # MyNeta removes spaces from names in search results
                    if cid not in seen_ids:
                        seen_ids.add(cid)
                        page_url = f"https://myneta.info/{election}/candidate.php?candidate_id={cid}"
                        results.append((election, cid, cname, page_url))
        
        # Method 2: parse the search result table directly for candidate names
        # MyNeta tables: Candidate Name | Party | Constituency Name | Election | Criminal
        for table in soup.find_all('table'):
            rows = table.find_all('tr')
            for row in rows[1:]:
                cells = row.find_all('td')
                if len(cells) >= 5:
                    cname = cells[0].get_text(strip=True) if cells[0].get_text(strip=True) else ''
                    # Find candidate link in this row
                    a_tag = cells[0].find('a')
                    if a_tag and a_tag.get('href'):
                        mm = re.search(r'/([^/]+)/candidate\.php\?candidate_id=(\d+)', a_tag['href'])
                        if mm and cname:
                            cid = int(mm.group(2))
                            election = mm.group(1)
                            if cid not in seen_ids:
                                seen_ids.add(cid)
                                page_url = f"https://myneta.info/{election}/candidate.php?candidate_id={cid}"
                                results.append((election, cid, cname, page_url))
        
        return results

    def update_db_cases(self, pid, cases):
        """Replace placeholder cases with real ones."""
        self.conn.execute(
            "DELETE FROM politician_cases WHERE politician_id=? AND (ipc_sections IS NULL OR ipc_sections = '')",
            (pid,))
        inserted = 0
        for case in cases:
            cn = case.get("case_number", "")
            if not cn:
                cn = case.get("fir_number", f"MYNETA-CASE-{pid}")
            try:
                self.conn.execute("""
                    INSERT OR IGNORE INTO politician_cases
                    (politician_id, case_number, court, case_type, case_status,
                     ipc_sections, other_sections, fir_number, police_station,
                     charges_summary, verdict, sentence, source, source_url)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (pid, cn, case.get("court", ""), case.get("case_type", "criminal"),
                      case.get("case_status", "pending"), case.get("ipc_sections", ""),
                      case.get("other_sections", ""), case.get("fir_number", ""),
                      case.get("police_station", ""), case.get("charges_summary", ""),
                      case.get("verdict", ""), case.get("sentence", ""),
                      "myneta.info", case.get("source_url", "")))
                inserted += 1
            except sqlite3.IntegrityError:
                pass
        self.conn.commit()
        return inserted

    def name_sim_myneta(self, db_name, search_name):
        """Compare names, accounting for MyNeta's space compression."""
        a = self.normalize_name(db_name).lower().replace(' ', '')
        b = search_name.lower().replace(' ', '')
        # Remove common prefixes
        for p in ['adv', 'prof', 'dr', 'shri', 'smt', 'mr', 'sri']:
            if a.startswith(p):
                a = a[len(p):]
            if b.startswith(p):
                b = b[len(p):]
        if a == b:
            return 1.0
        if a in b or b in a:
            return 0.95
        return SequenceMatcher(None, a, b).ratio()

    def process_politician(self, pid, name, party, position, state, case_count, placeholder_count):
        """Find and fill case details for one politician."""
        need_fill = placeholder_count > 0 or case_count == 0

        # Try multiple name variants for search
        name_variants = [name]
        # Remove leading initials like "K. " or "P. "
        no_initials = re.sub(r'^[A-Z]\.\s*', '', name).strip()
        if no_initials != name:
            name_variants.append(no_initials)
        # Remove party prefix
        no_party = re.sub(r'^[A-Z]+\.?\s*', '', name).strip()
        if no_party not in name_variants:
            name_variants.append(no_party)
        # Just the first and last name
        parts = name.split()
        if len(parts) > 2:
            name_variants.append(f"{parts[0]} {parts[-1]}")

        tried_cids = set()
        for variant in name_variants:
            search_results = self.search_myneta(variant)
            for election, cid, cname, page_url in search_results:
                if cid in tried_cids:
                    continue
                tried_cids.add(cid)
                sc = self.name_sim_myneta(name, cname)
                if sc >= 0.75 or (sc >= 0.7 and party and party.lower() in cname.lower()):
                    cases = self.scrape_candidate_cases(page_url)
                    if cases:
                        inserted = self.update_db_cases(pid, cases)
                        return True, election, cid, cname, sc, inserted

        return False, None, None, None, None, 0

    def run(self):
        logger.info("=" * 60)
        logger.info("PHASE 2&3: SEARCH MYNETA & EXTRACT CASE DETAILS")
        logger.info("=" * 60)

        processed = set(self.progress.get("processed_pids", []))
        logger.info(f"Already processed: {len(processed)}")

        cursor = self.conn.cursor()
        targets = cursor.execute("""
            SELECT p.politician_id, p.name, p.party, p.position, p.state, p.constituency,
                   COUNT(pc.case_id) as case_count,
                   SUM(CASE WHEN pc.ipc_sections IS NULL OR pc.ipc_sections = '' THEN 1 ELSE 0 END) as placeholder_count
            FROM politicians p
            LEFT JOIN politician_cases pc ON p.politician_id = pc.politician_id
            GROUP BY p.politician_id
            HAVING placeholder_count > 0 OR case_count = 0
            ORDER BY case_count DESC, placeholder_count DESC
        """).fetchall()
        targets = [r for r in targets if r[0] not in processed]

        logger.info(f"Target politicians this run: {len(targets)}")
        stats = {"searched": 0, "matched": 0, "inserted": 0}
        batch_log = 10

        for idx, (pid, name, party, position, state, constituency, case_count, placeholder_count) in enumerate(targets):
            if pid in processed:
                continue

            found, election, cid, cname, score, inserted = self.process_politician(
                pid, name, party, position, state, case_count, placeholder_count)

            stats["searched"] += 1
            if found:
                stats["matched"] += 1
                stats["inserted"] += inserted
                logger.info(f"[{idx + 1}/{len(targets)}] PID {pid}: {name} -> {election}#{cid} ({inserted} cases)")
            else:
                logger.info(f"[{idx + 1}/{len(targets)}] PID {pid}: {name} -> no match")
                self.progress.setdefault("unmatched", []).append({
                    "pid": pid, "name": name, "party": party, "state": state
                })

            self.progress.setdefault("processed_pids", []).append(pid)
            processed.add(pid)

            if (idx + 1) % batch_log == 0:
                self._save_progress()
                filled = self.conn.execute(
                    "SELECT COUNT(*) FROM politician_cases WHERE ipc_sections IS NOT NULL AND ipc_sections != ''"
                ).fetchone()[0]
                logger.info(f"  [Batch] Searched: {stats['searched']}, Matched: {stats['matched']}, "
                           f"Inserted: {stats['inserted']}, Total filled: {filled}")

            time.sleep(DELAY)

        self._save_progress()
        filled = self.conn.execute(
            "SELECT COUNT(*) FROM politician_cases WHERE ipc_sections IS NOT NULL AND ipc_sections != ''"
        ).fetchone()[0]
        total = self.conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
        ph = self.conn.execute(
            "SELECT COUNT(*) FROM politician_cases WHERE ipc_sections IS NULL OR ipc_sections = ''"
        ).fetchone()[0]
        nc = self.conn.execute("""
            SELECT COUNT(*) FROM politicians p
            LEFT JOIN politician_cases pc ON p.politician_id = pc.politician_id
            WHERE pc.case_id IS NULL
        """).fetchone()[0]

        logger.info("\n" + "=" * 60)
        logger.info("FINAL REPORT")
        logger.info("=" * 60)
        logger.info(f"This run: searched={stats['searched']}, matched={stats['matched']}, inserted={stats['inserted']}")
        logger.info(f"DB: politicians={self.conn.execute('SELECT COUNT(*) FROM politicians').fetchone()[0]}, "
                    f"cases={total}, filled={filled}, placeholders={ph}, no_case_pols={nc}")
        logger.info(f"Unmatched total: {len(self.progress.get('unmatched', []))}")

    def close(self):
        self.conn.close()


if __name__ == "__main__":
    s = FixScraper()
    try:
        s.run()
    finally:
        s.close()
