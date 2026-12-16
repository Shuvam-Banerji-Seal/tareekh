"""Link articles to politicians, named entities and tracked topics.

Fills article_politicians, entities/article_entities and article_topics, which
were created with the schema but never populated.

Matching is gazetteer-based rather than statistical: a politician is linked only
when their full multi-token name appears as a phrase, an entity when one of its
surface forms appears on a word boundary, and a topic when its keywords appear
inside (or near) the window in which the event was actually in the news.
"""

import argparse
import collections
import datetime
import logging
import multiprocessing as mp
import re
import sqlite3

import topics_catalog

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    handlers=[logging.FileHandler("link_articles.log"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa",
    "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala",
    "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland",
    "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
    "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Jammu and Kashmir",
    "Ladakh", "Puducherry", "Chandigarh", "Andaman and Nicobar Islands", "Lakshadweep",
]

PARTIES = {
    "BJP": ["BJP", "Bharatiya Janata Party"],
    "INC": ["Congress party", "Indian National Congress", "INC"],
    "AAP": ["Aam Aadmi Party", "AAP"],
    "BSP": ["Bahujan Samaj Party", "BSP"],
    "SP": ["Samajwadi Party"],
    "AITC": ["Trinamool Congress", "TMC", "AITC"],
    "CPI(M)": ["CPI(M)", "CPM", "Communist Party of India (Marxist)"],
    "CPI": ["Communist Party of India"],
    "DMK": ["DMK", "Dravida Munnetra Kazhagam"],
    "AIADMK": ["AIADMK", "All India Anna Dravida Munnetra Kazhagam"],
    "RJD": ["RJD", "Rashtriya Janata Dal"],
    "JD(U)": ["JD(U)", "Janata Dal (United)"],
    "SHS": ["Shiv Sena"],
    "NCP": ["Nationalist Congress Party", "NCP"],
    "BJD": ["Biju Janata Dal", "BJD"],
    "YSRCP": ["YSR Congress", "YSRCP"],
    "TDP": ["Telugu Desam", "TDP"],
    "TRS": ["Telangana Rashtra Samithi", "TRS", "BRS"],
    "SAD": ["Shiromani Akali Dal"],
    "JMM": ["Jharkhand Mukti Morcha", "JMM"],
}

GOVT_BODIES = {
    "Lok Sabha": ["Lok Sabha"],
    "Rajya Sabha": ["Rajya Sabha"],
    "Supreme Court": ["Supreme Court"],
    "Election Commission": ["Election Commission", "ECI"],
    "CBI": ["CBI", "Central Bureau of Investigation"],
    "Enforcement Directorate": ["Enforcement Directorate", "ED"],
    "NIA": ["National Investigation Agency", "NIA"],
    "RBI": ["Reserve Bank of India", "RBI"],
    "Parliament": ["Parliament"],
    "NITI Aayog": ["NITI Aayog", "Planning Commission"],
    "CAG": ["Comptroller and Auditor General", "CAG"],
    "Income Tax Department": ["Income Tax Department"],
    "NCRB": ["National Crime Records Bureau", "NCRB"],
}

TOPIC_KEYWORDS = {
    "Pokhran Nuclear Tests": ["pokhran", "nuclear test", "operation shakti"],
    "Gujarat Riots": ["godhra", "gujarat riots", "naroda patiya", "best bakery", "gulbarg society"],
    "India Shining Campaign": ["india shining", "bharat uday"],
    "Mumbai Attacks 26/11": ["26/11", "mumbai attacks", "mumbai terror attack", "kasab"],
    "Anna Hazare Anti-Corruption Movement": ["anna hazare", "jan lokpal", "lokpal bill", "india against corruption", "ramlila maidan"],
    "Nirbhaya Case": ["nirbhaya", "delhi gang rape", "december 16 gang rape"],
    "Narendra Modi PM Candidacy": ["prime ministerial candidate", "modi wave", "pm candidate"],
    "Demonetisation": ["demonetisation", "demonetization", "note ban", "notebandi"],
    "GST Implementation": ["goods and services tax", "gst rollout", "gst council"],
    "Pulwama Attack": ["pulwama", "balakot", "crpf convoy"],
    "Article 370 Abrogation": ["article 370", "article 35a", "abrogation of article"],
    "CAA-NRC Protests": ["citizenship amendment", "shaheen bagh", "caa protest", "nrc protest", "caa-nrc"],
    "COVID-19 Lockdown": ["covid", "coronavirus", "national lockdown", "sars-cov-2"],
    "Farm Laws Protests": ["farm laws", "farmers protest", "farmers' protest", "singhu border", "tikri border"],
    "Pegasus Spyware": ["pegasus", "nso group"],
    "Ram Mandir Construction": ["ram mandir", "ram temple", "ayodhya", "babri", "pran pratishtha"],
    "Electoral Bonds": ["electoral bond"],
}

# Religious/communal events and "how India is seen abroad" topics live in the
# shared catalogue so collection and tagging cannot drift apart.
TOPIC_KEYWORDS.update(topics_catalog.keyword_map())

# Events keep generating coverage after they end; allow a trailing window but
# reject matches long before the event existed.
LEAD_DAYS = 30
TRAIL_DAYS = 730


def norm_text(value):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", (value or "").lower()))


def norm_name(value):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z\s]", " ", (value or "").lower())).strip()


