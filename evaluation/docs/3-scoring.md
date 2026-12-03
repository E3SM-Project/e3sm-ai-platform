# Scoring guide

1. **Did we retrieve the right evidence?** Measure whether the required sources
   appeared near the top of the search results.
2. **Did the answer stay grounded?** Check which sources it cited and whether
   those sources actually support its claims.
3. **Did it answer correctly and completely?** Check whether the answer covers
   the required steps, caveats, and version constraints.

**Product guardrails:** Does the assistant answer when it should and decline
when it should? How long does it take, and what does it cost?

**Baseline ([#42]):** Compare lexical, semantic, and hybrid retrieval with the
same questions, corpus snapshot, chunking, and deterministic generator.
`make corpus-coverage` reports retrieval and citation scores, false refusals,
false answers, and query latency.

**Finalists ([#38]):** Judge claim-level groundedness and answer correctness
and completeness. Report cost only for paid-model runs. The separate
[response-contract suite](../README.md) checks API behavior, not answer quality.

## Question set

[`corpus/questions.json`](../../corpus/questions.json) contains 80 answerable
questions (`should_refuse: false`) and 20 questions the assistant should refuse
(`should_refuse: true`). See [how the questions were built](1-synthetic-questions.md).

- `expected_documents` lists required sources. They count toward retrieval and
  citation recall.
- `optional_documents` lists other acceptable sources. They count toward cited
  precision, but omitting them does not lower recall or MRR.

Unless noted, compute each score per question and average across eligible
questions.

## 1. Did we retrieve the right evidence?

Score answerable questions only. Neither metric needs an LLM judge.

| Metric | How to score it |
| --- | --- |
| **Recall@k** | Divide the number of distinct required documents found in the top `k` by the number required. If 2 of 3 are in the top 8, Recall@8 is 0.67. |
| **MRR@k** (mean reciprocal rank) | For each question, divide 1 by the rank of the first required document. A first match at rank 4 scores 0.25. No match in the top `k` scores 0. Average these scores across questions. |

Report both metrics at `k = 4` and `k = 8`. These are cutoffs on the **raw ranked
chunks**, not the evidence accepted for the answer. Take the top `k` before
counting documents. Repeated chunks from one document count once for recall,
but still occupy their original positions for rank. Empty results score zero.

Also report pooled top-8 coverage (for example, 17 of 81 required document
matches across all questions) for comparison with [#21]. This is not the
average per-question Recall@8.

## 2. Did the answer stay grounded?

| Metric | How to score it | LLM judge? |
| --- | --- | --- |
| **Cited recall** | Of the required documents, what share did the response cite? No citations scores 0. | No |
| **Cited precision** | Of the distinct documents cited, what share were required or optional? If none were cited, mark precision unavailable and report the number of answerable questions with no citations. | No |
| **Groundedness** | Of the factual claims in an answer, what share are supported by the cited excerpts? Do not use uncited search results to give credit. | Yes, finalists only |

Score citation overlap on answerable questions using the citations actually
returned. It tells you whether the assistant cited the labeled sources, not
whether those sources support its claims. Judge groundedness on answers with
factual claims, not on refusals; a factual claim without cited support does
not get credit.

## 3. Did it answer correctly and completely?

**Answer correctness and completeness:** On finalist runs, use an LLM judge
with an expert reference or rubric. Judge answers to answerable questions,
not refusals. An answer can be fully supported by its citations and still
leave out a required step. Before using judge scores to select a winner, check
agreement with expert ratings on held-out examples.

## Product guardrails

Report these separately from answer quality. None needs an LLM judge.

| Metric | How to score it |
| --- | --- |
| **False refusal rate** | Among answerable questions, how often was `insufficient_evidence` true? |
| **False answer rate** | Among should-refuse questions, how often was `insufficient_evidence` false? |
| **Latency** | Report p50 (median) and nearest-rank p95 query time in seconds across both sets. Exclude setup and judging time. |
| **Cost** | When using a paid model, multiply input and output tokens by their respective rates across both sets. Report missing usage as unavailable and keep judge spend separate from answer generation spend. |

## Compare runs

1. Keep the question set and corpus snapshot fixed; rerun the baseline if
   either changes. Change one setting per run.
2. Look for clear gains in recall or MRR without worse refusal rates. Inspect
   the failures: a one- or two-question difference is not enough on its own.
   Confirm finalists on the expert questions in [#38] before changing defaults.
3. Follow the [experiments guide](4-running-experiments.md) to save results and
   review failures.

## Baseline results

Runs used the full [`corpus-v0.1.0` release][release], the same 100 synthetic
questions, and code revision `8033b92`. Dense modes used
[`BAAI/bge-small-en-v1.5` at `5c38ec7`][model]; latency was measured on an Apple
M2. Full results are in the local `corpus/local/benchmarks/issue-42.json` report.

| Run | Retrieval | Recall@4 | Recall@8 | MRR@8 | Cited recall | False refusals | False answers | Latency p50 / p95 (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B1 | Lexical (default) | 0.567 | 0.652 | 0.484 | 0.567 | 6/80 | 18/20 | 1.244 / 1.795 |
| B2 | Semantic | 0.665 | 0.758 | 0.637 | 0.615 | 6/80 | 17/20 | 1.687 / 2.566 |
| B3 | Hybrid | 0.685 | 0.765 | 0.617 | 0.654 | 6/80 | 18/20 | 1.567 / 2.823 |

Hybrid had the highest mean Recall@8; semantic ranked the first required source
highest and found the most required documents in total (78/109 vs. 76/109 for
hybrid and 65/109 for lexical). Leave defaults unchanged: all modes answered at
least 17 of the 20 questions they should have refused.

### Lexical failure review

- **34/80 answerable questions** missed at least one required document in the
  top 8. Compare misses across modes to see which a semantic or hybrid mode
  recovers without hurting other cases.
- **5/80 answerable questions** found all required documents in the top 8 but
  did not cite them all. Check evidence acceptance and the four-chunk answer
  limit separately from retrieval.
- **18/20 should-refuse questions** got an answer. Inspect which related but
  insufficient excerpts passed evidence acceptance, then test stricter gates
  against both false answer and false refusal rates.

[#21]: https://github.com/E3SM-Project/e3sm-ai-platform/issues/21
[#38]: https://github.com/E3SM-Project/e3sm-ai-platform/issues/38
[#42]: https://github.com/E3SM-Project/e3sm-ai-platform/issues/42
[release]: https://github.com/E3SM-Project/e3sm-ai-platform/releases/tag/corpus-v0.1.0
[model]: https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a
