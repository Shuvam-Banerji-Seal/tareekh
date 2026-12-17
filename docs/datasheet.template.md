<!-- TEMPLATE: edit this file, not datasheet.md. Every count, share and score is a placeholder in braces, filled from paper/data/ by paper/scripts/e15_datasheet.py; its docstring gives the syntax. Type no number that the data determines. -->
# Datasheet for TAREEKH

TAREEKH (Hindi–Urdu for both "date" and "history"; earlier called INDB) is a collection of stories from the Indian press, dated {first_year:d} to {last_year:d}, in which every story records its source URL and route, what its date rests on and every correction made to it. This datasheet describes the release that accompanies the TAREEKH resource paper (`paper/latex/www/WWW-27-resource/www-main.tex`). It answers the questions of Gebru et al., "Datasheets for Datasets" (*Communications of the ACM* 64(12), 2021).

**How to read it.** Every count, share and score is filled by `paper/scripts/e15_datasheet.py` from the data files under `paper/data/`: the collection profile and task results that the paper's own numbers come from, the retrieval topics, and the earlier crawls' event records. Thresholds and parameters fixed in the code, such as the 90-word length gate, are written as text. "(pending)" marks a number that has not yet been computed. "To be confirmed" marks a decision the authors have not yet made. Files read for this rendering: {sources_read}. Not yet available: {sources_missing}.

**Paths.** Paths here are the code repository's paths (https://github.com/Shuvam-Banerji-Seal/tareekh): `pipeline/` (the passes), `archive/scrapers/` (the earlier crawls' scripts), `paper/scripts/`, `paper/data/` and `docs/`. Files under `data/ecir/` are stored in the release file's tables (the task tables, and verbatim in `artefacts`, keyed by their release path under `tasks/` and `checks/`).

**The earlier datasheet.** `paper/docs/datasheet.md` describes an older state of the collection, prepared for a different paper, with a political-coverage purpose and with layers (politicians, criminal cases, election results) that the paper does not describe as part of this release. Its counts, purpose and licence statement do not describe this release.

## Motivation

**For what purpose was the dataset created?**

For the evaluation of temporal information retrieval over three decades of Indian news. Events recur, names change, and every temporal method needs to know when a story was written. TAREEKH follows many outlets over {span_years:d} years.

**Was there a specific gap that needed to be filled?**

Two. The news test collections of retrieval offer length or breadth, rarely both: none of those the paper reviews that has retrieval topics lets a system follow many outlets across decades. The closest Indian precedent, the FIRE collections, serves ad hoc search over fixed newspaper collections rather than change across outlets and decades. And in the web archives from which such a collection can be built, dates fail in ways that look like valid data: an extraction tool's 1 January placeholder, a sitemap's edit stamp read as a publication date, a page header that prints the current date. TAREEKH therefore records, for every story, the evidence for its date and every repair made to it. On those records rest three tasks: document dating, temporal ad hoc retrieval and wire attribution.

**Who created the dataset, and on behalf of which entity?**

The authors of the paper: Shuvam Banerji Seal, Gautam Singh and Youktik Sajjan, Indian Institute of Science Education and Research Kolkata. Part of the collection comes from the project's earlier crawls, gathered for an earlier study of political coverage.

**Who funded the creation of the dataset?**

The paper does not state any funding. The earlier datasheet records no external funding for the earlier crawls. Funding for this release is to be confirmed.

## Composition

**What do the instances represent?**

An instance is one row of the `articles` table: a collected page, or (the `fabricated` rows) one that a script wrote into the table. A row is a **story** when `is_complete = 1` and `duplicate_of IS NULL`. Every count of stories in this datasheet and in the paper uses that definition:

```sql
SELECT COUNT(*) FROM articles WHERE is_complete = 1 AND duplicate_of IS NULL;
```

This release's passes delete no row (the earlier crawls' clean-up scripts did; see Preprocessing). A row that is not a story carries `is_complete = 0` and an `exclusion_reason` and keeps its text, except the decoys and fabricated rows, whose text the release withholds (`text_withheld`). A second capture of a story keeps its text and carries `duplicate_of`, which points at the row kept as the story.

**How many instances are there?**

| | Rows |
|---|---:|
| Rows held | {rows_total} |
| Excluded as not a story, each with a reason | {rows_excluded} |
| Usable captures (`is_complete = 1`) | {captures_usable} |
| Duplicate captures, in {duplicate_groups} groups | {duplicate_captures} |
| **Stories** | **{stories}** |

The stories hold {words_millions} million words, with a median of {words_median} words per story. They come from {outlets_with_stories} outlets: {outlets_english} English-language and {outlets_indian_language} Indian-language, an outlet counting as Indian-language when most of its stories are. Two of them are the BBC's (BBC News and BBC Hindi), and {stories_unknown_outlet} stories, from The Guardian, have no outlet. {outlets_ge100} outlets contribute at least 100 stories and {outlets_ge1000} at least 1,000 ({outlets_english_ge1000} of them English).

{stories_english} stories are in English. The other {stories_other_language} are written in an Indian script; they are labelled by script, kept, and left out of the tasks. {stories_before_first_year} stories carry a date before {first_year:d}.

**Rows excluded, by reason**