def build_gazetteers(conn):
    """politician index keyed by rarest token, plus entity surface forms.

    Names alone are not evidence: "Rohit Sharma" is both a Darjeeling MLA and the
    cricket captain. Only politicians who have won a Lok Sabha seat are matched on
    name alone; for everyone else the article must also mention their party, state
    or constituency.
    """
    prominent = {
        r[0]
        for r in conn.execute(
            """SELECT DISTINCT politician_id FROM election_results
               WHERE politician_id IS NOT NULL AND won = 1 AND election_type = 'lok_sabha'"""
        )
    }
    politicians = {}
    context = {}
    token_index = collections.defaultdict(list)
    token_freq = collections.Counter()
    raw = conn.execute(
        "SELECT politician_id, name, party, state, constituency FROM politicians"
    ).fetchall()
    for pid, name, party, state, constituency in raw:
        tokens = [t for t in norm_name(name).split() if len(t) > 1]
        if len(tokens) < 2 or len(" ".join(tokens)) < 10:
            continue
        politicians[pid] = " ".join(tokens)
        for t in tokens:
            token_freq[t] += 1
        terms = set()
        for form in PARTIES.get((party or "").strip().upper(), [party or ""]):
            form = norm_name(form)
            if len(form) >= 3:
                terms.add(form)
        for place in (state, constituency):
            place = norm_name(place)
            if len(place) >= 4 and place not in ("lok sabha", "rajya sabha"):
                terms.add(place)
        context[pid] = (pid in prominent, tuple(terms))
    for pid, phrase in politicians.items():
        # key on the least common token so the candidate list per article stays small
        key = min(phrase.split(), key=lambda t: (token_freq[t], -len(t)))
        token_index[key].append((pid, phrase, context[pid][0], context[pid][1]))
    logger.info(
        "%d politicians in gazetteer, %d of them match on name alone",
        len(politicians), sum(1 for v in context.values() if v[0]),
    )

    entities = []
    for abbr, forms in PARTIES.items():
        entities.append((abbr, "party", forms))
    for state in STATES:
        entities.append((state, "location", [state]))
    for body, forms in GOVT_BODIES.items():
        entities.append((body, "government_body", forms))
    return politicians, token_index, entities


def ensure_entities(conn, entities):
    for name, etype, _forms in entities:
        conn.execute(
            "INSERT OR IGNORE INTO entities (name, entity_type, canonical_name) VALUES (?,?,?)",
            (name, etype, name.lower()),
        )
    conn.commit()
    return {
        r[0]: r[1]
        for r in conn.execute("SELECT canonical_name, entity_id FROM entities").fetchall()
    }


def build_patterns(entities, entity_ids):
    out = []
    for name, _etype, forms in entities:
        eid = entity_ids[name.lower()]
        pattern = re.compile(
            r"(?<![A-Za-z])(" + "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True)) + r")(?![A-Za-z])",
            re.IGNORECASE,
        )
        out.append((eid, pattern))
    return out


def load_topics(conn):
    out = []
    for tid, name, start, end in conn.execute(
        "SELECT topic_id, name, start_date, end_date FROM topics"
    ):
        kws = TOPIC_KEYWORDS.get(name)
        if not kws:
            continue
        try:
            s = datetime.date.fromisoformat(start) - datetime.timedelta(days=LEAD_DAYS)
            e = datetime.date.fromisoformat(end) + datetime.timedelta(days=TRAIL_DAYS)
        except (TypeError, ValueError):
            s = e = None
        out.append((tid, kws, s, e))
    return out


