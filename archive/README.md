# Archive

Nothing here is part of the pipeline. These files are kept because they document
how the corpus was actually built, and because some of them wrote rows that the
integrity passes later excluded, which is a fact a user of the data should be able
to verify rather than take on trust.

## `scrapers/`

The per-year and per-outlet collection scripts of the original runs (the earlier crawls), written
between 2025 and 2026 and superseded by the scripts in `pipeline/`. Besides collectors, the
folder holds the earlier crawls' database clean-up scripts and the scripts of an earlier
study of political coverage (`fill_myneta_*.py` and others, which read candidates'
affidavits, not news). They
carry absolute paths from the machine they ran on, so they will not execute as
they stand. **Do not run them.**

These wrote rows rather than collecting them:

| Script | What it did |
|---|---|
| `create_1996_articles.py` | Wrote encyclopaedic summaries of 1996 events as if they were news articles, on `eci.gov.in` and `en.wikipedia.org` URLs |
| `batch_2009_cdx_9.py` | Wrote a batch of 2009 rows on invented hostnames (`toi.com/articleshow/...`), each carrying the same generated period summary as its body |
| `generate_1996_synthetic*.py`, `scrape_1996_v3.py` | Generated 1996 election, cricket, budget and institution summaries on `eci.gov.in`, `icc-cricket.com`, `indiabudget.gov.in` and `archive.org/details/1996-...` URLs (`scrape_1996_v3.py` in its `phase3_synthetic_articles()`) |
| `batch_2009_cdx_1.py`–`_8.py`, `batch_2010_articles*.py`, `curate_2009_batch2.py`–`_4.py`, `curate_2009_process.py` | Wrote short summaries of real 2009–2010 events as if they were archived stories, under plausible outlet URLs (some with placeholder ids such as `Article1-345678.aspx`), with `source_type = 'wayback'` and no capture. Found on 29 October 2026 by a reviewer: 578 complete rows |

Rows a script wrote straight into the table carry `source_type = 'manual'`; an
earlier pass had filed 1,252 of them as `non_news_source`, and
`flag_nonarticle_rows.py --refile-manual` re-filed them as `fabricated` (4 November
2026 IST; 3 November UTC), each with a provenance record of the old reason.

These deleted rows outright, before this release's passes, which exclude instead:
`cleanup.py`, `cleanup_now.py`, `batch_cleanup.py`, `batch_delete.py`,
`batch_delete_small.py`, `quality_cleanup.py` (by its docstring, Kaggle snippets
and non-English stories), `quality_cleanup_pass2.py` (byline-as-title rows and short bodies under navigation titles) and
`fix_remaining_empty_titles.py`. What they deleted is not in the database and
cannot be counted from it.

`pipeline/flag_nonarticle_rows.py` now excludes, as `fabricated`, every row whose
body opens with a string literal of 150 characters or more anywhere in this
repository's code, so a script that writes text into the database cannot add
stories that pass for collected ones.

Every row these produced is excluded from the stories (it stays in the release as an excluded row, its text withheld when fabricated), under
`exclusion_reason IN ('fabricated', 'non_news_source')`, and the exclusion can be
checked directly:

```sql
SELECT exclusion_reason, COUNT(*) FROM articles
 WHERE is_complete = 0 AND exclusion_reason IN ('fabricated','non_news_source')
 GROUP BY 1;
```

## `url-lists/` and `collection-state/`

Not shipped with the release's code (they stay in the repository). Intermediate URL inventories from Wayback CDX sweeps, kept so that a collection
run can be traced back to the URL set it worked from.