| `exclusion_reason` | What the row held | Rows |
|---|---|---:|
| `junk_first_pass` | A login wall, error page, crawler notice or navigation dump, excluded by the first pass (`flag_junk_articles.py`) before reasons were recorded row by row | {exclusion_reasons[junk_first_pass]} |
| `cloudflare_labyrinth` | A machine-written decoy essay that a bot-defence service (Cloudflare's AI Labyrinth) places behind hidden links on real pages, at its own `/cdn-cgi/` URLs, for crawlers it suspects of unauthorised scraping | {exclusion_reasons[cloudflare_labyrinth]} |
| `section_or_index` | A section front, listing, gallery, market table or archive index, including The Tribune's section pages stored whole | {exclusion_reasons[section_or_index]} |
| `shared_boilerplate` | A body shared, once the title is removed, by three or more different articles: an extraction failure | {exclusion_reasons[shared_boilerplate]} |
| `archive_crawl_notice` | An Internet Archive crawl notice stored in place of the page | {exclusion_reasons[archive_crawl_notice]} |
| `non_news_source` | A page from a host that is not the press (share links, copyright badges, Wikipedia, bare IP addresses and similar) | {exclusion_reasons[non_news_source]} |
| `sponsored_or_press_release` | A page from an outlet's paid or press-release section, recognised by its URL path | {exclusion_reasons[sponsored_or_press_release]} |
| `author_bio` | The journalist's profile page, extracted in place of the story | {exclusion_reasons[author_bio]} |
| `repeated_boilerplate` | A short text repeated across many rows: a teaser or boilerplate block | {exclusion_reasons[repeated_boilerplate]} |
| `legacy_font` | Indic text in a legacy font, Latin-1 glyphs that cannot be read as text | {exclusion_reasons[legacy_font]} |
| `fabricated` | A row that earlier collection scripts wrote into the database rather than collected (see Preprocessing) | {exclusion_reasons[fabricated]} |
| `comment_page` | A reader-comment page, stored with the thread's placeholder as its title | {exclusion_reasons[comment_page]} |
| `site_page` | The site's own pages: about, contact, privacy, terms, login and API endpoints, and Sify's shopping (product, category and affiliate) pages and home page | {exclusion_reasons[site_page]} |
| `nav_only` | Navigation links stored as the body | {exclusion_reasons[nav_only]} |
| `too_short` | Too short to be a story: fewer than 30 words, or under 200 characters in the first pass | {exclusion_reasons[too_short]} |
| `whole_page_dump` | A site header and navigation, or a whole page, stored as the body of an old story's URL | {exclusion_reasons[whole_page_dump]} |
| `no_body` | No body text | {exclusion_reasons[no_body]} |

Reasons counted but not listed above: {exclusion_reasons_unlisted}.

**What data does each instance consist of?**

The paper lists what is released with each story. The table gives the column that holds each item.

| Item | Column | Notes |
|---|---|---|
| Identifier | `article_id` | Used by every task file. |
| Outlet | `outlet_id`, named in `outlets` | Resolved from the URL's host (`canonicalize_outlets.py`). |
| Source URL | `canonical_url` | The publisher's original URL, also for an archived story: the capture its text came from is identified only where a capture timestamp was recorded (next row). |
| Capture timestamp | `wayback_timestamp` | For archived stories, where one was recorded: {archive_with_timestamp} of {archive_stories}, or {pct_archive_with_timestamp:.0f}%; {archive_timestamp_column} of them in this column, the rest only in the capture URL recorded in the provenance table's `source_url`. |
| Title | `title` | The outlet's masthead and desk labels removed (see Preprocessing). |
| Byline | `author` | Normalised: the credited persons, wire agencies, house credits and desks, in their original order (`normalize_bylines.py`). |
| Byline type | `byline_type` | `person`, `wire`, `house`, `desk` or `none`: the most specific kind present. |
| Section | `section` | A normalised desk label, from the page or inferred from the URL path. |
| Language | `language` | Set from the script of the text (`detect_language.py`). |
| Date | `published_date`, `published_date_precision` | NULL when no admissible date was found. Precision is `exact` (a full time stamp) or `day`; for {dated_precision_null} dated stories it was not recorded (NULL). The {monthly_lastmod_dated} dates taken from a monthly sitemap's last-modified stamp that no page date in the month confirms are marked `day` but are an upper bound on the publication date; where the page gives that same day ({sitemap_page_dated} sitemap-dated stories in all have their day from the page), the date is the page's. |
| Date evidence | `date_evidence` | What the date rests on (see Preprocessing). |
| Text | `body_text` | Distributed for non-commercial research (see Distribution); withheld (`text_withheld`) for bot-defence decoys and fabricated rows. |
| Exclusion reason | `exclusion_reason` | Set only on rows that are not stories. |
| Duplicate pointer | `duplicate_of` | Set only on second captures. |

With the stories come the provenance table (`provenance`), which records each collection by this release's collectors and every later change (the earlier crawls left no collection record); the task files; the code, with the earlier crawls' scripts; and this datasheet. The database is distributed as one zstd-compressed SQLite file (its full-text index left out, rebuilt with one statement), with Parquet copies of its main tables and the benchmarks' ground truth as JSON Lines and TREC files. The database also holds working columns not listed above, such as `source_type`, `word_count` and `content_hash`. The release's `stories` table keeps the working table's columns, including `source_type`, `collection_date`, `content_hash` and `word_count`, but not `body_html` (raw markup, kept for a few thousand rows) or `quality_score` (an internal score), and adds `text_withheld` and `sensitive_topic`; the text of fabricated rows and decoy essays is withheld, and the full-text index covers stories only.

**Is there a label or target associated with each instance?**

There is no per-story annotation. The tasks take their labels from metadata: document dating from the date, where its evidence is independent of the text, and wire attribution from the typed byline. Retrieval grades belong to (topic, story) pairs, not to stories. All three are described under Uses.

**Is any information missing from individual instances?**

Yes. Titles are present for {pct_titled}% of stories, bylines for {pct_authored}% ({pct_byline_person_or_wire}% naming a person or an agency; the rest are house credits and desks), a section label for {pct_sectioned}% and a date for {pct_dated}%. Of the dated stories, {dated_exact} carry a full time stamp and {dated_day} a date to the day.

A story with no admissible date is left undated rather than given a guessed date. A missing byline is not always a collection failure, since many stories ran without one.

**Are relationships between individual instances made explicit?**

Yes, in three ways. `duplicate_of` links a second capture of an article (under a port, a tracking parameter or a print view) to the story kept. A wire story printed by several outlets is a different relation: each outlet's copy is a separate story, none is marked as a duplicate, and `byline_type` identifies agency copy. The task files link stories to topics, runs and grades by `article_id`.

**Are there recommended data splits?**

The tasks come with fixed splits (see Uses). For analyses over time, the paper recommends treating the collection as a panel of (outlet, year) cells rather than as one stream: comparisons over time are best made within an outlet across its dense years, and results are best reported within outlets and dense cells. {cells_ge30} cells hold at least 30 stories and {cells_ge100} at least 100. The cell counts are in the collection profile (`paper/data/ecir_profile.json`, `cells_ge30` and `cells_ge100`; `panel_cells` lists the cells of the outlets with three or more dense years), which `paper/scripts/e01_ecir_profile.py` recomputes from the released database.

**Is the dataset a sample? If so, is it representative?**

TAREEKH is not a sample of Indian news in any statistical sense, and its counts do not measure what was published. It holds what archives and publishers kept, what each route could reach, and what the collectors were set to gather. These are the main biases.

- **Uneven density.** The routes that reach a year differ. The archive supplies almost all of the late 1990s and much of the 2000s, publishers' sitemaps fill the years after 2010 that the archive holds thinly, and the most recent years come mainly from the publishers' sites. The thinnest year is {thinnest_year:d}, with {min_year_count} stories. In {years_with_10_outlets} of the {span_years:d} years, ten or more outlets reach 30 stories.
- **Collection targets.** The collectors written for this release fill thin (outlet, year) cells, working toward a set number of stories per cell (`collect_era.py` and `collect_live.py`, option `--target`). A cell's count reflects that target and what the route could reach, not the outlet's output.
- **Concentration.** The three largest outlets ({top_outlets[0][name]}, {top_outlets[1][name]} and {top_outlets[2][name]}) hold {pct_top3_outlets}% of the stories, and the years 2025 and 2026 alone hold {pct_2025_2026}%.
- **Event windows collected on purpose.** The earlier crawls collected on purpose inside the windows of {tracked_events} events that a study of political coverage tracked, round-robin across outlets and including small outlets alongside the mainstream dailies. Those windows, some running for years, are denser than other periods, and an outlet's share of an event's coverage there is a property of the collection protocol, not of the newsroom. {topics_collected_for_event} of the retrieval topics concern such an event, and the paper reports them separately.
- **Selection by language and survival.** The collection reflects which outlets publish in English and which pages survived. National dailies and their cities are over-represented; regional and Indian-language journalism is under-represented. A model trained or evaluated on TAREEKH learns this selection along with the language.

**Are there any errors, sources of noise or redundancies?**

Yes, and they are labelled rather than hidden. See "Known defects and repairs" under Preprocessing, and the duplicate captures above. As an independent check, {refetch.all[sampled]} stories drawn at random ({refetch.per_class} for each kind of date evidence) were fetched again (`paper/scripts/e17_refetch.py`, run on {refetch.run_on}): a live story from the publisher's page, an archived one from its recorded capture where there is one ({refetch.recorded_capture[with_capture]} of the {refetch.recorded_capture[archived_sampled]} archived stories sampled) and otherwise from the capture nearest its stored date. {refetch.all[fetched]} could be fetched; {refetch.all[text_match]} of them carry the stored text (the others are mostly segments of The Tribune's 2000–05 multi-story pages, and two NDTV pages). Of the {refetch.all[page_dated]} whose markup gives a date, {refetch.all[same_year]} agree with the stored date on the year and {refetch.all[same_day]} on the day; these include the `metadata` stratum, which agrees by construction, since htmldate reads back the markup its date came from. The year disagreements were update stamps on The Hindu taken for publication dates, which led to `pipeline/undate_by_article_number.py` (it leaves undated the {undated_by_article_number} Hindu stories dated two or more years past the year of their article number) and to `pipeline/redate_from_stamp.py` (below), and a page whose markup gives today's date. A further {refetch.earlier_crawl_archived[sampled]} stories were drawn from the {earlier_crawl_archived} archived earlier-crawl stories whose date nothing else confirms (the earlier crawls read {by_collector[earlier_archive]} archived stories in all), and reported apart: of the {refetch.earlier_crawl_archived[page_dated]} whose page gives a date, {refetch.earlier_crawl_archived[same_year]} agree on the year and {refetch.earlier_crawl_archived[same_day]} on the day. The misses are a few days off, or keep the page's month and day under a later year, as a crawl that took the year from its capture would. Weighting each kind of evidence by its share of dated stories, with the dates that agree with the page by construction left out (`metadata`, and sitemap dates the page confirms: `collect_live.page_confirms`), the earlier crawls' live pages also left out and reported apart (most were dated by htmldate from the same markup; {refetch.stratified[earlier_crawl_live][same_day]} of {refetch.stratified[earlier_crawl_live][page_dated]} sampled agree on the day), and the archived earlier-crawl part estimated from both samples, the stored date agrees with the page's own markup on the day for about {refetch_stratified_day_pct:.0f}% of the stories this covers and on the year for {refetch_stratified_year_pct:.0f}%. This is agreement with the markup, not accuracy: the markup can be wrong where the stored date is right (an update stamp, a date the story mentions), and both can share an error.

**Is the dataset self-contained?**

