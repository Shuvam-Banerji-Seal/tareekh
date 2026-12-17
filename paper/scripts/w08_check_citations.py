"""Check every entry of latex/www/WWW-27-resource/www_sbs.bib against its authoritative record.

  DOI      Crossref's record (api.crossref.org): title, every author's family name,
           year, venue, pages
  arXiv    the arXiv API: title, authors, year
  URL      the page answers and its text carries the title's words

Prints one line per entry and a list of every field that disagrees, and writes
paper/data/www_citations.json. A disagreement is reported, not fixed: each one is
read by hand (records differ in capitalisation, abbreviations and page styles).
"""

import difflib
import json
import os
import re
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
BIB = os.path.join(HERE, "..", "latex", "www", "WWW-27-resource", "www_sbs.bib")
OUT = os.path.join(HERE, "..", "data", "www_citations.json")
UA = {"User-Agent": "citation-check/1.0 (research paper build)"}


def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


FULL = os.path.join(HERE, "..", "latex", "ecir", "references.bib")   # the full entries, as first verified
OWN = ("https://huggingface.co/datasets/ShuvBan/tareekh", "https://github.com/Shuvam-Banerji-Seal/tareekh")


def entries(path=BIB):
    text = open(path, encoding="utf-8").read()
    out = []
    for m in re.finditer(r"@(\w+)\{([^,]+),(.*?)\n\}", text, re.S):
        fields = {}
        for f in re.finditer(r"(\w+)\s*=\s*\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}", m.group(3), re.S):
            fields[f.group(1).lower()] = re.sub(r"\s+", " ", f.group(2)).strip()
        out.append((m.group(1).lower(), m.group(2).strip(), fields))
    return out


