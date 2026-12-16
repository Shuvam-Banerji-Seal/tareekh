"""MyNeta Deep Cases Scraper v5 - Efficient by-constituency matching.

For state assembly elections, only visits constituency pages that have 
politicians from our database. Uses target-driven approach.
"""

import sqlite3, re, json, os, time, sys, logging
from datetime import datetime
from difflib import SequenceMatcher
from collections import defaultdict
import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler("data/logs/myneta_deep_cases.log", mode='a'), logging.StreamHandler(sys.stdout)])
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"
PROGRESS_PATH = "data/myneta_deep_progress.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
DELAY = 0.3

# Correct election URLs
ELECTIONS = [
    ("LokSabha2024", True, None),
    ("LokSabha2019", True, None),
    ("loksabha2004", True, None),
    ("UttarPradesh2022", False, "Uttar Pradesh"), ("UttarPradesh2017", False, "Uttar Pradesh"),
    ("Maharashtra2024", False, "Maharashtra"), ("Maharashtra2019", False, "Maharashtra"),
    ("Bihar2020", False, "Bihar"), ("Bihar2015", False, "Bihar"),
    ("WestBengal2021", False, "West Bengal"), ("WestBengal2016", False, "West Bengal"),
    ("TamilNadu2021", False, "Tamil Nadu"), ("TamilNadu2016", False, "Tamil Nadu"),
    ("Karnataka2023", False, "Karnataka"), ("Karnataka2018", False, "Karnataka"),
    ("Gujarat2022", False, "Gujarat"), ("Gujarat2017", False, "Gujarat"),
    ("Rajasthan2023", False, "Rajasthan"), ("Rajasthan2018", False, "Rajasthan"),
    ("MadhyaPradesh2023", False, "Madhya Pradesh"), ("MadhyaPradesh2018", False, "Madhya Pradesh"),
    ("Telangana2023", False, "Telangana"), ("Telangana2018", False, "Telangana"),
    ("Kerala2021", False, "Kerala"), ("Kerala2016", False, "Kerala"),
    ("AndhraPradesh2024", False, "Andhra Pradesh"), ("AndhraPradesh2019", False, "Andhra Pradesh"),
    ("Odisha2024", False, "Odisha"), ("Odisha2019", False, "Odisha"),
    ("Punjab2022", False, "Punjab"), ("Punjab2017", False, "Punjab"),
    ("Haryana2024", False, "Haryana"), ("Haryana2019", False, "Haryana"),
    ("Jharkhand2024", False, "Jharkhand"), ("Jharkhand2019", False, "Jharkhand"),
    ("Chhattisgarh2023", False, "Chhattisgarh"), ("Chhattisgarh2018", False, "Chhattisgarh"),
    ("Assam2021", False, "Assam"), ("Assam2016", False, "Assam"),
    ("Delhi2020", False, "Delhi"), ("Delhi2015", False, "Delhi"),
]

STATE_IDS = {1:"ANDHRA PRADESH",2:"ARUNACHAL PRADESH",3:"ASSAM",4:"BIHAR",
    5:"CHANDIGARH",6:"CHHATTISGARH",7:"DADRA AND NAGAR HAVELI",
    8:"DAMAN AND DIU",9:"DELHI",10:"GOA",11:"GUJARAT",12:"HARYANA",
    13:"HIMACHAL PRADESH",14:"JAMMU AND KASHMIR",15:"JHARKHAND",
    16:"KARNATAKA",17:"KERALA",18:"LADAKH",19:"LAKSHADWEEP",
    20:"MADHYA PRADESH",21:"MAHARASHTRA",22:"MANIPUR",23:"MEGHALAYA",
    24:"MIZORAM",25:"NAGALAND",26:"ODISHA",27:"PUDUCHERRY",28:"PUNJAB",
    29:"RAJASTHAN",30:"SIKKIM",31:"TAMIL NADU",32:"TELANGANA",
    33:"TRIPURA",34:"UTTAR PRADESH",35:"UTTARAKHAND",36:"WEST BENGAL"}