The database holds the stories with their metadata, their provenance and the rows excluded, and the task files refer to it by `article_id`. Source URLs point to publishers' sites, which change and disappear. An archived story keeps its URL and, where recorded, its capture timestamp, so its text can be re-obtained from the Internet Archive by anyone holding the metadata. The stories remain their publishers' copyright, and captures are subject to the Internet Archive's terms.

**Does the dataset contain data that might be considered confidential?**

No. It holds stories their publishers made public, and no data gathered from private individuals.

**Does the dataset contain data that might be offensive or distressing?**

It contains news reporting, as published, of violence, crime, sexual violence and communal conflict.

**Does the dataset identify any people?**

Yes. Stories name the people who appear in the news, and bylines name journalists. Bylines are typed, not resolved to individuals. No field records a person's age, gender, religion, caste or any other attribute.

**Does the dataset contain data that might be considered sensitive?**

Stories report on crime, religion, caste and communal conflict. Indian law bars naming the victims of sexual offences and children in conflict with the law; where an outlet printed such a name, the story still carries it. No screening removes such names; instead the release sets a `sensitive_topic` flag, by a word list, on the {release.counts[sensitive_topic_stories]} stories about sexual offences or juvenile offenders, so that users can leave them out. The Digital Personal Data Protection Act 2023 governs personal data in the collection. The release gives a takedown channel, and a removal is recorded in the provenance table like any other change. Takedown contact: {takedown_contact}.

## Collection process

**How was the data associated with each instance acquired?**

Every story is text read from a web page: an archived capture or the publisher's own site. Each page is reduced to text, title, byline and metadata with trafilatura. Stories come by three routes.

| Route | Stories | Share | How |
|---|---:|---:|---|
| Archived captures | {stories_by_source[archive]} | {source_pct[archive]:.1f}% | Pages captured by the Internet Archive, found through its capture index (CDX) and read in their unmodified form. Collected for this release by `pipeline/collect_era.py`, and before it by the earlier crawls. |
| Publishers' sitemaps | {stories_by_source[sitemap]} | {source_pct[sitemap]:.1f}% | `pipeline/collect_live.py` reads the date sitemaps that The Times of India, Economic Times, Hindustan Times, The Indian Express, New Indian Express and Deccan Herald keep of their back catalogues, and fetches each article from the publisher's site where its `robots.txt` permits. |
| Publishers' pages read directly | {stories_by_source[live]} | {source_pct[live]:.1f}% | Publishers' sites and feeds read directly, mostly by the project's earlier crawls, which did not consult `robots.txt` (see below); {reparse_live_stories} of these stories were added by this release's re-parse of The Tribune (`pipeline/reparse_tribune.py`), which read the live pages without consulting `robots.txt`. The earlier crawls also read many of the archive captures above: counted by collector, this release's collectors gathered {by_collector_release_pct:.1f}% of all stories and the earlier crawls the rest. {stories_common_crawl} of these stories came from Common Crawl. |

A story counts under the archive when it has a recorded capture timestamp or was stored as an archive capture, and under the sitemaps when `collect_live.py` collected it; every other story counts under the earlier crawls (`paper/scripts/e01_ecir_profile.py`).

**What mechanisms or procedures were used to collect the data?**

Python collectors in `pipeline/`, and for the earlier crawls the scripts kept in `archive/scrapers/` (nothing records which of them wrote a given row). This release's sitemap collector (`pipeline/collect_live.py`) read each site's `robots.txt` and fetched only the paths it allows all agents, at one request a second per host. Its passes that re-read publishers' pages (`reparse_tribune.py`, `recover_missing_dates.py`, `recover_authors.py`, `redate_from_page.py`), and the archive collector's fallback to the live page where no capture served ({collect_era_live} stories, `collect_era.py`), did not consult `robots.txt`, nor did the earlier crawls, whose scripts (`archive/scrapers/`) mostly sent a browser's User-Agent string, some a self-described research bot's and some none (their library's default), and one of which (`collect_topic_articles.py`) fetched with trafilatura's own; until 30 October 2026 the other crawlers sent a desktop browser's User-Agent string; the crawler now sends one that names it (`INDB-research`) and its authors' address, and reads `robots.txt` for that name (`pipeline/pacing.py`). Checked against each site's `robots.txt` on {robots.checked_on}, of the {robots.checked} stories fetched from publishers' own sites, over {robots.hosts} hosts, {robots.disallowed} of those whose host's `robots.txt` could be read fall on paths now disallowed to a generic crawler (`pipeline/check_robots.py`); the release would withhold the text of any such story and keep its metadata. For {robots.unread_stories} of those stories, on {robots.unread_hosts} hosts, the request for `robots.txt` was answered with a 4xx today (403 to the named crawler on most hosts, 404 on a few), which RFC 9309 lets a crawler read as allowing all; a 5xx or network failure would have counted as disallowing all. A 403 may also be the site refusing the crawler, so these stories are not checked against a file. The four found on 30 October 2026 (EPW account pages and The Quint's API) were not stories and are now excluded. The Internet Archive, which blocked the project at three requests a second, is queried no faster than once every 1.5 seconds, and every pass that reads it or a publisher goes through `pipeline/pacing.py`. A fetch redirected to a different page is refused, since a dead article URL often lands on a home page whose metadata would supply today's date and another story's byline. An archived capture is preferred to the live page, being the version that existed at the time, except by the date and byline recovery passes (`recover_missing_dates.py`, `recover_authors.py`), which read the live page first where no capture is recorded, and by the Tribune re-parse (`pipeline/reparse_tribune.py`), which read the live page first and the archive only as a fallback: {reparse_live[repaired_live]} of the stories it repaired now carry text read from the live site, {reparse_live[repaired_live_archive_route]} of them still filed under the archive route (`source_type` `wayback`) by which they were first collected, so they are counted among the archived captures above and fall outside the robots.txt check, which reads only stories from publishers' own sites. The earlier datasheet records that no authentication or paywall was circumvented by the earlier crawls.

Every story passes the audits listed under Preprocessing; the gates are this release's collectors'. A page becomes a story only with at least 90 words ({stories_under_90_words} shorter stories are kept, mostly news briefs from the earlier crawls; {release_under_90} of this release's fell below 90 when later repairs removed an echoed headline or a closing stamp), no short title with words such as "index", "archive", "headlines" or "front page" in it (which also refuses some real headlines), and none of the signatures of the defects listed under Preprocessing. The sitemap and archive collectors (`collect_live.py`, `collect_era.py`) store English by default, so their language check (`not_english`) does not refuse anything; the stories `reparse_tribune.py` added passed a script gate (more than 90% Latin script); `detect_language.py` sets the language afterwards from the script.

**How were these mechanisms validated?**

Every outlet era was validated before collecting from it, by collecting a dozen stories and checking each against its page. The whole collection was then audited repeatedly for the defects listed under Preprocessing. A sample of {audit.items} stories, drawn on {audit.drawn} with an equal number from each route and era, was checked by hand against the source pages (`paper/scripts/e14_audit_sample.py`; the authors' annotation site, `annotate/app.py`, shows each story as the database now holds it). The hand checks (this audit, the relevance grades and the byline check) are done by five annotators, each filling a personal sheet (`annotate/app.py sheets`; the answers are read back with `import-sheet`), told to decide each answer themselves and not to use AI tools; every third item is also in another annotator's sheet and answered blind, so that agreement between people can be reported. The sheets came back on 17 December 2026; the annotators then reported that they had used an AI assistant to understand the stories while deciding each answer themselves. Two annotators agree on nearly every item they both answered, and some notes recur word for word across annotators, so the assistant likely shaped many answers: the results below are AI-assisted checks, not independent human judgments. Every answer is released in `ground_truth/human/` (see its README). An earlier round on three shared logins was set aside: its answers arrived in bulk through a relay, with notes in one template, and how they were made could not be established. The sample is scored as drawn (`paper/scripts/e22_audit_score.py`): each row keeps the stratum it was drawn from, and a story that a later pass excluded or re-dated still counts with the checker's answer. Each rate is weighted by the number of rows it is over that each stratum holds (the stratum's size at drawing times the share of its checked rows that qualify). The site stores with each answer a fingerprint of the record shown, and the scorer reports how many records changed after they were judged. The rates are reported once 95% of the sample is checked, under Preprocessing.

**What was the sampling strategy?**

For the archive, each outlet is described as a sequence of eras, each with a URL prefix, a span of years and an article-URL pattern, because outlets changed their URL schemes several times. The capture index returns captures in alphabetical order and truncates the list, so discovery shards each year by month, day or leading character, in random order, and splits only truncated shards. A sparse year is read exhaustively and a dense one sampled across its whole calendar. For the sitemaps, `collect_live.py` reads an outlet's date sitemaps for the years whose cells are thin. Both collectors stop at a per-cell target. The earlier crawls followed their own aims, including the event windows described under Composition. The biases that follow are set out there.

**Who was involved in the data collection process?**

The authors wrote and ran the collectors and checked the results. Five annotators (named in the release only as ann1 to ann5) did the hand checks, with an AI assistant's help by their own account; no crowd workers were used. Language models were used among other things to write and debug code, to draft the retrieval topics and to grade the retrieval pool.

**Over what timeframe was the data collected?**

The stories are dated from {first_year:d} to {last_year:d}. Each row records when it was collected (`collection_date`, and `fetched_at` in the provenance table). The earlier datasheet records that the earlier crawls ran in 2025 and 2026. The sources do not give a single collection period for the whole release.

**Were any ethical review processes conducted?**

No. The work involved no human participants and used only text its publishers made public, and it was not submitted for institutional ethics review.

**Was the data collected from the individuals in question directly?**

No. It was read from publishers' public pages, publishers' sitemaps and the Internet Archive.

**Were the individuals in question notified, and did they consent?**

No. The people in the collection are named in published news. The earlier datasheet notes that notification is neither practicable nor standard for archival media research. A person who wants a story removed can use the takedown channel. Takedown contact: {takedown_contact}.

**Has an analysis of the potential impact on data subjects been conducted?**

The sources record no formal impact analysis. The paper's ethics section names the risks considered: people named in the news, the legal bar on naming some of them, the crawler's conduct, and the collection's selection by language and outlet. Its terms leave the stories their publishers' copyright, redistributed for non-commercial research only, and its limitations note that the topics are major events a model may know.

## Preprocessing, cleaning and labelling

**Was any preprocessing, cleaning or labelling of the data done?**

Yes. Each pass is a script in `pipeline/`, and none deletes a row. An exclusion is recorded as the row's `exclusion_reason`; a changed value is recorded in the provenance table with the value it replaced (for a re-decoded or re-parsed body, the previous body's hash; see below). The passes are:

