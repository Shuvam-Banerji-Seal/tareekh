> These are the guidelines as the assessors received them, when the collection was still called INDB; paths name the working repository. The Haiku and DeepSeek assessors read their grading section (`data/ecir/tasks/retrieval/assess/guidelines.v2.md` in the working repository; stored in the release file's `artefacts`).

# Judging guidelines: INDB temporal retrieval task

These guidelines are part of the released resource. They are written for human
assessors and are given verbatim to any model used to pre-grade, so that a human
grade and a model grade answer the same question.

## 1. Temporal ad hoc retrieval

Each topic has a **title** (the query), a **description** (the information need
in one sentence), a **narrative** (what is and is not relevant) and the event's
**dates**. You see one story at a time: its title, outlet and opening text,
and its publication date unless the procedure withholds it.

Grade the story against the **narrative**, not the title words. Where a
topic's narrative says how to grade a case (a passing mention, a story that
gives the event as background, a later follow-up), the narrative overrides the
general rules below.

| Grade | Meaning |
|---|---|
| **2 — relevant** | The story reports on, analyses, or directly follows up the event the topic describes (including its immediate causes and consequences). A reader looking for coverage of this event would want it. |
| **1 — partly relevant** | The story is about something else but refers to the event in a way that carries information about it (a paragraph of background, a retrospective mention with facts), or covers a closely tied side event. |
| **0 — not relevant** | The story is about a different event that shares the topic's words (an earlier or later flood, a different election, another year's budget), mentions the event only in passing without information (unless the narrative grades such a mention 1), or is not a news story at all. |

Rules that settle common cases:

- **Same words, different event: grade 0.** "Mumbai floods" for the July 2005
  deluge does not cover the 2017 floods, a 2009 film about the floods, or a court
  hearing years later that only names them, unless the narrative says
  follow-ups of that kind count.
- **Anniversaries and retrospectives: grade 1** if they carry facts about the
  event, 0 if they only name it.
- **Where the publication date is shown, use it as evidence, not as a rule.**
  A story published outside the event window can still be relevant (a
  follow-up inquiry report); one inside the window can be irrelevant.
- **Do not grade the writing.** A short wire brief that reports the event is 2.
- If the story text is cut off, grade on what is shown; mark it **unsure** only
  if the shown text cannot decide between two grades.

## 2. Procedure

- Assessors see a topic's pooled stories in random order, with no system names
  or ranks.
- In this release every pooled pair is graded by a Claude Haiku 5.5 assessor,
  a subagent given section 1 verbatim, a topic's stories and a prompt that
  states how to write the grades (`paper/scripts/e18_assess.py`). The story's
  publication date is withheld, so that grades rest on what the story says
  and cannot favour the runs that use dates; a date printed in the text stays
  visible. Every batch's stories, prompt and output are released under
  `data/ecir/tasks/retrieval/assess/`, with a manifest.
- **First round** (30 October 2026; pool 20 deep over 12 runs): one assessor
  per topic. The prompts of topics T01-T41 told the assessor that a story that
  only names the event is not relevant, which contradicts the narratives that
  grade a passing mention as partly relevant; from T42
  on, the prompt said that the narrative decides, and T37 was graded again
  under it. Four stories that their topics' assessors skipped were graded by a
  separate batch (C01). Section 1 as given then listed the publication date
  among what the assessor sees, above a note that it is withheld.
- **Second round** (after the date and text passes of 30 October 2026; pool
  30 deep over 13 runs): 17 more of those topics (18 with T37) were graded again,
  whole, and the stories new to the pool of every other topic were graded,
  one assessor per topic, all under section 1 as it now reads and a prompt
  that lets the narrative decide. A later grade replaces an earlier one; the
  earlier outputs are kept. One more batch (F1) graded the three stories an
  assessor skipped and the pairs the pool gained when The Hindu's slideshow
  pages were excluded from the collection.
- **Third round** (1 November 2026): the first-round grades still standing for
  the other 23 of T01-T41, whose prompts carried the same line ("or a story that
  only names the event", or "a film or court case that only names the event"),
  were graded again (1,671 pairs, one batch per topic, `<topic>-3`) under the
  same section 1 and prompt as the second round. Every grade of T01-T41 now
  comes from a prompt that lets the narrative decide.
- **Consistency.** A second assessor grades a stratified sample of each topic's
  first-round pool again (up to five stories inside and five outside the event
  window), and the agreement (Cohen's kappa) is reported.
- **What withholding the date costs.** The same sample is graded in identical
  batches once with each story's publication date shown (D01-D10) and twice
  without it (B01-B10, BR01-BR10), the batches differing only in the date
  line and the sentence about it. The share of grades that the date changes,
  inside and outside the window, is reported against the share that changes
  between the two runs without it, with an interval over topics.
- **Where blind grading is most at risk.** Every pair graded 1 or 2 whose story ran
  more than a year before its event is graded again with the date shown
  (P01-P03); the share of grades that fall, and how much correcting them would
  move each run, are reported. The released grades stay the blind ones.
- **Validity.** The authors grade a sample of 336 pairs, blind to the model's
  grades but not to the date, two per topic in
  each of three strata (inside the window; outside it and graded relevant or
  partly relevant by the model; outside it and graded not relevant), with the
  story's date shown and no model grade (`paper/scripts/e12_author_sample.py`).
  The middle stratum is over-sampled because a story of another year's event
  that shares the topic's words is where a grade made without the date is most
  likely wrong. The agreement between the model and the authors is reported
  per stratum with the results.
