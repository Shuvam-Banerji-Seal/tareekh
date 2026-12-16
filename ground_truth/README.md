# TAREEKH ground truth

Plain-text copies of the benchmarks' gold labels and relevance judgments, written by
`pipeline/export_ground_truth.py` from `tareekh-v1.0.sqlite` (the same rows are in its
`retrieval_*`, `dating_examples` and `wire_examples` tables). Story ids are the
release's `article_id`; join them to `corpus` for text. `SHA256SUMS` checks every file.

## Temporal ad hoc retrieval

- `retrieval/qrels.txt`: TREC qrels, `topic 0 article_id grade`, 6,044 judged
  pairs over 56 topics; grade 2 relevant (1,732), 1 partly relevant
  (1,446), 0 not relevant (2,866).
- `retrieval/topics.dates_removed.txt`: the topics as systems read them (the date
  expressions removed); `retrieval/topics.dates_stated.txt`: as written, the form the
  grades follow. `retrieval/topics.jsonl`: every field, including each event's start and
  end dates, subject area and the reference source its dates were checked against.
- `retrieval/judgments.jsonl`: every assessor judgment with its rationale: `main` (the
  6,044 grades behind the qrels), `repeat` (548 pairs regraded by a second
  assessor; agreement and Cohen's kappa in the dataset card), `blind`, `blind_repeat`
  and `dated` (the same sample graded twice without each story's date and once with
  it), and `predate` (81 early stories regraded with the date shown).
- `retrieval/runs/*.run.gz`: the 13 runs the paper reports, 1,000 stories per topic
  (`nd_` = dates removed, `td_` and `dense_minilm` = dates stated; `_prior` runs read
  the event's dates and are oracles).

How the pairs were judged: the top 30 stories of each run were pooled, and each pair was
graded 0-2 against the topic's narrative by a Claude Haiku 5.5 assessor shown the topic
and the story's outlet, title and opening, not its date. These are model grades
(silver); a human sample is being graded. Score a run as the paper does with
`python pipeline/evaluate_retrieval.py retrieval/qrels.txt your.run` (nDCG@10 with
grades as gains; it also reports how much of the top ten is judged, which new systems
should report since the pool comes from these runs).

## Document dating

`dating/<split>.tsv`: `article_id`, `year` (gold), `outlet`. Train 29,000, dev
2,900, test 5,800; `within_<outlet>` files are single-outlet test sets.
The gold year comes only from a URL date or a sitemap filing, never from the text.

## Wire attribution

`wire/<split>.tsv`: `article_id`, `label` (AFP, ANI, AP, IANS, PTI, Reuters, staff), `outlet`, `year`. Train
22,777, dev 1,750, test 3,500. Labels come from typed bylines; the masked text
the models read is `wire_examples.masked_text` in the database.
