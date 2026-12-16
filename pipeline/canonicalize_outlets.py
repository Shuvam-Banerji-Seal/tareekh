"""Give every article the outlet that actually published its URL.

Two problems, both introduced by collection passes that created an outlet row
per crawl rather than per masthead:

  * One masthead, several outlet rows. tribuneindia.com is split across
    `the_tribune` and `tribune`; thehindu.com across `the_hindu` and `thehindu`;
    and a 2026 pass minted `indianexpress-com-80`, `thewire-in-80`,
    `rediff_com:80` from host:port strings. Per-outlet counts, owner
    concentration and any "how many outlets" claim are wrong while these stand.

  * Articles filed under the wrong masthead. 2,702 thequint.com articles sit
    under `moneycontrol` and 675 news18.com articles under `livewire` (which is
    The Wire's youth section, not News18), because the collector kept writing to
    the outlet it started the run with.

The fix is to resolve the outlet from the URL host, which is the only field that
cannot be wrong about who published a page. HOST_OUTLET maps every host in the
corpus to a slug; hosts left out keep whatever outlet they already have.

Run --dry-run first: it prints every move and merge without writing.
"""

import argparse
import collections
import logging
import re
import sqlite3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DB_PATH = "data/news.db"

# host -> canonical outlet slug. Sub-domains are listed separately where they are
# a different publication (frontline, The Wire Science) and folded in where they
# are the same newsroom on another CDN (m.*, www1.*, epaper.*).
HOST_OUTLET = {
    "indianexpress.com": "indian_express",
    "epaper.indianexpress.com": "indian_express",
    "expressgroup.indianexpress.com": "indian_express",
    "expressindia.com": "indian_express",
    "newindianexpress.com": "new_indian_express",
    "tribuneindia.com": "the_tribune",
    "timesofindia.indiatimes.com": "toi",
    "www1.timesofindia.indiatimes.com": "toi",
    "epaper.indiatimes.com": "toi",
    "indiatimes.com": "toi",
    "thehindu.com": "the_hindu",
    "sportstar.thehindu.com": "the_hindu",
    "thehindubusinessline.com": "the_hindu",
    "frontline.thehindu.com": "frontline",
    "frontline.in": "frontline",
    "thequint.com": "the_quint",
    "hindustantimes.com": "hindustan_times",
    "epaper.livemint.com": "livemint",
    "livemint.com": "livemint",
    "thewire.in": "the_wire",
    "m.thewire.in": "the_wire",
    "science.thewire.in": "wire_science",
    "outlookindia.com": "outlook",
    "outlookbusiness.com": "outlook",
    "outlookmoney.com": "outlook",
    "outlooktraveller.com": "outlook",
    "outlookhindi.com": "outlook",
    "telegraphindia.com": "the_telegraph",
    "dnaindia.com": "dna_india",
    "asianage.com": "asian_age",
    "dailypioneer.com": "the_pioneer",
    "caravanmagazine.in": "caravan",
    "thenewsminute.com": "thenewsminute-com",
    "prajavani.net": "prajavani",
    "aajtak.in": "aaj_tak",
    "indiatoday.in": "india_today",
    "indiatoday.intoday.in": "india_today",
    "indiatodaygroup.com": "india_today",
    "ndtv.com": "ndtv",
    "sports.ndtv.com": "ndtv",
    "ndtvprofit.com": "ndtv",
    "ndtv.in": "ndtv_hindi",
    "rajasthan.ndtv.in": "ndtv_hindi",
    "mpcg.ndtv.in": "ndtv_hindi",
    "economictimes.indiatimes.com": "economic_times",
    "m.economictimes.com": "economic_times",
    "economictimes.com": "economic_times",
    "auto.economictimes.indiatimes.com": "economic_times",
    "telecom.economictimes.indiatimes.com": "economic_times",
    "health.economictimes.indiatimes.com": "economic_times",
    "moneycontrol.com": "moneycontrol",
    "mmb.moneycontrol.com": "moneycontrol",
    "rediff.com": "rediff",
    "news.rediff.com": "rediff",
    "rediff.co.in": "rediff",
    "deccanherald.com": "deccan_herald",
    "thestatesman.net": "the_statesman",
    "the-statesman.net": "the_statesman",
    "news18.com": "news18",          # /livewire/ paths are re-routed below
    "hindi.theprint.in": "the_print",
    "theprint.in": "the_print",
    "livelaw.in": None,               # not an outlet in this corpus; leave alone
}