- **Exclusion:** `flag_junk_articles.py` and `flag_nonarticle_rows.py`. The latter's core test removes each body's leading title, hashes the rest, and counts the distinct articles (by the identifier in the URL) sharing each hash. One article fetched several ways is a duplicate; three or more articles sharing a body are an extraction failure.
- **Duplicates:** `mark_duplicates.py` keeps, for each body, the row with the most metadata (date, then byline, then longest body, then lowest identifier) as the story, and points the others at it.
- **Outlets:** `canonicalize_outlets.py` gives every row the outlet that owns its URL's host.
- **Titles:** `repair_text.py` removes the outlet's own masthead and desk path; `repair_title_echo.py` separates headlines run into bodies and clears titles that are not headlines; `recover_titles.py` reads the headline from an archived capture's heading markup.
- **Text:** `repair_text.py` reverses mis-decoding and restores dropped bytes; `reparse_tribune.py` re-parses The Tribune's mis-segmented 2000–2005 archive.
- **Dates:** `fix_dates_from_url.py`, `fix_placeholder_dates.py`, `fix_impossible_dates.py`, `verify_dates_sitemap.py`, `redate_from_page.py`, `recover_missing_dates.py`, and `record_date_evidence.py`, which records what each date rests on.
- **Bylines:** `normalize_bylines.py` normalises bylines and types them.
- **Sections and language:** `infer_sections.py` labels desks from URL paths; `detect_language.py` sets the language from the script.

### Dates and their evidence

A date is assigned by an explicit order of evidence. First comes the date in the URL, where the outlet's URL scheme has one. Next comes the publisher's sitemap, read as a filing: a daily sitemap dates an entry to its day, while a monthly sitemap's last-modified stamp only bounds it from above. Then comes the dateline printed on the page, with a publication cue (*Posted*, *Published*) preferred to an update cue, then an Indian Standard Time stamp or the edition date at the head of the text. Metadata comes last, and is refused when it says 1 January. Where the day a page was read is recorded (a capture timestamp or a collection date), a date may fall at most a day after it, for time zones; and a printed date on that very day yields to earlier metadata, since some sites print the current date in their header.

Each story records what its date rests on in `date_evidence`:

| `date_evidence` | The date rests on | Stories | Share |
|---|---|---:|---:|
| `url` | The date in the story's URL, whose year agrees with the stored date's year. Independent of the text. | {date_evidence[url]} | {date_evidence_pct[url]:.1f}% |
| `sitemap` | The publisher's sitemap, as the collector's source or as the check that verified or corrected the stored date. Independent of the text. For {sitemap_page_dated} of these stories the day is the page's own date (its markup), within the period the sitemap files the story in; the sitemap stands behind the month and year, not the day. | {date_evidence[sitemap]} | {date_evidence_pct[sitemap]:.1f}% |
| `printed_dateline` | A date printed on the page (a dateline, a publication cue, an edition date), chosen at collection or by a later re-dating pass. | {date_evidence[printed_dateline]} | {date_evidence_pct[printed_dateline]:.1f}% |
| `metadata` | Page metadata, as chosen by the collectors of this release. | {date_evidence[metadata]} | {date_evidence_pct[metadata]:.1f}% |
| `earlier_crawl` | A date from the earlier crawls, which did not record their evidence (page metadata or a dateline, read by trafilatura). | {date_evidence[earlier_crawl]} | {date_evidence_pct[earlier_crawl]:.1f}% |
| NULL | Undated: no admissible date was found. | {date_evidence[undated]} | {date_evidence_pct[undated]:.1f}% |

Three cautions apply to these categories.

- `url` certifies the year, which is what the dating task needs. Separately, `fix_dates_from_url.py` corrected stored dates that lay more than two days from the URL's date (a month for Frontline, whose URLs give the issue).
- As `pipeline/record_date_evidence.py` computes it, `earlier_crawl` also takes any date that `recover_missing_dates.py` later read from a page for an undated story, unless the URL or a sitemap confirms it. Such a date was read with the order of evidence above, and the provenance table records how; the category does not.
- Only `url` and `sitemap` are independent of the text. The dating task uses only those two. The earlier crawls' dates were checked against URLs and sitemaps where those exist: of the {earlier_crawl_url_check[stories]} earlier-crawl stories whose URL carries a date, the stored date contradicted it for {earlier_crawl_url_check[contradicted]} ({earlier_crawl_url_check[wrong_year]} in the year), and all of these were corrected. The remaining `earlier_crawl` dates are unchecked and should be trusted no further than that rate, and the re-fetch of archived earlier-crawl stories above, suggest.

### Known defects and repairs

Each defect below was found while building the collection, and each repair keeps a record of what it replaced.