def norm(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = re.sub(r"\\[a-zA-Z]+\s*", "", s)              # LaTeX commands
    s = s.replace("{", "").replace("}", "").replace("\\", "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def sim(a, b):
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def bib_families(author):
    fams = []
    for a in re.split(r"\s+and\s+", author or ""):
        a = a.strip()
        fams.append(norm(a.split(",")[0] if "," in a else a.split()[-1]) if a else "")
    return fams


def check_doi(f):
    d = json.loads(get("https://api.crossref.org/works/" + urllib.parse.quote(f["doi"])))["message"]
    issues = []
    title = " ".join(d.get("title") or [""])
    if d.get("subtitle"):
        title += ": " + " ".join(d["subtitle"])
    if max(sim(f.get("title"), title), sim(f.get("title"), (d.get("title") or [""])[0])) < 0.9:
        issues.append(f"title: bib '{f.get('title')}' / record '{title}'")
    rec = [norm(a.get("family", a.get("name", ""))) for a in d.get("author", [])]
    bib = bib_families(f.get("author"))
    if rec and bib != rec:
        issues.append(f"authors: bib {bib} / record {rec}")
    y = (d.get("issued", {}).get("date-parts") or [[None]])[0][0]
    if y and str(y) != f.get("year"):
        issues.append(f"year: bib {f.get('year')} / record {y}")
    pages = d.get("page")
    if pages and f.get("pages") and norm(pages) != norm(f["pages"].replace("--", "-")):
        issues.append(f"pages: bib {f['pages']} / record {pages}")
    venue = " ".join(d.get("container-title") or [])
    return issues, {"record_title": title, "venue": venue, "year": y, "pages": pages}


def check_arxiv_datacite(f, aid):
    """The same record through arXiv's DataCite DOI, when the arXiv API is slow."""
    a = json.loads(get("https://api.datacite.org/dois/10.48550/arXiv." + aid))["data"]["attributes"]
    title = a["titles"][0]["title"]
    rec = [norm(c.get("familyName") or c.get("name", "").split()[-1]) for c in a["creators"]]
    issues = []
    if sim(f.get("title"), title) < 0.9:
        issues.append(f"title: bib '{f.get('title')}' / DataCite '{title}'")
    bib = bib_families(f.get("author"))
    if bib != rec and not (len(bib) == 1 and "team" in bib[0]):
        issues.append(f"authors: bib {bib} / DataCite {rec}")
    if str(a.get("publicationYear")) != f.get("year"):
        issues.append(f"year: bib {f.get('year')} / DataCite {a.get('publicationYear')}")
    return issues, {"record_title": title, "year": a.get("publicationYear")}


def check_arxiv(f, aid):
    try:
        xml = get("http://export.arxiv.org/api/query?id_list=" + aid, timeout=20)
    except Exception:
        return check_arxiv_datacite(f, aid)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    e = ET.fromstring(xml).find("a:entry", ns)
    title = re.sub(r"\s+", " ", e.find("a:title", ns).text)
    names = [n.find("a:name", ns).text for n in e.findall("a:author", ns)]
    issues = []
    if sim(f.get("title"), title) < 0.9:
        issues.append(f"title: bib '{f.get('title')}' / arXiv '{title}'")
    rec = [norm(n.split()[-1]) for n in names]
    if bib_families(f.get("author")) != rec:
        issues.append(f"authors: bib {bib_families(f.get('author'))} / arXiv {rec}")
    y = e.find("a:published", ns).text[:4]
    if y != f.get("year"):
        issues.append(f"year: bib {f.get('year')} / arXiv {y}")
    return issues, {"record_title": title, "year": y}


def check_url(f):
    page = get(f["url"])
    words = [w for w in norm(f.get("title")).split() if len(w) > 3]
    text = norm(page)
    hit = sum(w in text for w in words) / max(len(words), 1)
    return ([] if hit >= 0.6 else [f"url: only {hit:.0%} of the title's words on {f['url']}"]), {"title_words_found": round(hit, 2)}


# flags read by hand on 17 December 2026, with the source that settles each
RESOLVED = {
    "campos2014survey": "ACM article-number pages (15:1-15:41) for Crossref's 1-41: same paper",
    "majumder2010fire": "ACM article-number pages (10:1-10:24) for Crossref's 1-24: same paper",
    "kanhabua2010determining": "Norvag with diacritics (N\u00f8rv\u00e5g): same author",
    "warner2025smarter": "Clavie, Hallstrom with diacritics: same authors",
    "qwen2024qwen25": "credited to the Qwen Team, as the report asks; arXiv lists the members",
    "reimers2019sentencebert": "ACL Anthology D19-1410 gives pages 3982-3992 (Crossref's 3980-3990 is offset)",
    "robertson2009probabilistic": "publisher (now publishers INR-019): Vol 3, No 4, pp 333-389; Crossref/OpenAlex carry vol 4, 1-174 in error",
    "sandhaus2008nyt": "DOI 10.35111/77ba-9x74 resolves (doi.org handle) to LDC2008T19",
    "parker2011gigaword": "DataCite 10.35111/wk4f-qt80: title, five authors, 2011, LDC agree",
    "gruppi2022nelagt": "DataCite/arXiv 2203.05659: title and authors agree; v2 dated 17 Mar 2023, as cited",
    "soboroff2018trec": "NIST PDF trec27 Overview-News: title, three authors, 9 pages agree",
    "abduljaleel2004umass": "NIST PDF trec13 umass.novelty.hard (13 pages, eight authors; cited as Abdul-Jaleel et al., the co-authors' shortening)",
    "leetaru2013gdelt": "the cited PDF: title and both authors agree; version 1.0 of 29 March 2013",
    "joho2014temporalia": "NTCIR-11 proceedings via the task homepage: title, five authors, pp. 429-437, 2014",
}


def same_work(short, full):
    """Issues that keep a shortened entry (the co-authors cut author lists to 'and
    others' and dropped DOIs on Overleaf) from being the full entry's work: the
    title, year, leading authors and any pages or volume it keeps must agree."""
    issues = []
    if sim(short.get("title"), full.get("title")) < 0.95:
        issues.append("title differs from the full entry")
    if short.get("year") != full.get("year"):
        issues.append("year differs from the full entry")
    sa, fa = bib_families(short.get("author")), bib_families(full.get("author"))
    if sa and sa[-1] == "others":
        sa = sa[:-1]
    if sa != fa[:len(sa)]:
        issues.append(f"authors {sa} are not the full entry's leading authors {fa[:len(sa)]}")
    for k in ("pages", "volume", "number"):
        if short.get(k) and full.get(k) and norm(short[k]) != norm(full[k]):
            issues.append(f"{k} {short[k]} differs from the full entry's {full[k]}")
    return issues


def main():
    report, bad = [], 0
    full = {k: f for _, k, f in entries(FULL)}
    for kind, key, f in entries():
        src, issues, info = "none", [], {}
        url = re.search(r"\\url\{([^}]+)\}", f.get("howpublished", ""))
        if key in full and f != full[key]:
            # a shortened entry: the same work as the full one, which is checked instead
            issues = same_work(f, full[key])
            if not issues:
                f = full[key]
                info["checked_as"] = "the full entry in latex/ecir/references.bib (same title, year, authors)"
        elif url and url.group(1).rstrip("/") in OWN:
            try:
                code = urllib.request.urlopen(urllib.request.Request(url.group(1), headers=UA), timeout=30).status
                issues = [] if code == 200 else [f"HTTP {code}"]
            except Exception as e:
                issues = [f"lookup failed: {type(e).__name__}: {e}"]
            src, info = "url", {"url": url.group(1), "note": "the release's own page"}
            bad += bool(issues)
            report.append({"key": key, "type": kind, "source": src, "issues": issues, "resolved_by_hand": None, **info})
            print(f"{'OK ' if not issues else 'CHK'} {key:28s} {src:8s} " + " | ".join(issues))
            continue
        try:
            if issues:
                raise ValueError("; ".join(issues))
            arx = re.search(r"arXiv[: ]*(\d{4}\.\d{4,5})", " ".join(f.values()))
            if f.get("doi"):
                src = "crossref"
                issues, info = check_doi(f)
            elif arx:
                src = "arxiv"
                issues, info = check_arxiv(f, arx.group(1))
            elif f.get("url"):
                src = "url"
                issues, info = check_url(f)
            else:
                issues = ["no DOI, arXiv id or URL: check by hand"]
        except Exception as e:
            issues = [f"lookup failed: {type(e).__name__}: {e}"]
        bad += bool(issues) and key not in RESOLVED
        resolved = RESOLVED.get(key) if issues else None
        report.append({"key": key, "type": kind, "source": src, "issues": issues, "resolved_by_hand": resolved, **info})
        print(f"{'OK ' if not issues else 'HAND' if resolved else 'CHK'} {key:28s} {src:8s} "
              + ("" if not issues else (resolved if resolved else " | ".join(issues))))
        time.sleep(1)
    json.dump(report, open(OUT, "w"), indent=1, ensure_ascii=False)
    print(f"\n{len(report) - bad} verified ({sum(1 for r in report if r['resolved_by_hand'])} by hand), "
          f"{bad} unresolved -> {OUT}")


if __name__ == "__main__":
    main()
