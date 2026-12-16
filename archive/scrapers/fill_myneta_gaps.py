"""MyNeta Gap Filler - optimized batch version."""
import sqlite3, re, json, os, time, sys, logging
from datetime import datetime
from difflib import SequenceMatcher
from urllib.parse import quote
import requests
from bs4 import BeautifulSoup

DB_PATH = "data/news.db"
PROGRESS_PATH = "data/myneta_deep_progress.json"
LOG_PATH = "data/logs/myneta_fill_gaps.log"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
DELAY = 0.25

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, mode='a'), logging.StreamHandler(sys.stdout)])
logger = logging.getLogger(__name__)

PHASE = sys.argv[1] if len(sys.argv) > 1 else "1"
# Phase 1: re-scrape already-matched candidates from progress file
# Phase 2: search for unmatched politicians
# Phase "1b": incremental checkpoint resume

def normalize_name(name):
    if not name: return ""
    name = re.sub(r'\s+', ' ', name.strip())
    for p in [r'\bAdv\b\.?\s*',r'\bProf\b\.?\s*',r'\bDr\b\.?\s*',r'\bShri\b\.?\s*',
              r'\bSmt\b\.?\s*',r'\bMr\.\s*',r'\bSri\b\.?\s*']:
        name = re.sub(f'^{p}', '', name, flags=re.IGNORECASE)
    name = re.sub(r'\s+(Alias|Urf|S/O|W/O|D/O)\s+.*', '', name, flags=re.IGNORECASE)
    return name.strip().upper()

def name_sim(n1, n2):
    a, b = normalize_name(n1).lower(), normalize_name(n2).lower()
    if a == b: return 1.0
    if a in b or b in a: return 0.95
    return SequenceMatcher(None, a, b).ratio()

