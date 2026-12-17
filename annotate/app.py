"""INDB annotation site: the authors' hand audit and relevance grading.

The paper's two red pending lines wait for two sheets that people must fill:

  audit    data/ecir/audit/audit_sample.csv (396 stories, paper/scripts/
           e14_audit_sample.py): is the row one news story, and are its stored
           title, body and date right, checked against the source page
  grading  data/ecir/tasks/retrieval/author_sample.csv (336 pairs, e12_author_
           sample.py): grade each story 0/1/2 against the topic's narrative,
           blind to the model's grades (docs/ecir/judging_guidelines.md, s. 1)

Every item is assigned to one account, round-robin, so the work divides;
anyone may also annotate any item, and a second annotation is kept for
agreement. The grading page never shows a model grade, run, rank or sampling
stratum. Annotations live in data/ecir/annotate/annotations.sqlite (git
ignores data/ecir/). "Write sheets" fills the two CSVs that the paper's
scripts read, taking the assigned annotator's answer, else another's; it keeps
a one-time copy of each blank sheet (*.blank.csv) and writes one CSV per
annotator under data/ecir/annotate/exports/.

The audit page shows each story's full stored record, read from data/news.db
opened read-only, with links to the live page and its archive capture.

Usage (from the repository root):
  .venv/bin/python annotate/app.py init [--users test1,test2,test3]
        create the accounts; their passwords are printed once and saved,
        readable only by you, in data/ecir/annotate/credentials.txt
  .venv/bin/python annotate/app.py serve [--host 127.0.0.1] [--port 8765]
  .venv/bin/python annotate/app.py export
  .venv/bin/python annotate/app.py passwd NAME
  .venv/bin/python annotate/app.py status
  .venv/bin/python annotate/app.py sheets
        write one CSV per annotator to data/ecir/annotate/sheets/ (their own
        items and blind second opinions), INSTRUCTIONS.txt and a manifest
  .venv/bin/python annotate/app.py import-sheet FILE [--user NAME] [--dry-run]
        check a returned sheet and store its answers as that annotator's

The server listens on 127.0.0.1 by default. From another machine, tunnel to
it (ssh -L 8765:127.0.0.1:8765 <server>) rather than exposing it: the sheets
carry story text from a collection that is not public yet.
"""

import argparse
import csv
import datetime
import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import time

from jinja2 import DictLoader, Environment, select_autoescape

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
DATA = os.environ.get("ANNOTATE_DIR", os.path.join(ROOT, "data", "ecir", "annotate"))
AUDIT_CSV = os.environ.get("ANNOTATE_AUDIT_CSV", os.path.join(ROOT, "data", "ecir", "audit", "audit_sample.csv"))
AUDIT_KEY = os.path.join(os.path.dirname(AUDIT_CSV), "audit_sample_key.json")
GRADING_CSV = os.environ.get("ANNOTATE_GRADING_CSV",
                             os.path.join(ROOT, "data", "ecir", "tasks", "retrieval", "author_sample.csv"))
BYLINE_CSV = os.environ.get("ANNOTATE_BYLINE_CSV", os.path.join(ROOT, "data", "ecir", "tasks", "wire", "byline_audit.csv"))
NEWS_DB = os.environ.get("NEWS_DB", os.path.join(ROOT, "data", "news.db"))
GUIDELINES = os.path.join(ROOT, "docs", "ecir", "judging_guidelines.md")
DB_PATH = os.path.join(DATA, "annotations.sqlite")
SECRET_PATH = os.path.join(DATA, "secret.key")
CRED_PATH = os.path.join(DATA, "credentials.txt")
SESSION_DAYS = 14

# ---------------------------------------------------------------------------
# the two tasks: their questions, answers and the sheet columns they fill

TASKS = {
    "audit": {
        "name": "Hand audit",
        "blurb": "Check each stored story against its source page.",
        "csv": AUDIT_CSV,
        "fields": [
            {"key": "is_story", "col": "is_story_y_n", "q": "Is it a single news story?",
             "help": "A news story, column or editorial; not a listing, gallery, navigation page or several stories run together.",
             "opts": [("y", "Yes"), ("n", "No")]},
            {"key": "title_ok", "col": "title_ok_y_n_missing", "q": "Is the stored title the story's headline?",
             "help": "Compare with the headline on the page.",
             "opts": [("y", "Yes"), ("n", "No"), ("missing", "Missing")]},
            {"key": "body_ok", "col": "body_ok_y_partial_n", "q": "Is the stored body the story's text, complete?",
             "help": "Partial: some of the story is missing or other text is mixed in.",
             "opts": [("y", "Yes"), ("partial", "Partial"), ("n", "No")]},
            {"key": "date_ok", "col": "date_ok_y_n_unknown", "q": "Is the stored date the publication date?",
             "help": "Use the dateline or date printed on the page; 'Can't tell' if the page gives none.",
             "opts": [("y", "Yes"), ("n", "No"), ("unknown", "Can't tell")]},
        ],
        "flags": [],
    },
    "grading": {
        "name": "Relevance grading",
        "blurb": "Grade each story against the topic's narrative, blind to the model.",
        "csv": GRADING_CSV,
        "fields": [
            {"key": "grade", "col": "grade_0_1_2", "q": "Grade against the narrative",
             "help": "2 relevant · 1 partly relevant · 0 not relevant (guidelines, section 1).",
             "opts": [("2", "2 · Relevant"), ("1", "1 · Partly"), ("0", "0 · Not relevant")]},
        ],
        "flags": [{"key": "unsure", "col": "unsure", "label": "Unsure: the shown text cannot decide between two grades"}],
    },
    "byline": {
        "name": "Byline check",
        "blurb": "Check each wire-task story's source label: the outlet's staff, or which agency.",
        "csv": BYLINE_CSV,
        "fields": [
            {"key": "byline_correct", "col": "byline_correct_y_n", "q": "Is the source label right?",
             "help": "Staff: written by the outlet's own journalist. An agency: the story is that agency's copy. Check the byline and any credit line on the page.",
             "opts": [("y", "Yes"), ("n", "No")]},
            {"key": "true_source", "col": "true_source_if_wrong", "q": "Who wrote it, then?",
             "help": "Only when the label is wrong.", "only_if": ("byline_correct", "n"),
             "opts": [("staff", "Staff"), ("PTI", "PTI"), ("ANI", "ANI"), ("IANS", "IANS"), ("Reuters", "Reuters"),
                      ("AP", "AP"), ("AFP", "AFP"), ("other", "Other / can't tell")]},
        ],
        "flags": [],
    },
}


def required(task, data):
    """The fields this answer must fill: a conditional field only when its condition holds."""
    d = data or {}
    return [f for f in TASKS[task]["fields"] if not f.get("only_if") or d.get(f["only_if"][0]) == f["only_if"][1]]


def complete(task, data):
    return all((data or {}).get(f["key"]) for f in required(task, data))


def record_sha1(title, date, body):
    """Fingerprint of the record a checker was shown (as e22_audit_score.py computes it)."""
    return hashlib.sha1("\x1f".join((title or "", date or "", body or "")).encode("utf-8")).hexdigest()


def fresh_record(aid):
    """A story's stored title, date, body and capture time as the database holds them now."""
    try:
        conn = sqlite3.connect(f"file:{NEWS_DB}?mode=ro", uri=True, timeout=30)
        got = conn.execute("""SELECT title, published_date, body_text, wayback_timestamp FROM articles
                              WHERE article_id = ?""", (int(aid),)).fetchone()
        conn.close()
    except (sqlite3.Error, ValueError):
        return None
    return dict(zip(("title", "date", "body", "ts"), got)) if got else None


# ---------------------------------------------------------------------------
# storage