| Defect | Signature and action | Rows |
|---|---|---:|
| 1 January placeholders | trafilatura's fallback date. Replaced by the dateline's date where the stored text prints one; kept where a dateline, URL or sitemap confirms 1 January; otherwise set undated. | {jan1_changed} changed: {jan1_redated} re-dated, {jan1[set_null]} set undated |
| Dates contradicting the URL | Stored date more than two days from the URL's date (a month for Frontline, whose URLs give the issue): corrected; {url_off_left[stories]} stay more than two days off, nearly all Frontline's within that month. | {url_date_corrections} |
| Impossible dates | Later than the day the page was read: set undated. | {impossible_dates_cleared} |
| Crawl and capture dates | Dates the earlier crawls took from the day they read a page (`fix_crawl_dates.py`): the Times of India's printed filing time replaces a stored date in another year; a stored year that contradicts Frontline's volume number is cleared; on {crawl_dates[placeholder_days]} placeholder days, which hold many times the stories of the days around them while the stories on them that print a date print another, a story takes a printed publication or time-stamped date, or is cleared. | {crawl_dates[total]}: {crawl_dates[redated]} re-dated, {crawl_dates[cleared]} set undated |
| An update printed above the original date | Pages that print an update above the original date, as The Hindu's migrated archive does: re-read with publication cues preferred. | {dates_redated_from_page} re-dated |
| A publication stamp cut from the text | The closing stamp ("Published - October 19, 2014 08:24 pm IST", "First Published: Dec 14, 2016") that the byline pass removed from bodies, recorded in provenance, read as the publication date (`redate_from_stamp.py`); dates resting on a URL or a sitemap are left. | {stamp_dates[total]}: {stamp_dates[dated]} undated stories dated |
| Sitemap edit stamps | A monthly sitemap's last-modified stamp read as an upper bound, not as the publication date. | {sitemap_corrected} corrected ({sitemap_lastmod_edits} it would have moved, read as the date) |
| Bot-defence decoys | Machine-written essays served under `/cdn-cgi/`, all from one outlet: excluded. | {exclusion_reasons[cloudflare_labyrinth]} |
| Fabricated rows | Written into the database by scripts, not collected: excluded. | {exclusion_reasons[fabricated]} |
| Sponsored pages | Paid or press-release sections, by URL path: excluded. | {exclusion_reasons[sponsored_or_press_release]} |
| Page dumps | A site header and navigation, or a whole page, stored as a story's body: excluded. | {exclusion_reasons[whole_page_dump]} |
| Mis-decoded text | UTF-8 decoded as Latin-1 or Windows-1252: reversed with ftfy and nothing else. | {text_repairs[title_encoding]} titles, {text_repairs[body_encoding]} bodies |
| Dropped bytes | A quotation mark, dash or currency sign reduced to one stray byte: restored, partly by inference, in stories with the damage's signature. A bare `â` remains in {residue_left[bare_a]} stories (see "What could remain wrong"). | {text_repairs[dropped_bytes]} |
| Masthead titles | The outlet's own masthead and desk labels around the headline: cut. On The Telegraph's date-path archive, a title that was the brand alone was replaced by the body's first line, checked there to be the headline. | {text_repairs[title_branding]} cut; {text_repairs[title_first_line]} taken from the first line |
| Titles that are not headlines | A site banner, navigation bar, or the name of the site, an edition or a desk, or the body's opening cut mid-line, as the title: cleared, and the headline read from an archived capture's heading markup where one could be. | {text_repairs[title_not_headline]} cleared; {titles_recovered} headlines recovered from captures |
| Echoed headlines | The headline repeated as the body's first line, or below page furniture: the line cut and kept in provenance. | {text_repairs[title_echo]} |
| Author profiles | The author's profile that The Indian Express (ending in a "Read More" link) and the Hindustan Times (after "- ABOUT THE AUTHOR") print under a story, kept by the extractor as the story's last paragraphs (`repair_author_profile.py`, version 3): cut from the "ABOUT THE AUTHOR" marker, or, before a "Read More" teaser, from the paragraph that opens with the author's first name and a verb a profile uses ("X is a ..."), else only the teaser. A desk byline anchors nothing; a page with three or more "Read More" lines is a digest and is left alone; nothing is cut across an agency credit line or past three quarters of a body. Versions 1 and 2 also cut story text (recurring paragraphs, credit lines, other outlets' tails; then desk-byline matches, signed tweets and digest teasers); the seventeenth and eighteenth reviews found them, and each was undone from a copy whose bodies match the logged hashes before the next ran. The task files keep their text as split, before this repair, so some dating and wire stories still end in a profile; profiles that open otherwise, or exceed three quarters of their story, keep all but their teaser. | {author_profile_rows} |
| Markup and residue | Paragraph markup left in a body; an HTML entity whose ampersand was stripped (`quot;`); the Times of India's dateline drop capital, lost (`EW DELHI:`); replacement characters (U+FFFD) left where a character was lost at decoding, usually three for one character: decoded, restored or, for the replacement characters, inferred as an apostrophe or dash where the context leaves one reading (`repair_residue.py`). | {text_repairs[body_markup]} bodies de-tagged, {text_repairs[body_entity]} bodies and {text_repairs[title_entity]} titles decoded, {text_repairs[dropcap]} initials restored, lost characters inferred in {text_repairs[lost_char]} stories |
| Mis-segmented archive | The Tribune's 2000–2005 section pages, split by an old scraper wherever a dateline began: re-parsed by the pages' numbered story anchors. | {tribune_reparsed} repaired, {tribune_inserted} added |
| Duplicate captures | One article under several URLs: one row kept as the story. | {duplicate_captures} |

{text_repaired_rows} rows carry at least one text repair.

**1 January placeholders.** The earlier crawls dated pages with trafilatura, which, finding only a year on a page, returns 1 January of it. Where the stored text still printed the publisher's dateline ({jan1_checkable} stories), the stored year was wrong in {jan1_wrong_year_pct}% of them. A 1 January date from the earlier crawls is therefore no evidence even of the year.

**Crawl dates.** Where a story's own URL carries its date, `fix_dates_from_url.py` reads it. On 30 October 2026 that pass was widened to every URL scheme in the collection that carries a date (Rediff's sections other than news, its slide shows, ANI's filing stamp, LiveMint, The Tribune's 1998–2000 paths, India Today, Frontline's issue date) and found that the earlier crawls had stored the day they read a page for whole outlets: every ANI story was dated 18–20 May 2026. On Rediff, whose archive pages print a header date that is often a month early, the URL is preferred to that header. The largest placeholder day, {crawl_dates[largest_day]}, held {crawl_dates[largest_day_rows]} such stories.

**Sitemap edit stamps.** Of {sitemap_checked} stored dates checked against the publishers' sitemaps, reading the last-modified stamp as the publication date would have moved {sitemap_lastmod_edits} to later days. Read as an upper bound, the stamp is consistent with {sitemap_consistent_pct}% of them and corrects {sitemap_corrected}.