DB_STATE_TO_MYNETA = {"Andaman and Nicobar":None,"Andaman And Nicobar Islands":None,
    "Andhra Pradesh":"ANDHRA PRADESH","Arunachal Pradesh":"ARUNACHAL PRADESH",
    "Assam":"ASSAM","Bihar":"BIHAR","Chandigarh":"CHANDIGARH",
    "Chattisgarh":"CHHATTISGARH","Chhattisgarh":"CHHATTISGARH",
    "Dadra and Nagar Haveli":"DADRA AND NAGAR HAVELI",
    "Daman and Diu":"DAMAN AND DIU","Delhi":"DELHI","Goa":"GOA",
    "Gujarat":"GUJARAT","Haryana":"HARYANA","Himachal Pradesh":"HIMACHAL PRADESH",
    "Jammu and Kashmir":"JAMMU AND KASHMIR","Jharkhand":"JHARKHAND",
    "Karnataka":"KARNATAKA","Kerala":"KERALA","Ladakh":"LADAKH",
    "Lakshadweep":"LAKSHADWEEP","Madhya Pradesh":"MADHYA PRADESH",
    "Maharashtra":"MAHARASHTRA","Manipur":"MANIPUR","Meghalaya":"MEGHALAYA",
    "Mizoram":"MIZORAM","Nagaland":"NAGALAND","NCT":"DELHI",
    "National Capital Territory Of Delhi":"DELHI","Odisha":"ODISHA",
    "Orissa":"ODISHA","Pondicherry":"PUDUCHERRY","Puducherry":"PUDUCHERRY",
    "Punjab":"PUNJAB","Rajasthan":"RAJASTHAN","Sikkim":"SIKKIM",
    "Tamil Nadu":"TAMIL NADU","Telangana":"TELANGANA","Tripura":"TRIPURA",
    "Uttar Pradesh":"UTTAR PRADESH","Uttarakhand":"UTTARAKHAND",
    "Uttaranchal":"UTTARAKHAND","West Bengal":"WEST BENGAL","Lok Sabha":None}