def db():
    os.makedirs(DATA, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS users (name TEXT PRIMARY KEY, salt TEXT NOT NULL,
                    hash TEXT NOT NULL, ord INTEGER NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS ann (task TEXT NOT NULL, item INTEGER NOT NULL,
                    user TEXT NOT NULL, data TEXT NOT NULL, updated TEXT NOT NULL,
                    PRIMARY KEY (task, item, user))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS views (task TEXT NOT NULL, item INTEGER NOT NULL,
                    user TEXT NOT NULL, at REAL NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS log (at TEXT NOT NULL, user TEXT, task TEXT,
                    item INTEGER, data TEXT)""")
    return conn


def hash_pw(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()


def users(conn):
    return [r[0] for r in conn.execute("SELECT name FROM users ORDER BY ord")]


def check_login(conn, name, pw):
    row = conn.execute("SELECT salt, hash FROM users WHERE name = ?", (name,)).fetchone()
    return bool(row) and hmac.compare_digest(hash_pw(pw, row[0]), row[1])


def secret():
    os.makedirs(DATA, exist_ok=True)
    if not os.path.exists(SECRET_PATH):
        with open(SECRET_PATH, "w") as f:
            f.write(secrets.token_hex(32))
        os.chmod(SECRET_PATH, 0o600)
    return open(SECRET_PATH).read().strip().encode()


def sign(msg):
    return hmac.new(secret(), msg.encode(), hashlib.sha256).hexdigest()


def make_session(name):
    exp = int(time.time()) + SESSION_DAYS * 86400
    return f"{name}|{exp}|{sign(f'{name}|{exp}')}"


def read_session(value):
    try:
        name, exp, sig = (value or "").split("|")
        if int(exp) > time.time() and hmac.compare_digest(sig, sign(f"{name}|{exp}")):
            return name
    except ValueError:
        pass
    return None


def csrf(name):
    return sign(f"csrf|{name}")[:32]


# ---------------------------------------------------------------------------
# the items

def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        return rows, (list(rows[0].keys()) if rows else [])


def wayback(url, date=None, ts=None):
    if ts:
        return f"https://web.archive.org/web/{ts}/{url}"
    if date:
        return f"https://web.archive.org/web/{date.replace('-', '')[:8]}/{url}"
    return f"https://web.archive.org/web/*/{url}"


def load_items():
    items = {}
    rows, _ = read_csv(AUDIT_CSV)
    key = json.load(open(AUDIT_KEY))["items"] if os.path.exists(AUDIT_KEY) else {}
    stored = {}
    ids = [v["article_id"] for v in key.values()]
    if ids and os.path.exists(NEWS_DB):
        conn = sqlite3.connect(f"file:{NEWS_DB}?mode=ro", uri=True, timeout=30)
        q = ",".join("?" * len(ids))
        for aid, title, body, date, ts in conn.execute(
                f"""SELECT article_id, title, body_text, published_date, wayback_timestamp
                    FROM articles WHERE article_id IN ({q})""", ids):
            stored[aid] = {"title": title, "body": body, "date": date, "ts": ts}
        conn.close()
    audit = {}
    for r in rows:
        n = int(r["item"])
        k = key.get(str(n)) or {}
        s = stored.get(k.get("article_id"), {})
        capture = r.get("capture") or (wayback(r["url"], ts=s["ts"]) if s.get("ts") else "")
        # the record as the database holds it now (the sheet's copy may predate
        # later repairs); the sheet's values only where the row cannot be read
        date = s["date"] if s else r["stored_date"]
        audit[n] = {
            "item": n, "aid": str(k.get("article_id")), "outlet": r["outlet"], "url": r["url"],
            "capture": capture, "wayback": capture or wayback(r["url"], date=date),
            "date": date or "(undated)", "title": s["title"] if s else r["stored_title"],
            "body": s.get("body") or r["opening"], "full_body": bool(s.get("body")),
        }
    items["audit"] = audit
    rows, _ = read_csv(GRADING_CSV)
    gkey_path = os.path.join(os.path.dirname(GRADING_CSV), "author_sample_key.json")
    gkey = json.load(open(gkey_path)) if os.path.exists(gkey_path) else {}
    items["grading"] = {int(r["item"]): {
        "item": int(r["item"]), "aid": ":".join(str(x) for x in (gkey.get(str(r["item"])) or [])[:2]),
        "topic": r["topic_title"], "description": r["description"],
        "narrative": r["narrative"], "event_dates": r["event_dates"], "outlet": r["story_outlet"],
        "date": r["story_date"], "title": r["story_title"], "body": r["story_text"]} for r in rows}
    items["byline"] = {}
    if os.path.exists(BYLINE_CSV):
        rows, _ = read_csv(BYLINE_CSV)
        items["byline"] = {int(r["item"]): {
            "item": int(r["item"]), "aid": str(r["article_id"]), "outlet": r["outlet"], "year": r["year"],
            "url": r["url"], "wayback": wayback(r["url"], date=r["year"]), "capture": "",
            "byline": r["stored_byline"], "label": r["label"], "title": r["title"], "body": r["opening"],
            "full_body": False} for r in rows}
    return items


def paragraphs(text):
    parts = [p.strip() for p in re.split(r"\n\s*\n|\n", text or "") if p.strip()]
    return parts or [""]


def guidelines_html():
    """Section 1 of the judging guidelines, rendered from its Markdown."""
    try:
        text = open(GUIDELINES, encoding="utf-8").read()
    except OSError:
        return "<p>docs/ecir/judging_guidelines.md not found.</p>"
    m = re.search(r"^## 1\..*?(?=^## 2\.)", text, re.S | re.M)
    sec = m.group(0) if m else text

    def inline(s):
        s = html.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        return re.sub(r"`(.+?)`", r"<code>\1</code>", s)

    out, para, rows, bullets = [], [], [], []

    def flush():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()
        if bullets:
            out.append("<ul>" + "".join(f"<li>{inline(b)}</li>" for b in bullets) + "</ul>")
            bullets.clear()
        if rows:
            body = [r for r in rows if not re.match(r"^\|[-\s|]+\|$", r)]
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in body]
            head, rest = cells[0], cells[1:]
            out.append("<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in rest)
                       + "</tbody></table>")
            rows.clear()

    for line in sec.splitlines():
        if line.startswith("## "):
            flush()
            out.append(f"<h3>{inline(line[3:])}</h3>")
        elif line.startswith("|"):
            if para or bullets:
                flush()
            rows.append(line)
        elif line.startswith("- "):
            if para or rows:
                flush()
            bullets.append(line[2:])
        elif line.startswith("  ") and bullets:
            bullets[-1] += " " + line.strip()
        elif not line.strip():
            flush()
        else:
            if rows or bullets:
                flush()
            para.append(line.strip())
    flush()
    return "\n".join(out)


# ---------------------------------------------------------------------------
# progress and export

def assignee(names, item):
    return names[(item - 1) % len(names)] if names else None


def second(names, item):
    """The account that gives every third item a second, blind opinion (the next
    account after the item's own), so that people's agreement can be measured."""
    return names[item % len(names)] if names and len(names) > 1 and item % 3 == 0 else None


def annotations(conn, task, items):
    """task's annotations by item and user, leaving out any made on a story
    that the item no longer holds (if a sheet was redrawn after answers)."""
    out = {}
    for item, user, data, updated in conn.execute("SELECT item, user, data, updated FROM ann WHERE task = ?", (task,)):
        d = json.loads(data)
        it = items[task].get(item)
        if it is None or d.get("_aid") != it["aid"]:
            continue
        out.setdefault(item, {})[user] = (d, updated)
    return out


def chosen(task, item, anns, names):
    """The annotation that goes into the sheet: the assigned annotator's if
    complete, else the most recent complete one by anyone."""
    got = anns.get(item, {})
    a = assignee(names, item)
    if a in got and complete(task, got[a][0]):
        return a, got[a][0]
    done = sorted(((u, d, t) for u, (d, t) in got.items() if complete(task, d)), key=lambda x: x[2], reverse=True)
    return (done[0][0], done[0][1]) if done else (None, None)


def progress(conn, task, items, me):
    names = users(conn)
    anns = annotations(conn, task, items)
    total = len(items[task])
    mine = [n for n in items[task] if assignee(names, n) == me]
    mine_done = sum(1 for n in mine if me in anns.get(n, {}) and complete(task, anns[n][me][0]))
    done = sum(1 for n in items[task] if chosen(task, n, anns, names)[0])
    by_user = {u: sum(1 for n in items[task] if u in anns.get(n, {}) and complete(task, anns[n][u][0])) for u in names}
    # agreement where two or more people annotated the same item
    multi, agree = 0, {f["key"]: 0 for f in TASKS[task]["fields"]}
    for n, got in anns.items():
        ds = [d for d, _ in got.values() if complete(task, d)]
        if len(ds) >= 2:
            multi += 1
            for f in TASKS[task]["fields"]:
                agree[f["key"]] += len({d.get(f["key"]) for d in ds}) == 1
    # one account's second opinions, or (me None, the command line) all of them
    sec = [n for n in items[task] if second(names, n) is not None and (me is None or second(names, n) == me)]
    sec_done = sum(1 for n in sec if (s := second(names, n)) in anns.get(n, {}) and complete(task, anns[n][s][0]))
    # seconds from opening an item to saving its answer, per account
    secs = {u: sorted(d["_secs"] for n, got in anns.items() for uu, (d, _) in got.items()
                      if uu == u and d.get("_secs") is not None) for u in names}
    med = {u: (round(v[len(v) // 2]) if v else None) for u, v in secs.items()}
    return {"total": total, "done": done, "mine": len(mine), "mine_done": mine_done, "by_user": by_user,
            "second": len(sec), "second_done": sec_done, "median_secs": med,
            "multi": multi, "agree": {k: (round(100 * v / multi) if multi else None) for k, v in agree.items()}}


def export(conn, items):
    names = users(conn)
    os.makedirs(os.path.join(DATA, "exports"), exist_ok=True)
    summary = {}
    for task, spec in TASKS.items():
        path = spec["csv"]
        if not os.path.exists(path):
            continue
        blank = path[:-4] + ".blank.csv"
        if not os.path.exists(blank):
            shutil.copy2(path, blank)       # a one-time copy of the sheet as first written
        rows, cols = read_csv(path)         # answers are rewritten in the current sheet
        if task == "audit" and "judged_record_sha1" not in cols:
            cols = cols + ["judged_record_sha1"]
        anns = annotations(conn, task, items)
        filled = 0
        for r in rows:
            who, data = chosen(task, int(r["item"]), anns, names)
            for f in spec["fields"]:
                r[f["col"]] = (data or {}).get(f["key"], "")
            for fl in spec["flags"]:
                r[fl["col"]] = "y" if (data or {}).get(fl["key"]) else ""
            r["notes"] = (data or {}).get("notes", "")
            if task == "audit":
                r["judged_record_sha1"] = (data or {}).get("_rec", "")
            filled += who is not None
        tmp = path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, path)
        for u in names:
            urows = []
            for r in rows:
                d = anns.get(int(r["item"]), {}).get(u, ({}, None))[0]
                ur = dict(r)
                for f in spec["fields"]:
                    ur[f["col"]] = d.get(f["key"], "")
                for fl in spec["flags"]:
                    ur[fl["col"]] = "y" if d.get(fl["key"]) else ""
                ur["notes"] = d.get("notes", "")
                urows.append(ur)
            with open(os.path.join(DATA, "exports", f"{task}.{u}.csv"), "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                w.writerows(urows)
        summary[task] = {"rows": len(rows), "filled": filled, "sheet": os.path.relpath(path, ROOT)}
    at = datetime.datetime.now().isoformat(timespec="seconds")
    json.dump({"at": at, **summary}, open(os.path.join(DATA, "last_export.json"), "w"), indent=1)
    return {"at": at, **summary}


# ---------------------------------------------------------------------------
# offline sheets: one CSV per annotator, filled in a spreadsheet and imported

SHEETS = os.path.join(DATA, "sheets")
SHEET_MANIFEST = os.path.join(SHEETS, "manifest.json")
SHEET_CONTENT = ["what_to_check", "outlet", "stored_date", "page_url", "archive_url", "stored_title", "stored_text",
                 "topic_title", "topic_description", "topic_narrative", "event_dates", "stored_byline", "source_label"]
N_QUESTIONS = max(len(s["fields"]) + len(s["flags"]) for s in TASKS.values())
SHEET_COLS = (["key", "annotator", "task"]
              + [c for i in range(1, N_QUESTIONS + 1) for c in (f"question_{i}", f"answer_{i}")]
              + ["notes"] + SHEET_CONTENT)
YES = {"y", "yes", "true", "1", "x"}
SHEET_BLURB = {"grading": "Grade the story against the topic's narrative (the grading guidelines are in the instructions)."}


def questions(task):
    """The sheet's questions for a task, in column order: its fields, then its flags."""
    out, at = [], {f["key"]: i for i, f in enumerate(TASKS[task]["fields"], 1)}
    for f in TASKS[task]["fields"]:
        cond = f.get("only_if")
        when = f"Only if answer_{at[cond[0]]} is {cond[1]}: " if cond else ""
        out.append(("field", f, f"{when}{f['q']} (" + " / ".join(o for o, _ in f["opts"]) + ")"))
    for fl in TASKS[task]["flags"]:
        out.append(("flag", fl, fl["label"] + " (y, or leave empty)"))
    return out


def cell(v):
    """Text a spreadsheet will show as text: one starting = + - @ would be read as a formula."""
    v = "" if v is None else str(v)
    return " " + v if v[:1] in ("=", "+", "-", "@") else v


def sheet_rows(items, names, user):
    """The rows of user's sheet: the items assigned to them and the items they
    give a blind second opinion, by task and item, and the manifest entry for
    each (the story it is about and, for the audit, the record it shows)."""
    rows, manifest = [], {}
    for task in TASKS:
        qs = questions(task)
        for n in sorted(items[task]):
            if user not in (assignee(names, n), second(names, n)):
                continue
            it = items[task][n]
            key = f"{task}-{n:03d}"
            r = {"key": key, "annotator": user, "task": TASKS[task]["name"],
                 "what_to_check": SHEET_BLURB.get(task, TASKS[task]["blurb"])}
            for i, (_, _, q) in enumerate(qs, 1):
                r[f"question_{i}"] = q
            rec = fresh_record(it["aid"]) if task in ("audit", "byline") else None
            if task == "audit":
                date = (rec and rec["date"]) or it["date"]
                capture = it["capture"] or (wayback(it["url"], ts=rec["ts"]) if rec and rec["ts"] else "")
                r.update(outlet=it["outlet"], stored_date=date, page_url=it["url"],
                         archive_url=capture or it["wayback"], stored_title=(rec["title"] if rec else it["title"]) or "",
                         stored_text=(rec and rec["body"]) or it["body"])
            elif task == "grading":
                r.update(outlet=it["outlet"], stored_date=it["date"], stored_title=it["title"], stored_text=it["body"],
                         topic_title=it["topic"], topic_description=it["description"],
                         topic_narrative=it["narrative"], event_dates=it["event_dates"])
            else:
                r.update(outlet=it["outlet"], stored_date=it["year"], page_url=it["url"], archive_url=it["wayback"],
                         stored_title=(rec and rec["title"]) or it["title"], stored_text=(rec and rec["body"]) or it["body"],
                         stored_byline=it["byline"], source_label=it["label"])
            manifest[key] = {"task": task, "item": n, "aid": it["aid"],
                             "rec": record_sha1(rec["title"], rec["date"], rec["body"]) if task == "audit" and rec else ""}
            rows.append(r)
    return rows, manifest


def instructions_text():
    lines = ["INDB annotation: how to fill your sheet", "",
             "Your sheet is a CSV file. Open it in Excel, LibreOffice Calc or Google Sheets. Each row is one check.",
             "For each row, read the story (stored_title, stored_text) and, for the audit and byline rows, open",
             "page_url or archive_url to see the original page. Then type your answer into answer_1, answer_2 ...",
             "next to each question, using exactly one of the values shown in brackets (y, n, 2, 1, 0, PTI ...).",
             "Leave an answer empty when its question says it applies only in some case and that case does not hold.",
             "notes is optional: write in your own words, or leave it empty.", "",
             "Decide every answer yourself. Do not use an AI tool, chatbot, voice agent or script to judge a story",
             "or to write notes. These checks are reported in a research paper as people's judgements.",
             "Some rows are also given to another annotator; do not compare answers with anyone.", "",
             "Do not change the key, annotator or task columns, and do not add or delete rows (sorting and filtering",
             "are fine). Save as CSV (in Excel: 'CSV UTF-8 (Comma delimited)') and mail the file back.",
             "You may return a part-filled sheet and the rest later; empty rows are ignored.", ""]
    for task, spec in TASKS.items():
        lines += [f"== {spec['name']}: {SHEET_BLURB.get(task, spec['blurb']).replace(' in the instructions', ' below')}"]
        for kind, f, q in questions(task):
            lines.append(f"  {q}")
            if kind == "field":
                lines.append("      " + f["help"].replace("'Can't tell'", "'unknown'").replace("guidelines, section 1", "guidelines below"))
                lines.append("      values: " + "; ".join(f"{o} = {lab}" for o, lab in f["opts"]))
        lines.append("")
    try:
        text = open(GUIDELINES, encoding="utf-8").read()
        m = re.search(r"^## 1\..*?(?=^## 2\.)", text, re.S | re.M)
        lines += ["== Relevance grading guidelines (grade against the topic's narrative)", "",
                  re.sub(r"\*\*(.+?)\*\*", r"\1", (m.group(0) if m else "")).strip(), ""]
    except OSError:
        pass
    return "\n".join(lines) + "\n"


def write_sheets(conn, items):
    names = users(conn)
    os.makedirs(SHEETS, exist_ok=True)
    os.chmod(SHEETS, 0o700)
    manifest = {"created": datetime.datetime.now().isoformat(timespec="seconds"), "users": {}}
    out = {}
    for u in names:
        rows, man = sheet_rows(items, names, u)
        path = os.path.join(SHEETS, f"INDB_annotation_{u}.csv")
        with open(path, "w", newline="", encoding="utf-8-sig") as f:   # the BOM makes Excel read UTF-8
            w = csv.DictWriter(f, fieldnames=SHEET_COLS, extrasaction="ignore")
            w.writeheader()
            w.writerows({k: cell(v) for k, v in r.items()} for r in rows)
        manifest["users"][u] = man
        out[u] = {"rows": len(rows), "file": os.path.relpath(path, ROOT)}
    with open(SHEET_MANIFEST, "w") as f:
        json.dump(manifest, f, indent=1)
    with open(os.path.join(SHEETS, "INSTRUCTIONS.txt"), "w", encoding="utf-8") as f:
        f.write(instructions_text())
    return out


def read_returned(path):
    """A returned sheet's rows, whatever the spreadsheet saved it as: UTF-8 with or
    without a BOM, else Windows-1252; comma, semicolon or tab separated."""
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    head = text.split("\n", 1)[0]
    delim = max((",", ";", "\t"), key=head.count)
    rows = list(csv.DictReader(io.StringIO(text, newline=""), delimiter=delim))
    return [{(k or "").strip().lstrip("﻿").lower(): (v or "").strip() for k, v in r.items()} for r in rows], \
        hashlib.sha1(raw).hexdigest()


def parse_answer(kind, f, value):
    """The stored value for one answer cell, None if empty, or raise ValueError."""
    v = value.strip()
    if not v:
        return None
    if kind == "flag":
        if v.lower() in YES:
            return True
        if v.lower() in {"n", "no", "false", "0"}:
            return False
        raise ValueError(v)
    v = re.sub(r"^(\d)\.0+$", r"\1", v)            # a spreadsheet may save 2 as 2.0
    for code, label in f["opts"]:
        if v.lower() in (code.lower(), label.lower()) or (code == "y" and v.lower() == "yes") \
                or (code == "n" and v.lower() == "no") or (code == "unknown" and v.lower() in ("cant tell", "can't tell")):
            return code
    raise ValueError(v)


def import_sheet(conn, items, path, user=None, dry=False):
    """Check a returned sheet against the manifest and store its answers as
    the annotator's, as the site would; empty rows are skipped, never erased."""
    manifest = json.load(open(SHEET_MANIFEST))
    rows, digest = read_returned(path)
    found = {r.get("annotator") for r in rows if r.get("key")}
    who = user or (found.pop() if len(found) == 1 else None)
    if not who or who not in manifest["users"]:
        sys.exit(f"cannot tell whose sheet this is (annotator column: {sorted(x for x in found if x)}); pass --user")
    mine = manifest["users"][who]
    problems, done = [], {t: {"rows": 0, "complete": 0} for t in TASKS}
    at = datetime.datetime.now().isoformat(timespec="seconds")
    seen = set()
    for line, r in enumerate(rows, 2):
        key = r.get("key", "")
        if not key:
            continue
        if r.get("annotator") and r["annotator"] != who:
            problems.append(f"line {line} {key}: annotator is {r['annotator']}, not {who}")
            continue
        m = mine.get(key)
        if not m:
            problems.append(f"line {line} {key}: not a row of {who}'s sheet")
            continue
        if key in seen:
            problems.append(f"line {line} {key}: the row appears twice; the first was kept")
            continue
        seen.add(key)
        task, item = m["task"], m["item"]
        if items[task].get(item, {}).get("aid") != m["aid"]:
            problems.append(f"line {line} {key}: the item now holds another story; skipped")
            continue
        clean, any_answer = {}, False
        for i, (kind, f, _) in enumerate(questions(task), 1):
            try:
                v = parse_answer(kind, f, r.get(f"answer_{i}", ""))
            except ValueError as e:
                problems.append(f"line {line} {key} answer_{i}: '{e}' is not one of the allowed values")
                v = None
            if kind == "flag":
                clean[f["key"]] = bool(v)
                any_answer |= bool(v)
            elif v is not None:
                clean[f["key"]] = v
                any_answer = True
        for f in TASKS[task]["fields"]:
            cond = f.get("only_if")
            if cond and f["key"] in clean and clean.get(cond[0]) != cond[1]:
                problems.append(f"line {line} {key}: '{clean[f['key']]}' given for a question that does not apply; dropped")
                clean.pop(f["key"])
        notes = r.get("notes", "")[:2000]
        if not any_answer and not notes:
            continue
        clean.update(notes=notes, _aid=m["aid"], _secs=None, _src="sheet", _sheet=digest)
        if task == "audit":
            clean["_rec"] = m["rec"]
        done[task]["rows"] += 1
        done[task]["complete"] += complete(task, clean)
        if not dry:
            with conn:
                conn.execute("""INSERT INTO ann (task, item, user, data, updated) VALUES (?, ?, ?, ?, ?)
                                ON CONFLICT (task, item, user) DO UPDATE SET data = excluded.data, updated = excluded.updated""",
                             (task, item, who, json.dumps(clean), at))
                conn.execute("INSERT INTO log (at, user, task, item, data) VALUES (?, ?, ?, ?, ?)",
                             (at, who, task, item, json.dumps(clean)))
    missing = len(set(mine) - seen)
    return {"annotator": who, "dry_run": dry, "imported": done, "rows_in_sheet": len(mine),
            "rows_missing_from_file": missing, "problems": problems}


# ---------------------------------------------------------------------------
# pages

CSS = """
:root{--bg:#f6f5f2;--panel:#fff;--ink:#1d1d1b;--muted:#64625c;--line:#e2dfd8;--accent:#1f5f8b;--accent-ink:#fff;
--ok:#2d7a46;--warn:#9a6a00;--bad:#a33a2b;--chip:#efede8;--focus:#c7dcec}
@media (prefers-color-scheme:dark){:root{--bg:#171716;--panel:#212120;--ink:#ecebe7;--muted:#a3a19b;--line:#34332f;
--accent:#6aa8d6;--accent-ink:#0d1b26;--ok:#6cc08a;--warn:#e0b45a;--bad:#e58a7c;--chip:#2c2b29;--focus:#25455e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.55 "Source Sans 3",system-ui,-apple-system,"Segoe UI",sans-serif}
a{color:var(--accent)}header{display:flex;align-items:center;gap:18px;padding:10px 20px;border-bottom:1px solid var(--line);
background:var(--panel);position:sticky;top:0;z-index:5}header .brand{font-weight:700;letter-spacing:.2px}
header nav{display:flex;gap:14px;flex:1}header nav a{text-decoration:none;color:var(--ink)}header nav a.on{color:var(--accent);font-weight:600}
header .who{color:var(--muted);font-size:14px}main{max-width:1280px;margin:0 auto;padding:20px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:18px 20px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px}
h1{font-size:22px;margin:0 0 6px}h2{font-size:18px;margin:0 0 8px}h3{font-size:15px;margin:16px 0 6px}
.muted{color:var(--muted)}.bar{height:8px;background:var(--chip);border-radius:6px;overflow:hidden;margin:6px 0 10px}
.bar>i{display:block;height:100%;background:var(--accent)}.btn{display:inline-block;border:1px solid var(--accent);
background:var(--accent);color:var(--accent-ink);padding:8px 14px;border-radius:7px;text-decoration:none;font-weight:600;cursor:pointer;font-size:14px}
.btn.ghost{background:transparent;color:var(--accent)}.btn:disabled{opacity:.45;cursor:default}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
.ann{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:18px;align-items:start}
@media (max-width:900px){.ann{grid-template-columns:1fr}}
.side{position:sticky;top:64px}.story{max-height:72vh;overflow:auto}.story p{margin:0 0 .8em}
.meta{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:14px;color:var(--muted);margin-bottom:8px}
.meta b{color:var(--ink);font-weight:600}.topic{border-left:4px solid var(--accent);padding-left:12px;margin-bottom:14px}
.q{margin:0 0 14px}.q .lab{font-weight:600;margin-bottom:2px}.q .help{font-size:13px;color:var(--muted);margin-bottom:6px}
.seg{display:flex;flex-wrap:wrap;gap:6px}.seg label{position:relative;display:inline-block}
.seg input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:pointer}
.seg span{display:inline-block;border:1px solid var(--line);background:var(--chip);padding:6px 12px;border-radius:7px;font-size:14px}
.seg input:checked+span{background:var(--accent);border-color:var(--accent);color:var(--accent-ink)}
.seg input:focus-visible+span{outline:3px solid var(--focus)}textarea{width:100%;min-height:70px;border:1px solid var(--line);
border-radius:7px;background:var(--bg);color:var(--ink);padding:8px;font:inherit}
.navrow{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px}.status{font-size:13px;color:var(--muted);min-height:1.2em}
.status.ok{color:var(--ok)}.status.bad{color:var(--bad)}.kbd{font:12px ui-monospace,monospace;border:1px solid var(--line);
border-radius:4px;padding:0 4px;background:var(--chip)}details{margin-top:12px}summary{cursor:pointer;font-weight:600}
.guide table{font-size:13px}.pill{font-size:12px;padding:1px 8px;border-radius:10px;background:var(--chip);color:var(--muted)}
.pill.ok{color:var(--ok)}.pill.part{color:var(--warn)}
.login{max-width:360px;margin:12vh auto}.login input{width:100%;padding:9px;border:1px solid var(--line);border-radius:7px;
background:var(--bg);color:var(--ink);font:inherit;margin:4px 0 12px}.err{color:var(--bad);margin-bottom:10px}
.links a{margin-right:14px}.warnbox{border:1px solid var(--warn);color:var(--warn);border-radius:7px;padding:8px 10px;font-size:13px;margin-bottom:10px}
"""

TEMPLATES = {
"base.html": """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{% block title %}INDB annotation{% endblock %}</title>
<style>{{ css|safe }}</style></head><body>
{% if me %}<header><span class="brand">INDB annotation</span><nav>
<a href="/" class="{{ 'on' if page=='dash' }}">Dashboard</a>
<a href="/task/audit/next" class="{{ 'on' if task=='audit' }}">Hand audit</a>
<a href="/task/grading/next" class="{{ 'on' if task=='grading' }}">Relevance grading</a>
<a href="/task/byline/next" class="{{ 'on' if task=='byline' }}">Byline check</a></nav>
<span class="who">Signed in as <b>{{ me }}</b></span>
<form method="post" action="/logout" style="margin:0"><input type="hidden" name="csrf" value="{{ token }}">
<button class="btn ghost" type="submit">Sign out</button></form></header>{% endif %}
<main>{% block body %}{% endblock %}</main></body></html>""",

"login.html": """{% extends "base.html" %}{% block body %}<div class="login card"><h1>INDB annotation</h1>
<p class="muted">Hand audit and relevance grading for the ECIR release.</p>
{% if error %}<div class="err">{{ error }}</div>{% endif %}
<form method="post" action="/login"><label>Account<input name="name" autocomplete="username" autofocus></label>
<label>Password<input name="pw" type="password" autocomplete="current-password"></label>
<button class="btn" type="submit">Sign in</button></form></div>{% endblock %}""",

"dash.html": """{% extends "base.html" %}{% block body %}
<h1>Your work</h1>
<div class="warnbox" style="font-size:14px"><b>Please read.</b> Decide every answer yourself, from the story and its page.
Do not use an AI tool (a chatbot, an assistant or a voice agent that writes for you) to judge a story or to write notes;
type notes in your own words, or leave them empty. The site records how long each answer takes, and these checks are
reported in the paper as people's judgements, so they must be yours.</div>
<p class="muted">Items are shared out among {{ names|join(', ') }}. Each person works through their own queue;
anyone may annotate any item, and a second annotation is kept to measure agreement.</p>
<div class="grid2">{% for t, p in prog.items() %}<div class="card"><h2>{{ tasks[t].name }}</h2>
<p class="muted">{{ tasks[t].blurb }}</p>
<div>Your queue: <b>{{ p.mine_done }}</b> of {{ p.mine }}</div><div class="bar"><i style="width:{{ (100*p.mine_done/(p.mine or 1))|round(1) }}%"></i></div>
<div>All items with an answer: <b>{{ p.done }}</b> of {{ p.total }}</div><div class="bar"><i style="width:{{ (100*p.done/(p.total or 1))|round(1) }}%"></i></div>
<table><tr><th>Annotator</th><th>Completed</th></tr>{% for u, n in p.by_user.items() %}<tr><td>{{ u }}</td><td>{{ n }}</td></tr>{% endfor %}</table>
{% if p.multi %}<p class="muted">Annotated by two or more people: {{ p.multi }} item{{ 's' if p.multi != 1 }}; exact agreement
{% for k, v in p.agree.items() %}{{ k }} {{ v }}%{{ ', ' if not loop.last }}{% endfor %}.</p>{% endif %}
{% if p.second %}<div>Your second opinions (blind, for agreement): <b>{{ p.second_done }}</b> of {{ p.second }}</div>
<div class="bar"><i style="width:{{ (100*p.second_done/(p.second or 1))|round(1) }}%"></i></div>{% endif %}
<p class="muted" style="font-size:13px">Median time per answer: {% for u, v in p.median_secs.items() %}{{ u }} {{ v if v is not none else '–' }}{{ ' s' if v is not none }}{{ ', ' if not loop.last }}{% endfor %}</p>
<div class="navrow"><a class="btn" href="/task/{{ t }}/next">{{ 'Continue' if p.mine_done else 'Start' }} my queue</a>
{% if p.second %}<a class="btn ghost" href="/task/{{ t }}/next?queue=second">Second opinions</a>{% endif %}
<a class="btn ghost" href="/task/{{ t }}/list">All items</a></div></div>{% endfor %}</div>
<div class="card" style="margin-top:18px"><h2>Write the sheets</h2>
<p class="muted">Fills <code>data/ecir/audit/audit_sample.csv</code> and <code>data/ecir/tasks/retrieval/author_sample.csv</code>,
which the paper's scripts read, from the annotations here (the assigned person's answer, else another's), and writes one CSV per
person under <code>data/ecir/annotate/exports/</code>. A copy of each blank sheet is kept the first time.</p>
{% if last %}<p>Last written {{ last.at }}: audit {{ last.audit.filled }} of {{ last.audit.rows }}, grading {{ last.grading.filled }} of {{ last.grading.rows }}.</p>{% endif %}
<form method="post" action="/export"><input type="hidden" name="csrf" value="{{ token }}"><button class="btn" type="submit">Write sheets now</button></form></div>
{% endblock %}""",

"list.html": """{% extends "base.html" %}{% block body %}<h1>{{ tasks[task].name }}: all items</h1>
<p class="muted">{{ rows|length }} items. Click an item to open it.</p><div class="card"><table>
<tr><th>Item</th><th>Assigned to</th>{% for u in names %}<th>{{ u }}</th>{% endfor %}<th>{{ 'Topic' if task=='grading' else 'Story' }}</th></tr>
{% for r in rows %}<tr><td><a href="/task/{{ task }}/{{ r.item }}">{{ r.item }}</a></td><td>{{ r.assignee }}{{ ' (you)' if r.assignee==me }}</td>
{% for u in names %}<td>{% if r.state[u]=='done' %}<span class="pill ok">done</span>{% elif r.state[u]=='part' %}<span class="pill part">started</span>{% endif %}</td>{% endfor %}
<td>{{ r.label }}</td></tr>{% endfor %}</table></div>{% endblock %}""",

"item.html": """{% extends "base.html" %}{% block title %}{{ tasks[task].name }} · item {{ it.item }}{% endblock %}{% block body %}
<div class="navrow" style="margin:0 0 12px"><h1 style="margin:0 12px 0 0">{{ tasks[task].name }} · item {{ it.item }} <span class="muted" style="font-weight:400">of {{ total }}</span></h1>
<span class="pill">assigned to {{ assigned }}{{ ' (you)' if assigned==me }}</span>
{% if others %}<span class="pill">also annotated by {{ others|join(', ') }}</span>{% endif %}</div>
<div class="ann"><section class="card">
{% if task=='grading' %}
<div class="topic"><div class="meta"><span>Topic</span><span>Event dates <b>{{ it.event_dates }}</b></span></div>
<h2>{{ it.topic }}</h2><p><b>Description.</b> {{ it.description }}</p><p><b>Narrative.</b> {{ it.narrative }}</p></div>
<div class="meta"><span>Story</span><span>Outlet <b>{{ it.outlet }}</b></span><span>Published <b>{{ it.date }}</b></span></div>
<h2>{{ it.title }}</h2><div class="story">{% for p in paras %}<p>{{ p }}</p>{% endfor %}</div>
<p class="muted" style="font-size:13px">The opening text the model saw, up to 1,500 characters; grade on what is shown.</p>
<details class="guide"><summary>Judging guidelines, section 1</summary>{{ guide|safe }}</details>
{% elif task=='byline' %}
<div class="meta"><span>Outlet <b>{{ it.outlet }}</b></span><span>Year <b>{{ it.year }}</b></span>
<span>Stored byline <b>{{ it.byline or '(none)' }}</b></span><span>Labelled <b>{{ it.label }}</b></span></div>
<h2>{{ it.title or '(no stored title)' }}</h2>
<div class="links"><a href="{{ it.url }}" target="_blank" rel="noopener noreferrer">Live page ↗</a>
<a href="{{ it.wayback }}" target="_blank" rel="noopener noreferrer">Wayback, {{ it.year }} ↗</a></div>
{% if not it.full_body %}<div class="warnbox">The full stored body could not be read; showing the sheet's opening only.</div>{% endif %}
<h3>Stored body</h3><div class="story">{% for p in paras %}<p>{{ p }}</p>{% endfor %}</div>
<details><summary>What to check</summary><p>The wire task labels a story <b>staff</b> when its byline names the outlet's
own journalist and an <b>agency</b> (PTI, ANI, IANS, Reuters, AP, AFP) when it is that agency's copy; the label comes from the
stored byline only, never from the text. Check the page: the byline, a credit line ("with inputs from PTI", "— Reuters") or a
dateline that names an agency. A staff byline over agency copy, or an agency credit on a staff story, makes the label wrong.</p></details>
{% else %}
<div class="meta"><span>Outlet <b>{{ it.outlet }}</b></span><span>Stored date <b>{{ it.date }}</b></span></div>
<h2>{{ it.title or '(no stored title)' }}</h2>
<div class="links"><a href="{{ it.url }}" target="_blank" rel="noopener noreferrer">Live page ↗</a>
<a href="{{ it.wayback }}" target="_blank" rel="noopener noreferrer">{{ 'Archived capture ↗' if it.capture else 'Wayback, nearest to the stored date ↗' }}</a></div>
{% if not it.full_body %}<div class="warnbox">The full stored body could not be read; showing the sheet's opening only.</div>{% endif %}
<h3>Stored body</h3><div class="story">{% for p in paras %}<p>{{ p }}</p>{% endfor %}</div>
<details><summary>What to check</summary><p>Compare the stored record with the source page (the live page, or the archive
capture where the live page is gone or changed). <b>Is it a story:</b> a single news story, column or editorial, not a listing, gallery,
navigation page or several stories run together. <b>Title:</b> the stored title is the story's headline. <b>Body:</b> the stored body is the
story's text, complete; "partial" if some is missing or other text is mixed in. <b>Date:</b> the stored date is the publication date, from the
page's dateline or printed date; "can't tell" if the page gives none.</p></details>
{% endif %}</section>
<aside class="card side"><form id="f" autocomplete="off">
{% for fld in tasks[task].fields %}<div class="q" id="q_{{ fld.key }}"><div class="lab">{{ fld.q }}</div><div class="help">{{ fld.help }}</div><div class="seg">
{% for v, lab in fld.opts %}<label><input type="radio" id="{{ fld.key }}_{{ v }}" name="{{ fld.key }}" value="{{ v }}" {{ 'checked' if mine.get(fld.key)==v }}><span>{{ lab }}</span></label>{% endfor %}</div></div>{% endfor %}
{% for fl in tasks[task].flags %}<div class="q"><label><input type="checkbox" name="{{ fl.key }}" {{ 'checked' if mine.get(fl.key) }}> {{ fl.label }}</label></div>{% endfor %}
<div class="q"><div class="lab">Notes</div><textarea name="notes" placeholder="Optional">{{ mine.get('notes','') }}</textarea></div>
<div class="status" id="st">{{ 'Saved earlier' if mine else '' }}</div>
<div class="navrow"><button class="btn" type="button" id="next">Save and next</button>
<a class="btn ghost" href="/task/{{ task }}/{{ prev }}">← {{ prev }}</a><a class="btn ghost" href="/task/{{ task }}/{{ nxt }}">{{ nxt }} →</a></div>
<p class="muted" style="font-size:12.5px;margin-top:12px">Keys: {% if task=='grading' %}<span class="kbd">2</span> <span class="kbd">1</span> <span class="kbd">0</span> grade,
<span class="kbd">u</span> unsure,{% elif task=='byline' %}<span class="kbd">y</span> <span class="kbd">n</span> label right or wrong,{% else %}<span class="kbd">a</span> all yes,{% endif %} <span class="kbd">Enter</span> save and next,
<span class="kbd">←</span> <span class="kbd">→</span> previous / next. Each choice saves at once.</p></form></aside></div>
<script>
const TASK={{ task|tojson }}, ITEM={{ it.item }}, CSRF={{ token|tojson }}, FIELDS={{ field_keys|tojson }}, CONDS={{ field_conds|tojson }}, QUEUE={{ queue|tojson }};
const f=document.getElementById('f'), st=document.getElementById('st');
function data(){const d={};for(const k of FIELDS){const c=f.querySelector('input[name="'+k+'"]:checked');if(c)d[k]=c.value;}
{% for fl in tasks[task].flags %}d[{{ fl.key|tojson }}]=f.querySelector('input[name="{{ fl.key }}"]').checked;{% endfor %}
d.notes=f.notes.value;return d;}
function needed(k,d){const c=CONDS[k];return !c||d[c[0]]===c[1];}
function done(){const d=data();return FIELDS.every(k=>!needed(k,d)||d[k]);}
function showConds(){const d=data();for(const k in CONDS){const q=document.getElementById('q_'+k);
if(q)q.style.display=needed(k,d)?'':'none';if(!needed(k,d))f.querySelectorAll('input[name="'+k+'"]').forEach(x=>x.checked=false);}}
showConds();
let pending=null;
async function save(){st.className='status';st.textContent='Saving…';
try{const r=await fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF':CSRF},
body:JSON.stringify({task:TASK,item:ITEM,data:data()})});if(!r.ok)throw new Error(r.status);
st.className='status ok';st.textContent='Saved '+new Date().toLocaleTimeString()+(done()?'':' (incomplete)');return true;}
catch(e){st.className='status bad';st.textContent='Not saved ('+e.message+'). Check the connection and try again.';return false;}}
f.addEventListener('change',()=>{showConds();save();});
f.notes.addEventListener('input',()=>{clearTimeout(pending);pending=setTimeout(save,700);});
async function next(){if(!done()){st.className='status bad';st.textContent='Answer every question first.';return;}
if(await save())location.href='/task/'+TASK+'/next?after='+ITEM+(QUEUE?'&queue='+QUEUE:'');}
document.getElementById('next').addEventListener('click',next);
document.addEventListener('keydown',e=>{if(e.target.tagName==='TEXTAREA'||e.ctrlKey||e.metaKey||e.altKey)return;
const pick=(k,v)=>{const el=document.getElementById(k+'_'+v);if(el){el.checked=true;save();}};
if(e.key==='Enter'){e.preventDefault();next();}
else if(e.key==='ArrowLeft'){location.href='/task/'+TASK+'/{{ prev }}';}
else if(e.key==='ArrowRight'){location.href='/task/'+TASK+'/{{ nxt }}';}
{% if task=='grading' %}else if(['0','1','2'].includes(e.key)){pick('grade',e.key);}
else if(e.key==='u'){const c=f.querySelector('input[name="unsure"]');c.checked=!c.checked;save();}
{% elif task=='byline' %}else if(e.key==='y'){pick('byline_correct','y');showConds();}
else if(e.key==='n'){pick('byline_correct','n');showConds();}
{% else %}else if(e.key==='a'){for(const k of FIELDS)pick(k,'y');}{% endif %}
});
</script>{% endblock %}""",
}

env = Environment(loader=DictLoader(TEMPLATES), autoescape=select_autoescape(["html"]))


def make_app():
    from fastapi import FastAPI, Request
    from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    items = load_items()
    guide = guidelines_html()
    last_attempt = {}

    def render(name, **kw):
        return HTMLResponse(env.get_template(name).render(css=CSS, tasks=TASKS, **kw))

    def current(request):
        return read_session(request.cookies.get("indb_ann"))

    def login_redirect():
        return RedirectResponse("/login", status_code=303)

    @app.get("/login", response_class=HTMLResponse)
    def login_page(request: Request):
        return render("login.html", me=None)

    @app.post("/login")
    async def login(request: Request):
        form = await request.form()
        name, pw = (form.get("name") or "").strip(), form.get("pw") or ""
        ip = request.client.host if request.client else "?"
        if time.time() - last_attempt.get(ip, 0) < 1.0:     # a crude brake on guessing
            time.sleep(1.0)
        last_attempt[ip] = time.time()
        conn = db()
        ok = check_login(conn, name, pw)
        conn.close()
        if not ok:
            return render("login.html", me=None, error="Unknown account or wrong password.")
        r = RedirectResponse("/", status_code=303)
        r.set_cookie("indb_ann", make_session(name), max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict")
        return r

    @app.post("/logout")
    async def logout(request: Request):
        r = RedirectResponse("/login", status_code=303)
        r.delete_cookie("indb_ann")
        return r

    @app.get("/", response_class=HTMLResponse)
    def dash(request: Request):
        me = current(request)
        if not me:
            return login_redirect()
        conn = db()
        prog = {t: progress(conn, t, items, me) for t in TASKS}
        names = users(conn)
        conn.close()
        lp = os.path.join(DATA, "last_export.json")
        last = json.load(open(lp)) if os.path.exists(lp) else None
        return render("dash.html", me=me, token=csrf(me), page="dash", task=None, prog=prog, names=names, last=last)

    @app.get("/task/{task}/list", response_class=HTMLResponse)
    def list_page(request: Request, task: str):
        me = current(request)
        if not me:
            return login_redirect()
        if task not in TASKS:
            return HTMLResponse("No such task", status_code=404)
        conn = db()
        names, anns = users(conn), annotations(conn, task, items)
        conn.close()
        rows = []
        for n in sorted(items[task]):
            got = anns.get(n, {})
            state = {u: ("done" if complete(task, got[u][0]) else "part") if u in got else "" for u in names}
            it = items[task][n]
            rows.append({"item": n, "assignee": assignee(names, n), "state": state,
                         "label": it["topic"] if task == "grading" else it["title"]})
        return render("list.html", me=me, token=csrf(me), task=task, page="list", rows=rows, names=names)

    @app.get("/task/{task}/next")
    def next_item(request: Request, task: str, after: int = 0, queue: str = ""):
        me = current(request)
        if not me:
            return login_redirect()
        if task not in TASKS:
            return HTMLResponse("No such task", status_code=404)
        conn = db()
        names, anns = users(conn), annotations(conn, task, items)
        conn.close()
        order = sorted(items[task])
        rotated = [n for n in order if n > after] + [n for n in order if n <= after]
        if queue == "second":
            # second opinions: the items this account gives a blind second answer
            todo = [n for n in rotated if second(names, n) == me
                    and not (me in anns.get(n, {}) and complete(task, anns[n][me][0]))]
            if not todo:
                return RedirectResponse("/?finished=" + task, status_code=303)
            return RedirectResponse(f"/task/{task}/{todo[0]}?queue=second", status_code=303)
        mine_open = [n for n in rotated if assignee(names, n) == me
                     and not (me in anns.get(n, {}) and complete(task, anns[n][me][0]))]
        # then items nobody has finished, so a fast annotator can help the others
        open_any = [n for n in rotated if not chosen(task, n, anns, names)[0]]
        target = (mine_open or open_any or [None])[0]
        if target is None:
            return RedirectResponse("/?finished=" + task, status_code=303)
        return RedirectResponse(f"/task/{task}/{target}", status_code=303)

    @app.get("/task/{task}/{item}", response_class=HTMLResponse)
    def item_page(request: Request, task: str, item: int, queue: str = ""):
        me = current(request)
        if not me:
            return login_redirect()
        if task not in TASKS or item not in items[task]:
            return HTMLResponse("No such item", status_code=404)
        conn = db()
        names, anns = users(conn), annotations(conn, task, items)
        with conn:
            conn.execute("INSERT INTO views (task, item, user, at) VALUES (?, ?, ?, ?)", (task, item, me, time.time()))
        conn.close()
        order = sorted(items[task])
        i = order.index(item)
        got = anns.get(item, {})
        it = items[task][item]
        if task in ("audit", "byline"):
            rec = fresh_record(it["aid"])
            if rec:
                it = dict(it, title=rec["title"] or "", body=rec["body"] or it["body"], full_body=bool(rec["body"]))
                if task == "audit":
                    it["date"] = rec["date"] or "(undated)"
                    if rec["ts"] and not it["capture"]:
                        it["capture"] = it["wayback"] = wayback(it["url"], ts=rec["ts"])
        return render("item.html", me=me, token=csrf(me), task=task, page="item", it=it, total=len(order),
                      paras=paragraphs(it["body"]), guide=guide, assigned=assignee(names, item),
                      others=[u for u in got if u != me], mine=got.get(me, ({}, None))[0],
                      prev=order[i - 1], nxt=order[(i + 1) % len(order)],
                      field_keys=[f["key"] for f in TASKS[task]["fields"]],
                      field_conds={f["key"]: list(f["only_if"]) for f in TASKS[task]["fields"] if f.get("only_if")},
                      queue="second" if queue == "second" else "")

    @app.post("/api/save")
    async def api_save(request: Request):
        me = current(request)
        if not me:
            return JSONResponse({"error": "signed out"}, status_code=401)
        if not hmac.compare_digest(request.headers.get("x-csrf", ""), csrf(me)):
            return JSONResponse({"error": "bad token"}, status_code=403)
        body = await request.json()
        task, item, data = body.get("task"), body.get("item"), body.get("data") or {}
        if task not in TASKS or item not in items[task]:
            return JSONResponse({"error": "no such item"}, status_code=404)
        clean = {}
        for fld in TASKS[task]["fields"]:
            v = data.get(fld["key"])
            if v in {o for o, _ in fld["opts"]}:
                clean[fld["key"]] = v
        for fld in TASKS[task]["fields"]:
            cond = fld.get("only_if")
            if cond and clean.get(cond[0]) != cond[1]:
                clean.pop(fld["key"], None)            # a conditional answer whose condition no longer holds
        for fl in TASKS[task]["flags"]:
            clean[fl["key"]] = bool(data.get(fl["key"]))
        clean["notes"] = str(data.get("notes") or "")[:2000]
        clean["_aid"] = items[task][item]["aid"]       # the story the answer is about
        vconn = db()
        seen = vconn.execute("SELECT MAX(at) FROM views WHERE task = ? AND item = ? AND user = ?",
                             (task, item, me)).fetchone()[0]
        vconn.close()
        clean["_secs"] = round(time.time() - seen, 1) if seen else None   # time from opening to this save
        if task == "audit":
            rec = fresh_record(items[task][item]["aid"])
            clean["_rec"] = record_sha1(rec["title"], rec["date"], rec["body"]) if rec else ""
        at = datetime.datetime.now().isoformat(timespec="seconds")
        conn = db()
        with conn:
            conn.execute("""INSERT INTO ann (task, item, user, data, updated) VALUES (?, ?, ?, ?, ?)
                            ON CONFLICT (task, item, user) DO UPDATE SET data = excluded.data, updated = excluded.updated""",
                         (task, item, me, json.dumps(clean), at))
            conn.execute("INSERT INTO log (at, user, task, item, data) VALUES (?, ?, ?, ?, ?)",
                         (at, me, task, item, json.dumps(clean)))
        conn.close()
        return {"ok": True, "complete": complete(task, clean)}

    @app.post("/export")
    async def export_now(request: Request):
        me = current(request)
        if not me:
            return login_redirect()
        form = await request.form()
        if not hmac.compare_digest(form.get("csrf") or "", csrf(me)):
            return HTMLResponse("Bad token", status_code=403)
        conn = db()
        export(conn, items)
        conn.close()
        return RedirectResponse("/", status_code=303)

    return app


# ---------------------------------------------------------------------------
# command line

def save_credentials(creds):
    os.makedirs(DATA, exist_ok=True)
    old = {}
    if os.path.exists(CRED_PATH):
        for line in open(CRED_PATH):
            if ":" in line:
                k, v = line.rstrip("\n").split(":", 1)
                old[k.strip()] = v.strip()
    old.update(creds)
    with open(CRED_PATH, "w") as f:
        f.write("".join(f"{k}: {v}\n" for k, v in old.items()))
    os.chmod(CRED_PATH, 0o600)


def set_password(conn, name, ordinal=None):
    pw = secrets.token_urlsafe(9)
    salt = secrets.token_hex(16)
    if ordinal is None:
        conn.execute("UPDATE users SET salt = ?, hash = ? WHERE name = ?", (salt, hash_pw(pw, salt), name))
    else:
        conn.execute("INSERT INTO users (name, salt, hash, ord) VALUES (?, ?, ?, ?)", (name, salt, hash_pw(pw, salt), ordinal))
    return pw


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--users", default="test1,test2,test3")
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    sub.add_parser("export")
    sub.add_parser("status")
    sub.add_parser("sheets")
    im = sub.add_parser("import-sheet")
    im.add_argument("path")
    im.add_argument("--user")
    im.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("passwd")
    p.add_argument("name")
    args = ap.parse_args()

    conn = db()
    if args.cmd == "init":
        have = set(users(conn))
        names = [n.strip() for n in args.users.split(",") if n.strip()]
        creds = {}
        with conn:
            for k, n in enumerate(names):
                if n in have:
                    print(f"{n}: exists (use passwd to reset)")
                    continue
                creds[n] = set_password(conn, n, ordinal=len(have) + k)
        if creds:
            save_credentials(creds)
            for n, pw in creds.items():
                print(f"{n}: {pw}")
            print(f"saved to {os.path.relpath(CRED_PATH, ROOT)} (mode 600)")
        secret()
    elif args.cmd == "passwd":
        if args.name not in users(conn):
            sys.exit(f"no account {args.name}")
        with conn:
            pw = set_password(conn, args.name)
        save_credentials({args.name: pw})
        print(f"{args.name}: {pw}")
    elif args.cmd == "export":
        print(json.dumps(export(conn, load_items()), indent=1))
    elif args.cmd == "status":
        items = load_items()
        for t in TASKS:
            print(t, progress(conn, t, items, None))
    elif args.cmd == "sheets":
        print(json.dumps(write_sheets(conn, load_items()), indent=1))
    elif args.cmd == "import-sheet":
        print(json.dumps(import_sheet(conn, load_items(), args.path, args.user, args.dry_run), indent=1))
    elif args.cmd == "serve":
        if not users(conn):
            sys.exit("no accounts yet: run init first")
        import uvicorn
        conn.close()
        uvicorn.run(make_app(), host=args.host, port=args.port, log_level="info")
        return
    conn.close()


if __name__ == "__main__":
    main()
