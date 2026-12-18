# Running and comparing experiments

Run benchmarks from the command line. Save the results as JSON so a viewer can
compare them without rerunning the benchmark. The [scoring guide](3-scoring.md)
defines the metrics.

## Choose what to compare

| Question | Change | Keep fixed |
| --- | --- | --- |
| Which search mode finds the right evidence? | Compare lexical, semantic, and hybrid retrieval. | Use the same synthetic questions, corpus snapshot, chunking, and deterministic generator. |
| Does retrieval improve the answer? | Compare the best retrieval mode with a model-only run that receives no retrieved excerpts. | Use the same expert questions, LLM, and comparable answer instructions. The model-only run bypasses the production evidence gate; it is not a run forced to refuse. |
| Which LLM gives better answers? | Change the answer model. | Use the same expert questions, prompt, and retrieved excerpts. |

From the repository root, use a local build or run `make corpus-fetch VERSION=<version>`
and use the extracted directory in the printed command. Fetching requires network
access; the default lexical benchmark runs offline once dependencies are installed.

Run the [#42] retrieval comparison against either build:

```bash
make corpus-coverage CORPUS_BUILD=<build> COVERAGE_MODE=all \
  COVERAGE_OUTPUT=corpus/local/retrieval-baselines.json
```

`COVERAGE_MODE` defaults to `lexical`; use `semantic` or `hybrid` for an
individual run. Dense modes may download an embedding model. Set
`COVERAGE_EMBEDDING_MODEL` to use a local model directory instead. Record the
exact model revision for comparisons you intend to reproduce.

The command reports indexing and question progress on stderr. It writes the
JSON report only after all selected runs finish; an error stops the benchmark.
Choose a different output path for reruns; a successful run replaces that file.

Use the held-out expert benchmark in [#38] for model and model-only comparisons.
Mark retrieval, citation, and cited-groundedness scores as not applicable for
model-only runs, not zero.

## Save the benchmark report

- Keep one JSON report per benchmark under `corpus/local/`. Record the shared
  question-set and corpus hashes where applicable.
- Give each configuration its own run entry. Record its ID, code revision,
  retrieval mode, search and answer limits, reranker, model, and aggregate
  scores. A rerun gets a new ID even if the settings are unchanged. For judged
  runs, also record the judge model and rubric version.
- Save results by question ID: response or refusal, scores, ranked excerpts,
  and citations. Cutoffs in `recall_at` and `mrr_at` are JSON keys `"4"` and `"8"`.

## Review what changed

Match baseline and candidate results by question ID. Check that the inputs
match except for the intended change. Review individual regressions as well
as aggregate gains, and flag missing cases separately from scored failures.

[#46] will pilot Phoenix with two saved runs. Keep JSON as the source of truth:

- **Benchmark overview:** show each run's settings and saved aggregate scores
  without recalculating them.
- **Question comparison:** filter for regressions and show both answers,
  scores, ranked excerpts, and citations next to the expected sources or expert
  rubric. Record why each case failed and group similar failures to choose the
  next experiment. Keep unavailable scores distinct from zero.

If Phoenix cannot provide both views with a small adapter, build a simple local
viewer. CSV export for spreadsheet review is optional.

## Write and publish the findings

1. Copy [the template](../reports/TEMPLATE.md) to
   `evaluation/reports/<benchmark>-<version>.md`. Follow its authoring comments,
   then remove them. Check each number against the saved JSON before rounding.
2. Commit the Markdown report only. Keep generated files under `corpus/local/`.
   Review answers and excerpts for sensitive data and confirm
   [redistribution rights](../../docs/corpus/review.md#3-licenses) before sharing.
3. For an approved release, attach identical copies of the report and results as
   `e3sm-assist-<benchmark>-<version>.md` and `.json`, each with a `.sha256`
   file naming the published asset. Include required licenses and notices.
4. Tag the scorer revision as `eval-v<version>` independently of the corpus
   version. Verify downloaded checksums before linking the release. Publish
   corrections under a new version rather than replacing existing results.

[#38]: https://github.com/E3SM-Project/e3sm-ai-platform/issues/38
[#42]: https://github.com/E3SM-Project/e3sm-ai-platform/issues/42
[#46]: https://github.com/E3SM-Project/e3sm-ai-platform/issues/46