def normalize_name(name):
    if not name: return ""
    name = re.sub(r'\s+', ' ', name.strip())
    for p in [r'\bAdv\b\.?\s*',r'\bProf\b\.?\s*',r'\bDr\b\.?\s*',r'\bShri\b\.?\s*',
              r'\bSmt\b\.?\s*',r'\bMr\.\s*',r'\bSri\b\.?\s*',r'\bSmt\.\s*',r'\bShri\.\s*']:
        name = re.sub(f'^{p}', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\s+(Alias|Urf|S/O|W/O|D/O)\s+', ' ', name, flags=re.IGNORECASE)
    return name.strip()

def name_sim(n1, n2):
    a, b = normalize_name(n1).lower(), normalize_name(n2).lower()
    if a == b: return 1.0
    if a in b or b in a: return 0.95
    return SequenceMatcher(None, a, b).ratio()

class Scraper:
    def __init__(self):
        self.conn = sqlite3.connect(DB_PATH, timeout=60)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.progress = self._load()
        self.cache = {}  # (election, state_id_or_const_id) -> [(cid, name)]
    
    def _load(self):
        if os.path.exists(PROGRESS_PATH):
            with open(PROGRESS_PATH) as f:
                return json.load(f)
        return {"state_index": {}}
    
    def _save(self):
        with open(PROGRESS_PATH, "w") as f:
            json.dump(self.progress, f, indent=2)
    
    def fetch(self, url):
        for attempt in range(3):
            try:
                r = requests.get(url, headers=HEADERS, timeout=20)
                if r.status_code == 200 and len(r.text) > 100:
                    return r.text
                time.sleep(2 ** attempt)
            except requests.RequestException:
                time.sleep(2 ** attempt)
        return None
    
    def get_politicians_grouped(self):
        """Return dict: (db_state_norm, position, constituency_upper) -> [(pid, name)]"""
        rows = self.conn.execute("""
            SELECT p.politician_id, p.name, p.constituency, p.state, p.position, COUNT(pc.case_id)
            FROM politicians p JOIN politician_cases pc ON p.politician_id=pc.politician_id
            WHERE pc.case_number LIKE 'MYNETA-%'
            GROUP BY p.politician_id ORDER BY COUNT(pc.case_id) DESC
        """).fetchall()
        
        groups = defaultdict(list)
        for pid, name, const, state, pos, cnt in rows:
            s = DB_STATE_TO_MYNETA.get(state, state.upper() if state else None)
            c = (const or "").upper().strip()
            groups[(s, pos, c)].append((pid, name, cnt))
        return groups
    
    def get_ls_candidates(self, election, state_id):
        """Get all candidates for a LS state (paginated)."""
        key = ("ls", election, state_id)
        if key in self.cache:
            return self.cache[key]
        
        candidates = []
        page = 1
        while page <= 50:
            url = f"https://myneta.info/{election}/index.php?action=show_constituencies&state_id={state_id}&page={page}"
            html = self.fetch(url)
            if not html: break
            soup = BeautifulSoup(html, 'html.parser')
            found = 0
            for a in soup.find_all('a', href=True):
                m = re.search(r'candidate\.php\?candidate_id=(\d+)', a['href'])
                if m:
                    cid, cn = int(m.group(1)), a.get_text(strip=True)
                    if cn and len(cn) > 2 and not any(p == cid for p, _ in candidates):
                        candidates.append((cid, cn))
                        found += 1
            if found == 0: break
            page += 1
            time.sleep(DELAY)
        
        self.cache[key] = candidates
        return candidates
    
    def get_sa_constituency_candidates(self, election, const_id):
        """Get candidates for a specific SA constituency."""
        key = ("sa", election, const_id)
        if key in self.cache:
            return self.cache[key]
        
        url = f"https://myneta.info/{election}/index.php?action=show_candidates&constituency_id={const_id}"
        html = self.fetch(url)
        if not html: return []
        
        candidates = []
        soup = BeautifulSoup(html, 'html.parser')
        for a in soup.find_all('a', href=True):
            m = re.search(r'candidate\.php\?candidate_id=(\d+)', a['href'])
            if m:
                cid, cn = int(m.group(1)), a.get_text(strip=True)
                if cn and len(cn) > 2:
                    candidates.append((cid, cn))
        
        self.cache[key] = candidates
        return candidates
    
    def get_sa_constituency_map(self, election):
        """Get constituency_id -> name mapping for a SA election."""
        url = f"https://myneta.info/{election}/"
        html = self.fetch(url)
        if not html: return {}
        
        cons = {}
        for m in re.finditer(r'constituency_id=(\d+)[^>]*>([^<]+)</a>', html):
            cons[int(m.group(1))] = m.group(2).strip().upper()
        return cons
    
    def find_constituency_match(self, db_constituency, myneta_cons):
        """Find best matching constituency in MyNeta."""
        dbc = (db_constituency or "").upper().strip()
        if not dbc:
            return None
        # Remove parenthetical suffixes for matching
        dbc_clean = re.sub(r'\s*\([^)]*\)\s*', '', dbc).strip()
        
        best_score = 0.6
        best_id = None
        for cid, cname in myneta_cons.items():
            cname_clean = re.sub(r'\s*\([^)]*\)\s*', '', cname).strip()
            if dbc == cname or dbc_clean == cname_clean:
                return cid
            if dbc in cname or cname in dbc:
                return cid
            score = SequenceMatcher(None, dbc_clean, cname_clean).ratio()
            if score > best_score:
                best_score = score
                best_id = cid
        return best_id
    
    def process(self):
        groups = self.get_politicians_grouped()
        logger.info(f"Total groups ({len(groups)}): {sum(len(v) for v in groups.values())} politicians")
        
        # Track which PIDs have been matched
        matched_pids = set()
        
        # Process each election
        for idx, (election, is_ls, mla_state) in enumerate(ELECTIONS):
            logger.info(f"\n[{idx+1}/{len(ELECTIONS)}] {election} ({'LS' if is_ls else 'SA'})")
            
            for (db_state, db_pos, db_const), pols in groups.items():
                # Skip already matched
                pols_unmatched = [(pid, n, c) for pid, n, c in pols if pid not in matched_pids]
                if not pols_unmatched:
                    continue
                
                # Position match
                if db_pos and "MP" in db_pos and not is_ls: continue
                if db_pos and "MLA" in db_pos and is_ls: continue
                if not db_pos: continue  # skip unknown positions
                
                # State match
                if is_ls:
                    if not db_state or db_state not in STATE_IDS.values():
                        continue
                    state_id_list = [s for s, n in STATE_IDS.items() if n == db_state]
                    if not state_id_list: continue
                    state_id = state_id_list[0]
                    
                    candidates = self.get_ls_candidates(election, state_id)
                    if not candidates:
                        continue
                    
                    for pid, name, case_cnt in pols_unmatched:
                        best = None
                        best_score = 0.75
                        for cid, cn in candidates:
                            sc = name_sim(name, cn)
                            if sc > best_score:
                                best_score = sc
                                best = (cid, cn)
                        
                        if best:
                            self.progress[f"pid:{pid}"] = {"matched": True, "election": election, 
                                "candidate_id": best[0], "candidate_name": best[1], "score": round(best_score, 3)}
                            matched_pids.add(pid)
                        
                else:
                    # SA election - check state match
                    if mla_state.upper() != db_state:
                        continue
                    
                    # Get constituency mapping
                    cons_map = self.get_sa_constituency_map(election)
                    const_id = self.find_constituency_match(db_const, cons_map)
                    
                    if not const_id:
                        continue
                    
                    candidates = self.get_sa_constituency_candidates(election, const_id)
                    if not candidates:
                        continue
                    
                    for pid, name, case_cnt in pols_unmatched:
                        best = None
                        best_score = 0.75
                        for cid, cn in candidates:
                            sc = name_sim(name, cn)
                            if sc > best_score:
                                best_score = sc
                                best = (cid, cn)
                        
                        if best:
                            self.progress[f"pid:{pid}"] = {"matched": True, "election": election,
                                "candidate_id": best[0], "candidate_name": best[1], "score": round(best_score, 3)}
                            matched_pids.add(pid)
            
            self._save()
        
        # Mark unmatched
        all_pids = set()
        for pols in groups.values():
            for pid, _, _ in pols:
                all_pids.add(pid)
        for pid in all_pids:
            if pid not in matched_pids:
                self.progress[f"pid:{pid}"] = {"matched": False}
        
        logger.info(f"\nMatch result: {len(matched_pids)} / {len(all_pids)}")
        return len(matched_pids)
    
    def scrape_candidate(self, election, cid):
        url = f"https://myneta.info/{election}/candidate.php?candidate_id={cid}"
        html = self.fetch(url)
        if not html: return []
        
        cases = []
        soup = BeautifulSoup(html, 'html.parser')
        for table in soup.find_all('table'):
            text = table.get_text()
            if 'IPC' not in text and 'FIR' not in text and 'Punishment' not in text:
                continue
            rows = table.find_all('tr')
            if len(rows) < 2: continue
            is_conv = 'punishment' in text.lower()
            headers = [th.get_text(strip=True).lower() for th in rows[0].find_all(['th','td'])]
            def ci(kw):
                for i, h in enumerate(headers):
                    if any(k in h for k in kw): return i
                return -1
            fi = ci(['fir','crime no']); cai = ci(['case no.','case no','case number'])
            coi = ci(['court']); ii = ci(['ipc']); oi = ci(['other']); pi = ci(['punishment'])
            
            for row in rows[1:]:
                cells = [c.get_text(' ',strip=True) for c in row.find_all('td')]
                if not any(cells): continue
                case = {"source_url": url, "case_status": "convicted" if is_conv else "pending", "case_type": "criminal"}
                if fi >= 0 and fi < len(cells):
                    case["fir_number"] = cells[fi]
                    ps = re.search(r'(.+?)\s*Police\s*Station', cells[fi], re.IGNORECASE)
                    if ps: case["police_station"] = ps.group(0).strip()
                    case["charges_summary"] = cells[fi]
                if cai >= 0 and cai < len(cells):
                    case["case_number"] = cells[cai]
                elif is_conv and len(cells) > 0:
                    case["case_number"] = cells[0]
                else:
                    case["case_number"] = case.get("fir_number", "")
                if coi >= 0 and coi < len(cells): case["court"] = cells[coi]
                if ii >= 0 and ii < len(cells): case["ipc_sections"] = cells[ii]
                if oi >= 0 and oi < len(cells): case["other_sections"] = cells[oi]
                if pi >= 0 and pi < len(cells):
                    case["verdict"] = "convicted"
                    case["sentence"] = cells[pi]
                cases.append(case)
        return cases
    
    def update_db(self, pid, cases):
        self.conn.execute("DELETE FROM politician_cases WHERE politician_id=? AND case_number LIKE 'MYNETA-%'", (pid,))
        inserted = 0
        for case in cases:
            cn = case.get("case_number","")
            if not cn:
                cn = case.get("fir_number", f"MYNETA-CASE-{pid}")
            try:
                self.conn.execute("""
                    INSERT OR IGNORE INTO politician_cases 
                    (politician_id, case_number, court, case_type, case_status, 
                     ipc_sections, other_sections, fir_number, police_station,
                     charges_summary, verdict, sentence, source, source_url)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (pid, cn, case.get("court",""), case.get("case_type","criminal"),
                      case.get("case_status","pending"), case.get("ipc_sections",""),
                      case.get("other_sections",""), case.get("fir_number",""),
                      case.get("police_station",""), case.get("charges_summary",""),
                      case.get("verdict",""), case.get("sentence",""),
                      "myneta.info", case.get("source_url","")))
                inserted += 1
            except sqlite3.IntegrityError:
                pass
        self.conn.commit()
        return inserted
    
    def scrape_all(self):
        matched = [(k, v) for k, v in self.progress.items() 
                   if k.startswith("pid:") and isinstance(v, dict) and v.get("matched")]
        logger.info(f"\nScraping {len(matched)} candidates...")
        stats = {"scraped": 0, "inserted": 0}
        
        for idx, (key, info) in enumerate(matched):
            pid = int(key.split(":")[1])
            if info.get("done"):
                stats["scraped"] += info.get("cases", 0)
                stats["inserted"] += info.get("inserted", 0)
                continue
            
            cases = self.scrape_candidate(info["election"], info["candidate_id"])
            inserted = self.update_db(pid, cases) if cases else 0
            
            self.progress[key].update({"done": True, "cases": len(cases), "inserted": inserted})
            stats["scraped"] += len(cases)
            stats["inserted"] += inserted
            
            if (idx + 1) % 30 == 0:
                logger.info(f"  [{idx+1}/{len(matched)}] {cases} cases")
                self._save()
            time.sleep(DELAY)
        
        self._save()
        return stats
    
    def report(self):
        logger.info("\n" + "="*60 + "\nFINAL REPORT\n" + "="*60)
        db = self.conn
        logger.info(f"Politicians: {db.execute('SELECT COUNT(*) FROM politicians').fetchone()[0]}")
        tc = db.execute('SELECT COUNT(*) FROM politician_cases').fetchone()[0]
        ipc = db.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections!=''").fetchone()[0]
        court = db.execute("SELECT COUNT(*) FROM politician_cases WHERE court NOT IN ('','MyNeta.info')").fetchone()[0]
        conv = db.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='convicted'").fetchone()[0]
        logger.info(f"Cases: {tc} (IPC: {ipc}, Court: {court}, Convicted: {conv})")
        logger.info("\nTop 10:")
        for r in db.execute("""
            SELECT p.name,p.party,p.state,COUNT(pc.case_id),
                   SUM(CASE WHEN pc.ipc_sections!='' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN pc.case_status='convicted' THEN 1 ELSE 0 END)
            FROM politicians p JOIN politician_cases pc ON p.politician_id=pc.politician_id
            GROUP BY p.politician_id ORDER BY COUNT(pc.case_id) DESC LIMIT 10
        """).fetchall():
            logger.info(f"  {r[0]} ({r[1]}, {r[2]}): {r[3]} cases ({r[4]} IPC, {r[5]} convicted)")
    
    def run(self):
        self.progress = {"state_index": {}}
        self.process()
        stats = self.scrape_all()
        logger.info(f"\nScraped: {stats['scraped']} cases, Inserted: {stats['inserted']}")
        self.report()
    
    def close(self):
        self.conn.close()


if __name__ == "__main__":
    s = Scraper()
    try:
        s.run()
    finally:
        s.close()
