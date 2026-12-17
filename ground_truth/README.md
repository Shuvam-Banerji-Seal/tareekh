# TAREEKH ground truth and annotations

Every gold label and every assessor judgment of the TAREEKH benchmarks, as JSON Lines
(one object per line; the dataset card declares each table so that the Hugging Face
viewer shows it) and, for retrieval, in TREC formats. Written by
`pipeline/export_ground_truth.py`; `SHA256SUMS` checks every file. Story ids are the
release's `article_id`: join them to the `corpus` view of `tareekh-v1.0.sqlite` for text.

The qrels and every assessor round below are made by language models (silver). `human/`
holds what five annotators answered on samples of the qrels, the stories and the wire labels,
with an AI assistant's help (see Human annotations).

## Temporal ad hoc retrieval (56 topics)

- `retrieval/topics.jsonl`: every topic field: title, description in both forms (dates
  removed, dates stated), narrative, event start and end dates, subject area, the reference
  source the dates were checked against. TREC forms: `topics.dates_removed.txt` (what
  systems read) and `topics.dates_stated.txt` (what the grades follow).
- `retrieval/qrels.jsonl` and `qrels.txt`: the 6,044 graded pairs behind the paper's results:
  1,732 relevant (2), 1,446 partly relevant (1), 2,866 not relevant (0).
- `retrieval/judged_pairs.jsonl` (Hugging Face only): each pair with its topic, the story's
  outlet, date, title and first 80 words, whether it ran inside the event's window, the
  qrels grade and the Haiku rationale, and every other assessor's grade.
- `retrieval/judgments/claude-haiku-5-5/`: every Claude Haiku 5.5 round, one file each:
  `main` (6,044, the qrels), `repeat` (548, a second assessor on a stratified
  sample), `blind`, `blind_repeat` and `dated` (that sample twice without the date and once with
  it), `predate` (81 early stories regraded with the date shown).
- `retrieval/judgments/deepseek-v4.1-flash/round01.jsonl` ... `round10.jsonl`: 10 independent rounds by DeepSeek V4.1 Flash (through TokenRouter), each grading the pooled pairs (a few failed batches left 10 to 20 pairs ungraded in some rounds) under the same guidelines, topic text and story openings as the Haiku round, the date withheld, the stories reshuffled and the answers sampled (temperature 0.7) per round; `majority.jsonl` holds the plurality grade of the rounds with the vote counts (a tie goes to the lower of the tied grades); `raw/` holds every request (the prompt as sent) and the model's raw reply, round by round (Hugging Face only). Made after the v1.0 database file (`paper/scripts/e24_assess_open.py`); not in its tables.
- `retrieval/runs/*.run.gz`: the 13 runs the paper reports (TREC run format, 1,000 per
  topic). Score one with `python pipeline/evaluate_retrieval.py retrieval/qrels.txt RUN`.

How the pairs were judged: the top 30 stories of each run were pooled; an assessor saw the
judging guidelines (`docs/judging_guidelines.md` on GitHub), the topic, and each story's
outlet, title and opening, not its publication date, and graded it 0-2 against the narrative.

## Document dating

`dating/<split>.jsonl`: `article_id`, gold `year`, `outlet`. Train 29,000, dev 2,900,
test 5,800; `within_<outlet>` are single-outlet test sets. Gold years come only from a
URL date or a sitemap filing, never from the text.

## Wire attribution

`wire/<split>.jsonl`: `article_id`, `label` (AFP, ANI, AP, IANS, PTI, Reuters, staff), `outlet`, `year`. Train
22,777, dev 1,750, test 3,500. Labels come from typed bylines.

## Human annotations (`human/`)

Five annotators, named here only as `ann1` to `ann5`, each filled a CSV sheet (the instructions
and guidelines they had: `human/INSTRUCTIONS.txt`); the sheets came back on 17 December 2026.
One row per answer; `role` is `first` for the item's own annotator and `second` for the blind
second opinion that every third item received; `notes` are the annotators' own.

- `human/relevance.jsonl`: 448 grades (0-2, against the narrative, with `unsure`) of the
  336 qrels pairs of a sample stratified by event window and model grade (`stratum`:
  `inside` the window; `outside_relevant` or `outside_not_relevant` by the qrels grade).
- `human/audit.jsonl`: 528 checks of 396 stories, 33 from each route x era stratum
  (`route`, `era`), against their pages: a single story (`is_story`), the headline
  (`title_ok`), the complete text (`body_ok`: y, partial, n) and the publication date
  (`date_ok`); `judged_record_sha1` fingerprints the record shown.
- `human/byline.jsonl`: 266 checks of 200 wire-task test stories spread over the
  labels: is the `label` right (`label_correct`), and if not, who wrote it (`true_source`).

**How they were made.** The instructions asked annotators not to use AI tools. Afterwards
they reported that they had used an AI assistant to understand the stories and had decided
each answer themselves. Where two annotators answered the same item they agree on 111 of
112 grades, 127 of 132 body checks and 66 of 66 label checks, and 33 notes recur
word for word across annotators, so the assistant likely shaped many answers. Read these as
AI-assisted human checks, not independent human judgments.