class Filler:
    def __init__(self):
        os.makedirs("data/logs", exist_ok=True)
        self.conn = sqlite3.connect(DB_PATH, timeout=60)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.progress = self._load_progress()
        self.stats = {"scraped":0,"inserted":0,"searched":0,"matched_new":0,"zero_cases":0}

    def _load_progress(self):
        if os.path.exists(PROGRESS_PATH):
            with open(PROGRESS_PATH) as f:
                return json.load(f)
        return {"state_index": {}}

    def _save_progress(self):
        with open(PROGRESS_PATH, "w") as f:
            json.dump(self.progress, f, indent=2)

    def fetch(self, url):
        for attempt in range(3):
            try:
                r = self.session.get(url, timeout=25)
                if r.status_code == 200 and len(r.text) > 100:
                    return r.text
                time.sleep(1.5 * attempt)
            except Exception as e:
                if attempt < 2:
                    time.sleep(1.5 * attempt)
        return None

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
                for i,h in enumerate(headers):
                    if any(k in h for k in kw): return i
                return -1
            fi=ci(['fir','crime no']); cai=ci(['case no.','case no','case number'])
            coi=ci(['court']); ii=ci(['ipc']); oi=ci(['other']); pi=ci(['punishment'])
            for row in rows[1:]:
                cells = [c.get_text(' ',strip=True) for c in row.find_all('td')]
                if not any(cells): continue
                case = {"source_url":url,"case_status":"convicted" if is_conv else "pending","case_type":"criminal",
                        "fir_number":"","case_number":"","court":"","ipc_sections":"","other_sections":"",
                        "charges_summary":"","police_station":"","verdict":"","sentence":""}
                if fi>=0 and fi<len(cells): case["fir_number"]=cells[fi]; case["charges_summary"]=cells[fi]
                if cai>=0 and cai<len(cells): case["case_number"]=cells[cai]
                if not case["case_number"] and is_conv and len(cells)>0:
                    c0=cells[0]
                    if c0 and not c0.isdigit() and len(c0)>3: case["case_number"]=c0
                if not case["case_number"]: case["case_number"]=case.get("fir_number","")
                if coi>=0 and coi<len(cells): case["court"]=cells[coi]
                if ii>=0 and ii<len(cells): case["ipc_sections"]=cells[ii]
                if oi>=0 and oi<len(cells): case["other_sections"]=cells[oi]
                if is_conv and pi>=0 and pi<len(cells):
                    case["verdict"]="convicted"; case["sentence"]=cells[pi]
                cases.append(case)
        return cases

    def update_db(self, pid, cases):
        self.conn.execute("DELETE FROM politician_cases WHERE politician_id=? AND (case_number LIKE 'MYNETA-%' OR ipc_sections IS NULL OR ipc_sections = '')", (pid,))
        inserted = 0
        for case in cases:
            cn = case.get("case_number","") or case.get("fir_number","") or f"MYNETA-CASE-{pid}-{int(time.time())}"
            try:
                self.conn.execute("""
                    INSERT OR IGNORE INTO politician_cases
                    (politician_id,case_number,court,case_type,case_status,ipc_sections,other_sections,fir_number,police_station,charges_summary,verdict,sentence,source,source_url)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (pid,cn,case.get("court",""),case.get("case_type","criminal"),case.get("case_status","pending"),
                      case.get("ipc_sections",""),case.get("other_sections",""),case.get("fir_number",""),
                      case.get("police_station",""),case.get("charges_summary",""),case.get("verdict",""),
                      case.get("sentence",""),"myneta.info",case.get("source_url","")))
                inserted += 1
            except: pass
        self.conn.commit()
        return inserted

    def search_myneta(self, name):
        url = f"https://www.myneta.info/search_myneta.php?q={quote(name)}"
        html = self.fetch(url)
        if not html: return []
        results = []
        soup = BeautifulSoup(html, 'html.parser')
        for a in soup.find_all('a', href=re.compile(r'candidate\.php\?candidate_id=(\d+)')):
            href = a['href']; text = a.get_text(strip=True)
            m = re.search(r'/([^/]+)/candidate\.php\?candidate_id=(\d+)', href)
            if m and text and len(text)>2:
                results.append((m.group(1), int(m.group(2)), text))
        return results

    def find_best_match(self, db_name, results, thresh=0.6):
        norm_db = normalize_name(db_name); best_score=thresh; best=None
        for election,cid,cname in results:
            score = name_sim(norm_db, cname)
            spaced = re.sub(r'(?<=[a-z])(?=[A-Z])',' ',cname)
            spaced = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])',' ',spaced)
            score = max(score, name_sim(norm_db, spaced))
            if score > best_score: best_score=score; best=(election,cid,cname)
        return best, best_score

    def phase1(self):
        items = [(int(k.split(":")[1]),v) for k,v in self.progress.items()
                 if k.startswith("pid:") and isinstance(v,dict) and v.get("matched") and "candidate_id" in v and "election" in v]
        already_done = sum(1 for _,v in items if v.get("done") and v.get("cases",0)>0)
        todo = [(pid,v) for pid,v in items if not v.get("done") or v.get("cases",0)==0]
        logger.info(f"Phase 1: {len(todo)} to scrape ({already_done} already done with cases)")

        count = 0
        for pid, info in todo:
            election=info["election"]; cid=info["candidate_id"]
            cases = self.scrape_candidate(election, cid)
            if cases:
                inserted = self.update_db(pid, cases)
                self.stats["inserted"]+=inserted; self.stats["scraped"]+=len(cases)
                self.progress[f"pid:{pid}"].update({"done":True,"cases":len(cases),"inserted":inserted})
            else:
                self.progress[f"pid:{pid}"].update({"done":True,"cases":0,"inserted":0})
                self.stats["zero_cases"]+=1
            count+=1
            if count%50==0:
                logger.info(f"  [{count}/{len(todo)}] +{self.stats['inserted']} cases")
                self._save_progress()
            time.sleep(DELAY)
        self._save_progress()
        logger.info(f"Phase 1 done: {count} done, {self.stats['inserted']} inserted, {self.stats['zero_cases']} zero-case")

    def phase2(self):
        all_pols = self.conn.execute("""
            SELECT DISTINCT pc.politician_id,p.name,p.party,p.state
            FROM politician_cases pc JOIN politicians p ON pc.politician_id=p.politician_id
            WHERE pc.ipc_sections IS NULL OR pc.ipc_sections=''
        """).fetchall()
        # Politicians already handled in phase1 or otherwise matched with cases
        done_pids = set()
        for k,v in self.progress.items():
            if k.startswith("pid:") and isinstance(v,dict) and v.get("done") and v.get("cases",0)>0:
                done_pids.add(int(k.split(":")[1]))
        todo = [(pid,name,party,state) for pid,name,party,state in all_pols if pid not in done_pids]
        logger.info(f"Phase 2: {len(todo)} politicians to search")

        count=0
        for pid,name,party,state in todo:
            self.stats["searched"]+=1
            results = self.search_myneta(name)
            if not results:
                self.progress[f"pid:{pid}"]={"matched":False,"searched":True}
                count+=1
                if count%50==0: self._save_progress()
                time.sleep(DELAY); continue
            best,score = self.find_best_match(name, results)
            if best:
                election,cid,cname=best
                self.stats["matched_new"]+=1
                self.progress[f"pid:{pid}"]={"matched":True,"election":election,"candidate_id":cid,"candidate_name":cname,"score":round(score,3)}
                cases = self.scrape_candidate(election,cid)
                if cases:
                    inserted = self.update_db(pid,cases)
                    self.stats["inserted"]+=inserted; self.stats["scraped"]+=len(cases)
                    self.progress[f"pid:{pid}"].update({"done":True,"cases":len(cases),"inserted":inserted})
                    if count%20==0: logger.info(f"  pid:{pid} ({name}) -> {election}#{cid}: {len(cases)} cases")
                else:
                    self.progress[f"pid:{pid}"].update({"done":True,"cases":0,"inserted":0})
            else:
                self.progress[f"pid:{pid}"]={"matched":False,"searched":True}
            count+=1
            if count%30==0:
                logger.info(f"  [{count}/{len(todo)}] searched, {self.stats['matched_new']} new matches, +{self.stats['inserted']} cases")
                self._save_progress()
            time.sleep(DELAY)
        self._save_progress()
        logger.info(f"Phase 2 done: {count} searched, {self.stats['matched_new']} new matches, +{self.stats['inserted']} cases")

    def report(self):
        tc = self.conn.execute("SELECT COUNT(*) FROM politician_cases").fetchone()[0]
        ipc = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections!=''").fetchone()[0]
        conv = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='convicted'").fetchone()[0]
        pend = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='pending'").fetchone()[0]
        acqu = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='acquitted'").fetchone()[0]
        wd = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE case_status='withdrawn'").fetchone()[0]
        ph = self.conn.execute("SELECT COUNT(*) FROM politician_cases WHERE ipc_sections IS NULL OR ipc_sections=''").fetchone()[0]
        logger.info(f"\n{'='*60}\nFINAL REPORT\n{'='*60}")
        logger.info(f"Cases: {tc} | IPC: {ipc} ({ipc*100/tc:.1f}%) | Placeholders: {ph}")
        logger.info(f"Convicted: {conv} | Pending: {pend} | Acquitted: {acqu} | Withdrawn: {wd}")
        logger.info(f"This run: +{self.stats['inserted']} cases, {self.stats['searched']} searches, {self.stats['matched_new']} new matches")
        return {"tc":tc,"ipc":ipc,"ph":ph,"conv":conv,"pend":pend,"acqu":acqu,"wd":wd,"ins":self.stats['inserted']}

    def run(self):
        logger.info(f"\n{'='*60}\nMyNeta Gap Filler started at {datetime.now()}\n{'='*60}")
        if PHASE=="1" or PHASE=="all":
            self.phase1()
        if PHASE=="2" or PHASE=="all":
            self.phase2()
        self.report()
        self._save_progress()

    def close(self):
        self.conn.close(); self.session.close()

if __name__=="__main__":
    f=Filler()
    try:
        f.run()
    finally:
        f.close()
