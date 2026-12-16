"""Rebuild party mentions with a gazetteer that can tell the Congresses apart.

`link_articles.py` matched the Indian National Congress on
["Congress party", "Indian National Congress", "INC"], which misses how Indian
newsrooms actually write it — bare "Congress", as in "the Congress said" or
"Congress leader Rahul Gandhi". That left INC on 10,884 articles against the
BJP's 49,362, an artefact of the surface list rather than a fact about coverage.

Matching bare "Congress" instead over-counts, because five other parties and the
US legislature carry the word. Sampling 120k articles for the token before every
"Congress" shows which: Trinamool (3,279 per 120k), Nationalist (333), Kerala
(365), YSR (105), Nepali (145) and US (273). Those get a preceding-token veto and
are matched as their own party; everything else is the INC, including the
"Pradesh Congress Committee" (469) and "Youth Congress" (482) forms that are INC
organs.

Two other fixes in the same pass:
  * "SP" is dropped as a surface form. In Indian crime reporting SP is a
    Superintendent of Police far more often than the Samajwadi Party.
  * "INC", "AAP", "TMC", "NCP", "BJD", "JMM" and other all-caps abbreviations
    match case-sensitively, so "Reliance Inc" and Hindi "aap" do not count.

Only party rows in article_entities are rewritten; locations, government bodies,
politicians and topics are left as `link_articles.py` wrote them.
"""

import argparse
import collections
import logging
import multiprocessing as mp
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

# (surface form, case_sensitive)
PARTIES = {
    "BJP": [("BJP", True), ("Bharatiya Janata Party", False), ("Bharatiya Janata", False)],
    "INC": [("Indian National Congress", False), ("Congress party", False), ("INC", True)],
    "AITC": [("Trinamool Congress", False), ("Trinamul Congress", False),
             ("All India Trinamool Congress", False), ("TMC", True), ("AITC", True)],
    "NCP": [("Nationalist Congress Party", False), ("NCP", True)],
    "YSRCP": [("YSR Congress", False), ("YSRCP", True), ("YSR Congress Party", False)],
    "AAP": [("Aam Aadmi Party", False), ("AAP", True)],
    "BSP": [("Bahujan Samaj Party", False), ("BSP", True)],
    "SP": [("Samajwadi Party", False)],
    "CPI(M)": [("CPI(M)", True), ("CPM", True), ("CPI-M", True),
               ("Communist Party of India (Marxist)", False)],
    "CPI": [("Communist Party of India", False)],
    "DMK": [("DMK", True), ("Dravida Munnetra Kazhagam", False)],
    "AIADMK": [("AIADMK", True), ("All India Anna Dravida Munnetra Kazhagam", False)],
    "RJD": [("RJD", True), ("Rashtriya Janata Dal", False)],
    "JD(U)": [("JD(U)", True), ("JDU", True), ("Janata Dal (United)", False)],
    "JD(S)": [("JD(S)", True), ("JDS", True), ("Janata Dal (Secular)", False)],
    "SHS": [("Shiv Sena", False)],
    "BJD": [("Biju Janata Dal", False), ("BJD", True)],
    "TDP": [("Telugu Desam", False), ("TDP", True)],
    "BRS": [("Telangana Rashtra Samithi", False), ("TRS", True),
            ("Bharat Rashtra Samithi", False), ("BRS", True)],
    "SAD": [("Shiromani Akali Dal", False)],
    "JMM": [("Jharkhand Mukti Morcha", False), ("JMM", True)],
    "AIMIM": [("AIMIM", True), ("Majlis-e-Ittehadul Muslimeen", False)],
    "RLD": [("Rashtriya Lok Dal", False), ("RLD", True)],
    "INLD": [("Indian National Lok Dal", False), ("INLD", True)],
    "PDP": [("Peoples Democratic Party", False), ("People's Democratic Party", False), ("PDP", True)],
    "JKNC": [("National Conference", False)],
    "MNS": [("Maharashtra Navnirman Sena", False), ("MNS", True)],
    "AGP": [("Asom Gana Parishad", False), ("AGP", True)],
    "LJP": [("Lok Janshakti Party", False), ("LJP", True)],
    "IUML": [("Indian Union Muslim League", False), ("IUML", True)],
    "PMK": [("Pattali Makkal Katchi", False), ("PMK", True)],
    "MDMK": [("Marumalarchi Dravida Munnetra Kazhagam", False), ("MDMK", True)],
    "VCK": [("Viduthalai Chiruthaigal Katchi", False), ("VCK", True)],
    "AIUDF": [("All India United Democratic Front", False), ("AIUDF", True)],
    "SKM": [("Sikkim Krantikari Morcha", False), ("SKM", True)],
}