**Decoys.** The decoys are fluent essays on topics such as tribology and xenobotany, which a bot-defence service (Cloudflare's AI Labyrinth) places behind hidden links on real pages, at its own URLs, for crawlers it suspects of unauthorised scraping; an earlier crawl followed those links. Only their URL path and topic give them away.

**Fabricated rows.** Earlier collection scripts wrote rows into the database that were never collected: rows with plausible URLs and short summaries of real events, rows whose host was built from the outlet's name (`toi.com`) with one generated summary shared by the whole batch, and rows that scripts entered directly (`source_type` `manual`), among them 1996 election, cricket, budget and institution summaries under `eci.gov.in`, Wikipedia, `icc-cricket.com`, `indiabudget.gov.in` and `archive.org/details` URLs, which an earlier pass had filed as `non_news_source` (re-filed with provenance, `flag_nonarticle_rows.py --refile-manual`). The first kind was found because its text appears verbatim in the scripts, and every body that matches a string in the project's code is excluded.

**Page dumps.** Rows from the Hindustan Times held the site's 2025–26 header and navigation as the body of an old story's URL, and an old scraper stored whole Tribune pages under a numeric URL fragment. The Tribune's section pages stored whole are excluded as `section_or_index`.

**What is inferred rather than read.**

- Dropped bytes. Characters that the surviving bytes determine (the rupee sign, the euro sign, the ellipsis) are restored exactly. The rest are inferred from context: apostrophes in contractions, dashes in number ranges, quotation marks by pairing. This is done only in stories with the defect's signature, and the repair is marked as inferred in provenance. Single and double quotation marks can no longer be told apart, so double is used.
- 1 January replacements take the date of the dateline in the stored text, as read by `pipeline/datelines.py`.
- On a placeholder day, a story is re-dated only from a printed publication cue or a time-stamped date; a bare date in the text is too often a date the story mentions. A placeholder day is found by rule (eight times the median of the 30 days around it, and at least 80% of the stories on it that print a date printing another), so a day of genuine bursts in a sparse archive could in principle be cleared too.
- A lost drop capital is restored only where exactly one dateline city in the same outlets ends with what is left.
- Replacement characters (U+FFFD) left where a character was lost (three for a three-byte character, such as a curly quote or a dash) are inferred as an apostrophe inside a word, or a dash between spaces, from the characters around them (`repair_residue.py`); quotation marks, being single or double, are left.
- Section labels are inferred from the URL path, with a small vocabulary, for stories that carried none. `infer_sections.py` has recorded {sections_inferred} such inferences, each with its raw token and rule.
- Language is assigned from the script of the text. Devanagari is split into Hindi and Marathi by outlet. `detect_language.py` changed {languages_detected} rows.
- `byline_type` is assigned by rules, not checked story by story.
- Re-parsed Tribune stories were matched to their stored rows by dateline and opening words.
- The story kept from a group of duplicate captures is chosen by rule.

**What could remain wrong.**

- A defect that leaves no signature would survive every pass described here. The hand audit (AI-assisted, as described under Collection process) estimates what the passes missed (`paper/scripts/e22_audit_score.py`, over the {audit.frame_stories} dated stories of 1997–2026 when it was drawn, each stratum weighted by the rows it holds that a rate is over; reported once 95% of its rows are checked): {audit.overall[not_story][pct]}% of rows are not single stories, and of the stories {audit.overall[title][pct]}% carry a wrong or missing title, {audit.overall[body][pct]}% a body that is wrong, incomplete or mixed with other text and {audit.overall[date][pct]}% a wrong date where the page gives one.
- Dates resting on a printed dateline, on metadata or on the earlier crawls are not independent of the page, and were checked against URLs and sitemaps only where those exist.
- A story left undated may well have had a date that its page did not state.
- The placeholder pass left alone 1 January dates of `exact` precision, which come from structured metadata.
- A restored quotation mark may be double where the publisher set a single one.
- {boilerplate_lost[stories]} stories, each one article captured under several URLs, were excluded with all their copies ({boilerplate_lost[rows]} rows) by an earlier run of the boilerplate rule, which counted the URLs as different articles. The rule as it now stands keeps one copy (`pipeline/flag_nonarticle_rows.py`, `restorable()`); a restore was run and undone on 2 November 2026, because the kept copies also need the title and crawl-date passes, and they return in the next release.
- {capture_day_left} of the {capture_day_checkable} archived stories dated by an earlier crawl alone (`date_evidence` `earlier_crawl`) that keep a capture time (in `wayback_timestamp` or a recorded capture URL) are dated to the capture's own day, in UTC or in Indian time (against {capture_day_url_base[same]} of {capture_day_url_base[checkable]} URL-dated archived stories): a capture date taken for the publication date, as some earlier crawls did. Found by the twenty-fourth review; no pass yet repairs it, and the stories' `date_evidence` (`earlier_crawl`) already marks the date unconfirmed. Where the capture time is not recorded the same defect cannot be checked.
- The task splits were cut before the author-profile repair, so some of their texts keep an author's profile that `repair_author_profile.py` later cut, which can name a staff author or give career dates. Counted by text (the start of the logged cut found in the split's text): {task_profiles_left[wire][test][with_profile]} of the {task_profiles_left[wire][test][texts]} wire-attribution test texts and {task_profiles_left[dating][test][with_profile]} of the {task_profiles_left[dating][test][texts]} masked dating test texts; in training, {task_profiles_left[wire][train][with_profile]} wire and {task_profiles_left[dating][train][with_profile]} dating texts; in development, {task_profiles_left[wire][dev][with_profile]} and {task_profiles_left[dating][dev][with_profile]}. In the masked wire text, which the attribution models read, masking deletes bylines and each body's last lines, yet the profile's text, or its "ABOUT THE AUTHOR" header alone, survives in {task_profiles_left[wire_masked][train]} training, {task_profiles_left[wire_masked][dev]} development and {task_profiles_left[wire_masked][test]} test texts (found by its words after the header and the author's name, which masking removes); a surviving profile, or the header, which only staff stories carry, can give away a staff label.
- The collectors' title test applies to this release's collectors only. {index_title_left} stories from the earlier crawls have a title it would refuse: some are tag, category and index pages, others real news ("Wholesale price index dips in May"), since the test also refuses such headlines. Pages it does not catch remain as well, among them {toi_ifsc_pages} Times of India bank-code lookup pages (`/ifsc-bank-codes/`).
- {rediff_navigation} of Rediff's {rediff_stories} stories still open with the site's navigation bar ("| HOME | ..."), which no pass removes; a date printed in it is the page's, not the story's.
- Not every lost character was restored. The dropped-bytes repair runs only on stories with the damage's signature, and leaves what the context does not decide, so a bare `â` remains in {residue_left[bare_a]} current stories, mostly The Times of India's ({residue_left[bare_a_toi]}); a few are genuine (Château). U+FFFD remains in {residue_left[fffd_bodies]} bodies and {residue_left[fffd_titles]} titles ({residue_left[fffd_chars]} characters, usually three for each one lost), mostly quotation marks. A query for a word next to such a character can miss it.
- The tests for decoys, fabricated rows and sponsored pages rest on signatures: a URL path, a string in the project's code, a section path. A case without the signature passes them.
- Stories from the earlier crawls shorter than 90 words are kept. Most are news briefs, but they did not pass the length gate that this release applies.

**Was the raw data saved in addition to the cleaned data?**

Partly. This release's passes delete nothing: excluded rows and duplicate captures keep their text. Before them, the earlier crawls' clean-up scripts (`archive/scrapers/`, listed in its README) deleted rows outright, among them, by their own descriptions, Kaggle snippets ({earlier_deletions_claimed[kaggle]} by `quality_cleanup.py`'s count), non-English stories ({earlier_deletions_claimed[non_english]} by the same count), byline-as-title rows and short bodies; those rows are not in the database and cannot be counted from it. The release withholds the text of the decoy essays and fabricated rows (`text_withheld`), keeping their metadata. The provenance table keeps a replaced title, date or byline, and a line cut from a body, in full. For a body that a repair re-decoded or re-parsed (`repair_text.py`, `reparse_tribune.py`), or whose appended author profile was cut (`repair_author_profile.py`, which also keeps up to 200 characters from the start of the first paragraph cut and from the end of the last), it keeps the SHA-256 hash of the previous body, not its text; `repair_residue.py` keeps a SHA-1 hash. Raw pages were not generally kept: `repair_text.py` notes that none were kept from which the dropped bytes could have been re-decoded. An archived story can be re-read from its capture.

**Is the software used to preprocess and label the data available?**

Yes. The code is public in the GitHub repository: the passes in `pipeline/`, the earlier crawls' scripts in `archive/scrapers/` and the analysis and baselines in `paper/scripts/`. One build command (`make ecir` in `paper/`) recomputes the paper's numbers: the collection's statistics from the database, and the rest from the released files (grades, runs, model outputs, the re-fetch and robots.txt checks), which the database alone cannot regenerate; the release file holds all of them, and `docs/CODE.md` says how to lay them out.

## Uses

**Has the dataset been used for any tasks already?**

Yes, for the three tasks the paper defines, with baselines; their labels, files and limits follow. The paper also describes how {evstory.memory:len} events live on in the collection (`paper/scripts/e21_events.py`, results in `paper/data/ecir_events.json`): counted only on the {evstory.story[base_stories]} stories this release's collectors gathered by outlet and year, none chosen for an event, as mentions per 10,000 of an outlet's stories averaged over a year's outlets, by released patterns. The earlier crawls' event windows were collected on purpose, so counts over the whole collection would follow what was collected rather than what was written.

### Document dating

- **Task.** Given the text of a story, predict the year it was published.
- **Labels.** The year of the stored date, for English stories whose date rests on the URL ({dating.labels[url]} stories) or on a sitemap filing ({dating.labels[sitemap]} stories), both independent of the text, counted when the splits were drawn (`e03_dating.py`; later date repairs moved a few stories in or out). A dateline or metadata date is never a label, since the text would then contain its own answer.
- **Splits.** For each year with enough labelled stories ({dating.years:len} years, {dating.years[0]:d} to {dating.years[-1]:d}), a sample with a fixed seed of up to 1,000 training, 100 development and 200 test stories. In all: {dating.n_train} training, {dating.n_dev} development and {dating.n_test} test stories, the test set from {dating.n_outlets_test} outlets and balanced across years. No test or development story shares its headline, or half of its sampled 8-word shingles, with a story placed before it. Lines that recur in 20 or more of an outlet's training stories (its page templates) are removed from every text. Each method is also run on text with explicit date expressions, years and time stamps masked. Within-outlet test sets cover the outlets labelled in at least 15 years; there are {dating.within_outlets:len} such outlets.
- **Files.** In `data/ecir/tasks/dating/`: `train.jsonl`, `dev.jsonl` and `test.jsonl` (`article_id`, `year`, `outlet`); `train_masked.jsonl`, `dev_masked.jsonl` and `test_masked.jsonl` (the masked text as the classifiers read it); and one `within_<outlet>.jsonl` per within-outlet set. Results are in `paper/data/ecir_dating.json`. All are written by `paper/scripts/e03_dating.py`.
- **Limits.** A label is only as right as the URL or sitemap behind it, and it gives only the year. Outlet and era are entangled: an outlet prior that reads no text dates {dating.results[outlet][acc]}% of test stories to the exact year. In {dating.results[mixed_years][years_left_out]:len} years one outlet supplies more than half of the test stories, and there a classifier can learn the outlet rather than the time. In the other {dating.results[mixed_years][years]} years the masked TF-IDF classifier dates {dating.results[mixed_years][tfidf_lr_masked][acc]}% exactly, against {dating.results[mixed_years][outlet][acc]}% for the outlet prior and {dating.results[mixed_years][chance]}% by chance. Only English stories are labelled.

### Temporal ad hoc retrieval

- **Task.** Given a topic that describes a news event, rank all stories of all dates. Each topic comes in two forms. In the primary form every date expression is removed from the title and description (`strip_dates` in `paper/scripts/e05_retrieval.py`), so that a system must find when the event happened from what the topic says of it. In the other form the description names the event's dates, as a searcher might, and a system may use them.
- **Topics.** {retrieval.topics} topics, two for each year from {topic_first_year:d} to {topic_last_year:d}, over {retrieval.categories:len} subject areas. Each is in TREC form (title, description, and a narrative of what is relevant, partly relevant and not) with the event's start and end dates and a reference source. The topics were drafted with a language model and checked by the authors against the reference source for each event; {topics_wikipedia} of the {retrieval.topics} references are Wikipedia articles. Several topics deliberately share their words with other years' events, since telling those apart is what the task tests. {topics_collected_for_event} topics concern events whose windows the earlier crawls collected on purpose.
- **Runs.** {retrieval.runs:len} runs in the current pool: {retrieval.runs:code}. `runs/extra/` holds the first pipeline's SQLite FTS5 runs and their re-rankings (E5, MiniLM, priors), released but neither pooled nor reported. Names beginning `nd_` use the topic with its dates removed and `td_` the topic as written; `dense_minilm`, named before this convention, is the dense run on the topic as written (its dates-removed twin is `nd_dense`). The runs whose names end in `_prior` read the topic's event dates, and are oracles. `td_rm3_text` reads dates only from the words of the description. `nd_rm3_tfb` finds its window from the dates of its own top stories; that window meets the event's for {retrieval.feedback_windows[overlaps_event]} of {retrieval.topics} topics. `nd_rm3_llm` takes its window from an open language model ({retrieval.llm_windows[model]}) asked, with the dates-removed topic alone, when the event took place (`paper/scripts/e19_query_dating.py`); its window meets the event's for {retrieval.llm_windows[meets_event_window]} topics, and its answers are in `llm_windows.json`. BM25 and RM3 runs come from Pyserini (`paper/scripts/e16_pyserini.py`), dense and re-ranker runs from `e06_dense.py`. Runs of an earlier SQLite FTS5 pipeline (`e05_retrieval.py`: BM25, a window filter, cross-encoder and E5 re-rankings) are in `runs/extra`, released but not pooled.
- **Pools.** The union of every run's top {retrieval.pool_depth} stories for each topic: {retrieval.pooled} topic–story pairs, {retrieval.pooled_unique} distinct stories. The first round pooled 20 deep over 12 runs; the second, after the date and text passes of 30 October 2026, 30 deep over these runs, and the stories new to the pool were graded then.
- **Grades.** Each pooled pair is graded 0 (not relevant), 1 (partly relevant) or 2 (relevant) against the topic's narrative, under the released guidelines (`docs/ecir/judging_guidelines.md`). A Claude Haiku 5.5 assessor grades every pooled pair, given the guidelines' grading section verbatim and a topic's stories in random order with their publication dates withheld (`paper/scripts/e18_assess.py`); each batch's prompt, stories and output are released under `assess/`, with a manifest. Two irregularities of the first round are recorded there and were repaired: the prompts of the first 41 topics said that a story naming the event is not relevant, against narratives that grade a passing mention as partly relevant; all {judged.regraded_topics} were graded again under a prompt that lets the narrative decide, one of them (T37) at once in the first round, {judged.second_round_topics} whole in a second round, and the first-round grades still standing for the other {judged.third_round[topics]} in a third ({judged.third_round[pairs]} pairs, of which {judged.third_round[changed_pct]}% changed: {judged.third_round[raised]} raised, {judged.third_round[lowered]} lowered); and four stories that assessors skipped were graded by a separate batch. **These are model grades.** Five annotators graded a stratified sample of them with an AI assistant's help (see Collection process): an AI-assisted check, not independent human validation. An earlier pool, from the first runs over the topics with their dates stated, was partly graded on 4 October 2026 by two open models (DeepSeek-V4.1-Flash and GLM-5.3-Flash) while the grading was set up, many of their requests failing on rate limits; that pool was replaced when the topics gained their dates-removed form and the runs were redone, and its grades are neither used nor released. {judged.grades_primary[2]} pairs are relevant and {judged.grades_primary[1]} partly relevant. A second assessor grades a stratified sample again (up to five stories inside and five outside each topic's window); the two agree exactly on {judged.agreement[exact_pct]}% of {judged.agreement[pairs]} pairs (Cohen's kappa {judged.agreement[kappa]:.2f}), which measures their consistency, not their validity. The cost of withholding the date is measured on the same sample in identical batches, graded once with each story's publication date shown and twice without it (`e18_assess.py blind`): showing the date changes {judged.date_effect[outside][dated_vs_blind_pct]}% of the grades outside the event's window and {judged.date_effect[inside][dated_vs_blind_pct]}% inside, against {judged.date_effect[outside][blind_vs_blind_pct]}% and {judged.date_effect[inside][blind_vs_blind_pct]}% between the two runs without it (the excess outside has a 95% interval of {judged.date_effect[outside][difference_ci][0]} to {judged.date_effect[outside][difference_ci][1]} points, over topics). The {judged.predate[pairs]} pairs graded 1 or 2 whose story ran more than a year before its event, where grading without the date is most at risk, were graded again with the date shown (`e18_assess.py predate`): {judged.predate[lowered_pct]}% of their grades fall, and correcting them would change no run's nDCG@10 by more than {judged.predate[max_ndcg10_change]:.3f}; the released primary grades stay the blind ones. Assessors marked {judged.unsure[pairs]} primary grades unsure; dropping them changes no run's nDCG@10 by more than {judged.unsure[max_ndcg10_change]:.3f}. Annotators, each working alone on a personal sheet (`annotate/app.py sheets`), grade a sample of {judged.author_sample} pairs, blind to the model's grades but not to the date, up to two per topic in each of three strata, a short stratum filled from the others (inside the window; outside it and graded relevant or partly relevant by the model; outside it and graded not relevant), with the story's date shown. Their agreement with the model (reported once 95% of the pairs are graded): {judged.author_agreement[all][exact_pct]}% exact over the sampled pairs, {judged.author_agreement[pool_weighted_exact_pct]}% weighted to the pool, Cohen's kappa {judged.author_agreement[all][kappa]:.2f}. {judged.topics_without_relevant} topics have no story graded 1 or 2 and are left out of the means.
- **Files.** Topics: `paper/data/ecir_topics.json`, and in the release `topics.dates_removed.txt` and `topics.dates_stated.txt` in TREC format. The dates-removed file holds each title and description exactly as the `nd_` runs were queried with them; the date expressions were removed mechanically, so a few descriptions read awkwardly (T03, T06, T41). Its narratives point to the dates-stated narratives, which the grades follow, rather than being stripped of dates. Runs: `data/ecir/tasks/retrieval/runs/*.run`, in TREC run format. Pool: `pool.jsonl` (topic, `article_id`, and the title, date, outlet and opening text). Grades: `judgments/claude-haiku-5-5.jsonl` (topic, `article_id`, grade, an unsure flag, the assessor's reason and the batch), `.repeat.jsonl`, `.dated.jsonl`, `.blind.jsonl` and `.blind_repeat.jsonl` (each also holds a few pairs that have since left the pool, because their stories were excluded or found to be copies; the statistics use only the pairs still pooled), and in the release the primary grades as TREC qrels (`qrels.txt`). The authors' sample: `author_sample.csv` (its key, `author_sample_key.json`, records each pair's topic, story and stratum; now that the sample is graded, both are released as `ground_truth/human/relevance.jsonl`). Results: `paper/data/ecir_retrieval.json` and `paper/data/ecir_judged.json`.
- **Limits.** The grades are a model's, made without the story's date: a story of another year's event that shares the topic's words can be graded relevant, which the dated re-grade measures and the authors' sample over-samples. The judging model may have read these outlets in training. Pools are {retrieval.pool_depth} deep, and an unjudged story counts as not relevant. Scored against the pool of the other runs alone, no run loses more than {judged_loro_max_ndcg_drop:.3f} in nDCG@10, but each run has a near-twin in the other topic form: leaving out a whole family of runs (one ranking model in both forms, or every run with a time prior) costs up to {judged_lfo_max_ndcg_drop:.3f}, so a new system, above all a dense or time-aware one, should report the share of its top ten that is judged and the condensed nDCG@10, which skips unjudged stories. The topics are major national events, which a language model may simply know, so the task as built does not test local or minor news. The event window (three days before an event to thirty after) is a convention of the runs, not a relevance criterion.

### Wire attribution

- **Task.** Given the text of a story, say who wrote it: a named journalist of the outlet (`staff`) or one of the agencies {wire_agencies}.
- **Labels.** From the typed byline, never from the text. A `person` byline is `staff`, unless it also names an agency ("...; PTI"), when the story is left out ({wire.staff_mixed_left_out} such stories); a `wire` byline naming one of the agencies is that agency. Generic credits ("Agencies"), syndicated newspapers and house credits are left out, as are outlets that are themselves agencies. Available: {wire.available[staff]} staff stories and {wire_agency_stories} agency stories, from {wire.years[0]:d} to {wire.years[1]:d}.
- **Splits.** {wire.sizes[train]} training, {wire.sizes[dev]} development and {wire.sizes[test]} test stories, with {wire.test_by_class[staff]} test stories per class; the test stories come from {wire.outlets_test} outlets. Each class is drawn round-robin over its years; no year gives more than twice its even share of a class's training stories; and no development or test story is a near-copy of one in an earlier split, so that one agency story printed by two outlets is not learned and then tested. The masked condition deletes agency names, credits, byline lines, desk codes and each body's first and last lines.
- **Files.** In `data/ecir/tasks/wire/`: `train.jsonl`, `dev.jsonl` and `test.jsonl` (`id`, `outlet`, `year`, `label`, `url`, `author`, `text`, `masked`), and `byline_audit.csv`, a sample of test bylines written out for checking by hand. Results are in `paper/data/ecir_wire.json`. All are written by `paper/scripts/e10_wire.py`.
- **Limits.** A label is only as right as the byline: agency copy printed under a staff byline, or a staff story credited to an agency, is mislabelled. The byline check (`paper/scripts/e23_byline_score.py`; AI-assisted, as described under Collection process) finds {byline.correct_pct}% of the {byline.items} sampled labels right. The raw text names the agency in only {wire_named_min:.0f}–{wire_named_max:.0f}% of agency stories. An outlet prior that reads no text reaches {wire.methods[outlet_prior][acc]}% accuracy, against {wire.methods[majority][acc]}% for always guessing one class.

**Is there a repository that links to papers or systems that use the dataset?**

The GitHub repository's README (https://github.com/Shuvam-Banerji-Seal/tareekh) lists the papers that use it.

**What other tasks could the dataset be used for?**

Studies that hold the outlet fixed while time varies, which the panel of (outlet, year) cells supports; the paper follows five renamed places this way. Tests, in other collections built from web archives, for the defects documented here.

**Is there anything about the composition or collection that might affect future uses?**

Yes. Density is uneven and concentrated (see Composition). The evidence behind a date differs from story to story and is recorded in `date_evidence`. Some repairs are inferences. The retrieval grades are a model's. Results should be reported within outlets and dense cells.

**Are there tasks for which the dataset should not be used?**

- Measuring how much an outlet published, or how much attention a subject received, from counts of stories. Counts follow the routes, what survived, the collectors' per-cell targets and the event windows collected on purpose.
- Generalising to the Indian press as a whole. TAREEKH is mostly the English-language press, and within it national dailies and their cities are over-represented.
- Treating the collection as one stream and pooling results across it, rather than reporting them within outlets and dense cells.
- Treating the retrieval grades, or the annotators' AI-assisted checks of them, as independent human relevance judgments.
- Treating a date that rests on a printed dateline, on metadata or on the earlier crawls as independent of the text, for instance as a dating label.
- Reading an undated story as one that had no date.
- Profiling or tracking named individuals. Bylines are typed, not resolved to individuals, and the collection was not built to describe people.
- Redistributing story text outside the terms of the release (non-commercial research and text-and-data mining). The stories remain their publishers' copyright.

## Distribution

> **Release terms (version 1.0, December 2026)**
>
> - Data licence: Creative Commons Attribution-NonCommercial-ShareAlike 4.0 (CC BY-NC-SA 4.0) for the metadata, date evidence, provenance, exclusion labels, task splits, topics, runs, grades and documentation. The stories' text remains its publishers' copyright and is redistributed for non-commercial research and text-and-data mining only.
> - Code licence: MIT.
> - Access: public, with no login, at https://huggingface.co/datasets/ShuvBan/tareekh (one file, `tareekh-v1.0.sqlite.zst`) and https://github.com/Shuvam-Banerji-Seal/tareekh (code, paper sources, documentation).
> - DOI: none yet. The Hugging Face repository is versioned by commit; cite the commit hash with the version.
> - Version identifier: 1.0. The `meta` table of the file records the version, the build time and the commits of the code that built it.
> - Takedown contact: {takedown_contact}.

**Will the dataset be distributed to third parties outside the entity on whose behalf it was created?**

Yes. The data, its provenance, the tasks and the code are public.

**How will the dataset be distributed?**

As one zstd-compressed SQLite file, `tareekh-v1.0.sqlite.zst`, on Hugging Face. It holds the story, outlet and provenance tables (`stories`, `outlets`, `provenance`) and a view, `corpus`, of the usable distinct stories (`is_complete = 1 AND duplicate_of IS NULL`). Tables in the working database that serve other projects (for example the political-coverage tables) are not part of the release. The full-text index is left out to keep the file small; one SQL statement, given in the dataset card, rebuilds it. The same file holds the tasks: `dating_examples` and `wire_examples` (splits, labels and the text the models read), and `retrieval_topics`, `retrieval_qrels`, `retrieval_runs`, `retrieval_judgments`, `retrieval_windows` and `retrieval_pool`. The `artefacts` table holds every other release file verbatim, each with its SHA-256: the judging guidelines, the assessors' prompts, batches and outputs, the checks behind the paper (`checks/refetch_sample.jsonl`, each re-fetched story's outcome; `checks/robots_check.json`, each host's `robots.txt` status and any disallowed story; `checks/events.json`), the dating, wire and fine-tuning results (`tasks/dating/results.json`, `tasks/wire/results.json`, `tasks/transformer_results.json`), with the predictions of the outlet prior, the TF-IDF classifiers (and, for wire attribution, the character n-gram classifier) and the fine-tuned models, and this datasheet. The temporal language model's and the median-year baseline's predictions are not released. Rows excluded as bot-defence decoys or fabricated keep their metadata and exclusion reason but not their text (`text_withheld`).

**Does the dataset have a DOI?**

Not yet. Each version is identified by its version number and the Hugging Face commit that holds it.

**When will the dataset be distributed?**

Version 1.0 has been public since December 2026.

**Will the dataset be distributed under a copyright or other intellectual property licence, or under terms of use?**

Yes. The metadata, date evidence, provenance, exclusion labels, task files, topics, runs, grades and documentation are under CC BY-NC-SA 4.0, and the code under MIT. The stories' text remains its publishers' copyright: it is redistributed for non-commercial research and text-and-data mining, with removal on request through the takedown contact. Users must not republish the text as news or use it commercially.

**Have any third parties imposed restrictions on the data?**

The stories remain their publishers' copyright, and captures are subject to the Internet Archive's terms.

**Do any export controls or other regulatory restrictions apply?**

The Digital Personal Data Protection Act 2023 governs personal data in the collection. The sources do not address export controls.

## Maintenance

**Who will support, host and maintain the dataset?**

The authors. The data is hosted on Hugging Face (https://huggingface.co/datasets/ShuvBan/tareekh) and the code on GitHub (https://github.com/Shuvam-Banerji-Seal/tareekh).

**How can the owner or curator be contacted?**

Through the GitHub repository's issue tracker. Takedown requests: {takedown_contact}.

**Is there an erratum?**

Not yet. A correction is made as a provenance record and appears in a later release. Errata are announced in the GitHub repository's release notes and the dataset card.

**Will the dataset be updated?**

Yes. Each release's `manifest.json` records the commits of the code that built it. Because every repair is a provenance record, a later release corrects a story without silently changing what an earlier experiment saw. The authors plan to extend the judged pool and the topics, and to bring the Indian-language press into the same verified form.

**Are there limits on the retention of data about people?**

The sources set no fixed retention period. A story is removed on request through the takedown channel, and the removal is recorded in the provenance table like any other change.

**Will older versions continue to be supported?**

What changed between releases can be audited from the provenance table. Earlier versions stay available as earlier commits of the Hugging Face repository. The older state described in `paper/docs/datasheet.md` predates many of the repairs and exclusions described here, and its counts are not comparable with this release's.

**Is there a mechanism for others to extend, augment or correct the dataset?**

Yes: corrections are reported as GitHub issues, and accepted ones enter the next version as provenance records, like any other repair.
