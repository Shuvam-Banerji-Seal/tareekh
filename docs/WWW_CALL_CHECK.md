# www_sbs.tex against the WWW 2027 Resource track call

> This check was made on the single-file paper (`www_sbs.tex`) on 17 December 2026, before the co-authors rewrote it on Overleaf as `paper/latex/www/WWW-27-resource/www-main.tex` with section files. That draft, as of the same evening, runs to 5 pages, comments out the Availability section (the links are cited from the abstract) and reports the annotators' AI-assisted checks; rows below that cite page counts or section numbers describe the earlier version.

Checked on 17 December 2026 against the call at
https://www2027.thewebconf.org/resource-submissions/ (quotes below are from it), with the
2024 call (https://www2024.thewebconf.org/calls/resource/) for comparison. The 2025 track page
(https://www2025.thewebconf.org/resource-track) did not load.

| The call asks for | Where the paper and release meet it |
|---|---|
| "at most four (4) pages, including references" | 4 pages; `paper/scripts/w04_www_check.py` fails the build on a fifth page |
| ACM template, `\documentclass[sigconf, screen, review]{acmart}` | the paper's first line; the gate also fails on any acmart warning, so the ACM reference format is kept |
| "Submissions are not anonymous" | five authors with affiliations |
| "a stable access link to the resource together with an explicit open-source or open-data license statement" | §7: Hugging Face and GitHub links once each; "Metadata, provenance and annotations are CC BY-NC-SA 4.0 and the code MIT; story text remains its publishers'" |
| "full access to the intact dataset to enable reviewers to independently verify data quality, novelty, annotation accuracy, and experimental reproducibility" | the whole release is public without login (one SQLite file, Parquet viewer tables, `ground_truth/` with every judgment round and the paper's runs); a clean clone plus the downloaded file reproduces every number of the paper byte for byte |
| "comprehensive supporting documentation" | dataset card (schema, statistics, quick start, 13 viewer configs, benchmarks, ethics, maintenance), datasheet, judging guidelines, `docs/CODE.md`, `ground_truth/README.md` |
| "plans for maintenance, versioning, governance, and long-term availability" (encouraged) | §7 (maintainer, versions, corrections, next steps) kept short at the authors' request; the card's "Maintenance and contact" gives maintainer, versions, corrections, private removal requests and plans |
| "a section on the ethical use of data ... data provenance and collection compliance, privacy and de-identification practices, licensing and copyright considerations, potential resource biases and misuse risks, and caveats for LLM-generated, synthetic, or automatically annotated data" | §8 has one run-in paragraph per item: Provenance and collection (robots.txt, User-Agents, the audit as of 1 November 2026), Privacy (flagged sensitive stories, names not redacted, removal requests), Copyright, Bias and misuse, Generated data |
| "the context, motivation, value and contributions of the proposed resource" | §1: why dates matter and how web dates fail; the gap in existing collections (NYT, Washington Post, NELA-GT, Gigaword, GDELT, Media Cloud, CC-News, Temporalia, FIRE); four contributions |
| "explicit descriptions of real-world use cases for intended target users" | §1 names the users (temporal IR, builders of crawlers and archives, studies of Indian news over time); §5 gives three benchmarks with baselines; §6 two studies, each tied to a use (time-aware query expansion; temporal priors that miss anniversaries) |
| review criteria: "originality, technical significance, resource quality, presentation clarity, accessibility and reproducibility, maintenance feasibility, documentation completeness, sustainability and practical usability" | five rounds of DeepSeek review and an Opus academic-paper-reviewer panel scored the paper against these criteria; the final panel's decision is Accept from all five seats |
| Web angle (topics: data resources, methods and insights on building resources) | contribution (2) is a measurement of how the Web misdates news (extraction placeholders, sitemap edit stamps, crawl dates, bot-defence decoys); §2–3 describe building from web archives, sitemaps and publishers' pages |

## How published resource papers are organised, and how this one follows

The call's own outline (context and motivation, the resource, its construction, its value with
use cases, availability, ethics) is the structure of the paper:
§1 Introduction (context, gap, contributions, users) · §2 Building the Collection ·
§3 Auditing the Dates and Pages · §4 the TAREEKH Dataset (collection statistics, topics,
relevance judgments) · §5 Benchmarks · §6 Studies TAREEKH Enables · §7 Availability and
Maintenance · §8 Ethical Considerations (with limitations).

Design choices for the 4-page format:
- a full-width teaser (Fig. 1) that encodes the pipeline with the data's own shares, so the build is readable at a glance;
- one full-width figure (Fig. 2) for the resource's shape and both studies;
- two compact tables: failure modes, and baselines with confidence intervals and a second assessor;
- every number a generated macro.