WORKER = {}


def init_worker(token_index, entities, entity_ids, topics):
    WORKER["token_index"] = token_index
    WORKER["patterns"] = build_patterns(entities, entity_ids)
    WORKER["topics"] = topics


def process_chunk(bounds):
    lo, hi = bounds
    conn = sqlite3.connect(DB_PATH, timeout=300)
    rows = conn.execute(
        """SELECT article_id, title, body_text, published_date FROM articles
           WHERE article_id >= ? AND article_id < ?""",
        (lo, hi),
    ).fetchall()
    conn.close()

    token_index = WORKER["token_index"]
    patterns = WORKER["patterns"]
    topics = WORKER["topics"]

    pol_rows, ent_rows, top_rows = [], [], []
    for article_id, title, body, pub in rows:
        text = f"{title or ''} {body or ''}"
        if len(text) < 40:
            continue
        flat = norm_text(text)
        tokens = set(flat.split())

        seen = {}
        for tok in tokens:
            for pid, phrase, is_prominent, terms in token_index.get(tok, ()):
                if pid in seen:
                    continue
                count = flat.count(phrase)
                if not count:
                    continue
                if not is_prominent and not any(t in flat for t in terms):
                    continue
                seen[pid] = (count, phrase)
        title_flat = norm_text(title)
        for pid, (count, phrase) in seen.items():
            role = "subject" if phrase in title_flat else "mentioned"
            pol_rows.append((article_id, pid, role, count))

        for eid, pattern in patterns:
            hits = len(pattern.findall(text))
            if hits:
                ent_rows.append((article_id, eid, hits, 0))

        pub_date = None
        if pub:
            try:
                pub_date = datetime.date.fromisoformat(pub[:10])
            except ValueError:
                pub_date = None
        for tid, kws, start, end in topics:
            hits = sum(flat.count(k) for k in kws)
            if not hits:
                continue
            if pub_date and start and not (start <= pub_date <= end):
                continue
            top_rows.append((article_id, tid, min(1.0, hits / 5.0)))

    return pol_rows, ent_rows, top_rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=max(mp.cpu_count() - 2, 2))
    ap.add_argument("--chunk", type=int, default=5000)
    ap.add_argument("--limit-id", type=int, default=0, help="stop at this article_id (0 = all)")
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH, timeout=300)
    conn.execute("PRAGMA journal_mode=WAL")
    politicians, token_index, entities = build_gazetteers(conn)
    entity_ids = ensure_entities(conn, entities)
    topics = load_topics(conn)
    max_id = args.limit_id or conn.execute("SELECT MAX(article_id) FROM articles").fetchone()[0]
    logger.info(
        "gazetteer: %d politicians, %d entities, %d topics; scanning to article_id %d",
        len(politicians), len(entities), len(topics), max_id,
    )

    bounds = [(lo, lo + args.chunk) for lo in range(0, max_id + 1, args.chunk)]
    totals = collections.Counter()

    with mp.Pool(
        args.workers, initializer=init_worker, initargs=(token_index, entities, entity_ids, topics)
    ) as pool:
        for i, (pol_rows, ent_rows, top_rows) in enumerate(
            pool.imap_unordered(process_chunk, bounds), 1
        ):
            with conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO article_politicians (article_id, politician_id, role, mention_count) VALUES (?,?,?,?)",
                    pol_rows,
                )
                conn.executemany(
                    "INSERT OR REPLACE INTO article_entities (article_id, entity_id, mention_count, is_primary) VALUES (?,?,?,?)",
                    ent_rows,
                )
                conn.executemany(
                    "INSERT OR REPLACE INTO article_topics (article_id, topic_id, relevance_score) VALUES (?,?,?)",
                    top_rows,
                )
            totals["politicians"] += len(pol_rows)
            totals["entities"] += len(ent_rows)
            totals["topics"] += len(top_rows)
            if i % 20 == 0:
                logger.info("%d/%d chunks  %s", i, len(bounds), dict(totals))

    logger.info("done: %s", dict(totals))
    conn.close()


if __name__ == "__main__":
    main()