# Mergers where the surviving row should not keep the losing row's cosmetic name.
NAME_FIX = {
    "the_tribune": ("The Tribune", "https://www.tribuneindia.com"),
    "the_hindu": ("The Hindu", "https://www.thehindu.com"),
    "hindustan_times": ("Hindustan Times", "https://www.hindustantimes.com"),
    "outlook": ("Outlook", "https://www.outlookindia.com"),
    "the_telegraph": ("The Telegraph (India)", "https://www.telegraphindia.com"),
    "dna_india": ("DNA India", "https://www.dnaindia.com"),
    "asian_age": ("The Asian Age", "https://www.asianage.com"),
    "the_pioneer": ("The Pioneer", "https://www.dailypioneer.com"),
    "caravan": ("The Caravan", "https://caravanmagazine.in"),
    "thenewsminute-com": ("The News Minute", "https://www.thenewsminute.com"),
    "the_statesman": ("The Statesman", "https://www.thestatesman.com"),
    "news18": ("News18", "https://www.news18.com"),
    "new_indian_express": ("The New Indian Express", "https://www.newindianexpress.com"),
    "indian_express": ("The Indian Express", "https://indianexpress.com"),
    "toi": ("The Times of India", "https://timesofindia.indiatimes.com"),
    "frontline": ("Frontline", "https://frontline.thehindu.com"),
}


def host_of(url):
    m = re.match(r"https?://([^/?#]+)", url or "")
    if not m:
        return ""
    h = m.group(1).lower()
    h = re.sub(r"^www\d*\.", "", h)
    return re.sub(r":\d+$", "", h)


def path_of(url):
    m = re.match(r"https?://[^/?#]+([^?#]*)", url or "")
    return m.group(1) if m else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB_PATH)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(args.db, timeout=600)
    conn.execute("PRAGMA foreign_keys=OFF")

    slug_id = {s: i for i, s in conn.execute("SELECT outlet_id, slug FROM outlets")}
    slug_id = {s: i for i, s in conn.execute("SELECT outlet_id, slug FROM outlets")}
    id_slug = {i: s for s, i in slug_id.items()}

    missing = {s for s in HOST_OUTLET.values() if s and s not in slug_id}
    if missing:
        logger.warning("slugs in HOST_OUTLET with no outlet row: %s", sorted(missing))

    moves = []            # (article_id, old_outlet, new_outlet)
    move_counts = collections.Counter()
    for aid, oid, url in conn.execute("SELECT article_id, outlet_id, canonical_url FROM articles"):
        h = host_of(url)
        target = HOST_OUTLET.get(h)
        if target == "news18" and path_of(url).startswith("/livewire/"):
            target = "livewire"
        if not target:
            continue
        tid = slug_id.get(target)
        if tid is None or tid == oid:
            continue
        moves.append((tid, aid))
        move_counts[(id_slug.get(oid, oid), target)] += 1

    logger.info("articles to re-file: %d", len(moves))
    for (old, new), c in move_counts.most_common(30):
        logger.info("  %-22s -> %-22s %6d", old, new, c)

    # Outlet rows left with nothing after the moves, whose host belongs elsewhere.
    after = collections.Counter()
    moved_ids = {a for _, a in moves}
    target_of = {a: t for t, a in moves}
    for aid, oid in conn.execute("SELECT article_id, outlet_id FROM articles"):
        after[target_of.get(aid, oid)] += 1
    emptied = [id_slug[i] for i in id_slug
               if after.get(i, 0) == 0
               and conn.execute("SELECT COUNT(*) FROM articles WHERE outlet_id=?", (i,)).fetchone()[0] > 0]
    logger.info("outlet rows emptied by the re-filing: %s", sorted(emptied))

    if args.dry_run:
        logger.info("dry run: nothing written")
        return

    with conn:
        conn.executemany("UPDATE articles SET outlet_id = ? WHERE article_id = ?", moves)
        for slug, (name, base) in NAME_FIX.items():
            if slug in slug_id:
                conn.execute(
                    "UPDATE outlets SET name = ?, base_url = COALESCE(NULLIF(base_url,''), ?) "
                    "WHERE outlet_id = ?", (name, base, slug_id[slug]))
        # Drop the now-empty duplicate rows so outlet counts mean something.
        for slug in emptied:
            conn.execute("DELETE FROM outlets WHERE outlet_id = ?", (slug_id[slug],))

    n_out, n_with = conn.execute(
        "SELECT (SELECT COUNT(*) FROM outlets), "
        "       (SELECT COUNT(*) FROM (SELECT 1 FROM articles WHERE is_complete=1 GROUP BY outlet_id))"
    ).fetchone()
    logger.info("outlets now: %d rows, %d with at least one usable article", n_out, n_with)
    conn.close()


if __name__ == "__main__":
    main()