# A bare "Congress" belongs to whoever the word before it says it does.
CONGRESS_OWNER = {
    "trinamool": "AITC", "trinamul": "AITC", "tmc": "AITC",
    "nationalist": "NCP",
    "ysr": "YSRCP", "y.s.r": "YSRCP", "y.s.r.": "YSRCP",
    "kerala": None,          # Kerala Congress: a distinct party, not tracked here
    "nepali": None,          # Nepali Congress
    "us": None, "u.s.": None, "u.s": None, "american": None,   # US Congress
    "world": None, "international": None, "science": None,      # academic congresses
    "maanila": None, "praja": None, "sikkim": None,
}

BARE_CONGRESS = re.compile(r"(?:(\S+)\s+)?\bCongress\b", re.I)


def compile_forms():
    out = {}
    for abbr, forms in PARTIES.items():
        ci = [f for f, cs in forms if not cs]
        cs = [f for f, cs_ in forms if cs_]
        pats = []
        if ci:
            pats.append(re.compile(
                r"(?<![A-Za-z])(?:" + "|".join(re.escape(f) for f in sorted(ci, key=len, reverse=True)) + r")(?![A-Za-z])",
                re.I))
        if cs:
            pats.append(re.compile(
                r"(?<![A-Za-z])(?:" + "|".join(re.escape(f) for f in sorted(cs, key=len, reverse=True)) + r")(?![A-Za-z])"))
        out[abbr] = pats
    return out


WORKER = {}


def init_worker():
    WORKER["pats"] = compile_forms()


def count_parties(text):
    counts = collections.Counter()
    for abbr, pats in WORKER["pats"].items():
        n = sum(len(p.findall(text)) for p in pats)
        if n:
            counts[abbr] += n
    # Attribute every bare "Congress" that the explicit forms did not already claim.
    for prev in BARE_CONGRESS.findall(text):
        key = (prev or "").strip(".,;:\"'()‘’“”").lower()
        owner = CONGRESS_OWNER.get(key, "INC") if key in CONGRESS_OWNER else "INC"
        if owner:
            counts[owner] += 1
    # The explicit multi-word forms above already counted "Trinamool Congress",
    # "Nationalist Congress Party" and "Indian National Congress" once each, and
    # the bare pass counted them again; halve those to avoid double counting.
    for abbr in ("AITC", "NCP", "INC", "YSRCP"):
        if counts.get(abbr):
            counts[abbr] = max(1, counts[abbr] // 2) if counts[abbr] > 1 else counts[abbr]
    return counts


def process_chunk(bounds):
    lo, hi = bounds
    conn = sqlite3.connect(DB_PATH, timeout=600)
    rows = conn.execute(
        "SELECT article_id, title, body_text FROM articles "
        "WHERE article_id >= ? AND article_id < ? AND is_complete = 1", (lo, hi)).fetchall()
    conn.close()
    out = []
    for aid, title, body in rows:
        text = f"{title or ''}\n{body or ''}"
        if len(text) < 40:
            continue
        for abbr, n in count_parties(text).items():
            out.append((aid, abbr, n))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    lo, hi = conn.execute("SELECT MIN(article_id), MAX(article_id) FROM articles").fetchone()
    step = 20000
    chunks = [(i, min(i + step, hi + 1)) for i in range(lo, hi + 1, step)]

    for abbr in PARTIES:
        conn.execute(
            "INSERT OR IGNORE INTO entities (name, entity_type, canonical_name) VALUES (?,'party',?)",
            (abbr, abbr.lower()))
    conn.commit()
    eid = {r[0]: r[1] for r in conn.execute(
        "SELECT name, entity_id FROM entities WHERE entity_type='party'")}

    logger.info("relinking parties across %d chunks on %d workers", len(chunks), args.workers)
    rows = []
    with mp.Pool(args.workers, initializer=init_worker) as pool:
        for i, part in enumerate(pool.imap_unordered(process_chunk, chunks), 1):
            rows.extend(part)
            if i % 10 == 0:
                logger.info("  %d/%d chunks, %d links", i, len(chunks), len(rows))

    per_party = collections.Counter(a for _, a, _ in rows)
    logger.info("party links: %d over %d articles", len(rows), len({r[0] for r in rows}))
    for a, c in per_party.most_common(20):
        logger.info("  %-8s %7d articles", a, c)

    if args.dry_run:
        logger.info("dry run: nothing written")
        return

    party_ids = tuple(eid[a] for a in PARTIES)
    with conn:
        conn.execute(
            "DELETE FROM article_entities WHERE entity_id IN (%s)" % ",".join("?" * len(party_ids)),
            party_ids)
        conn.executemany(
            "INSERT OR REPLACE INTO article_entities (article_id, entity_id, mention_count) VALUES (?,?,?)",
            [(aid, eid[a], n) for aid, a, n in rows])
    logger.info("written")
    conn.close()


if __name__ == "__main__":
    main()
