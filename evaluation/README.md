# E3SM Assist evaluation contract

This independent pytest suite checks the response contract without live LLM or
web requests. For the broader quality baseline, see:

1. [Synthetic questions](docs/1-synthetic-questions.md) and [review log](docs/2-synthetic-questions-agent-assisted-human-review.md)
2. [Expert questions](docs/1-expert-questions.md) and [pilot review log](docs/2-expert-questions-agent-assisted-human-review.md)
3. [Scoring guide](docs/3-scoring.md)
4. [Running and comparing experiments](docs/4-running-experiments.md)

Read the [retrieval baselines v0.1.0](reports/retrieval-baselines-0.1.0.md)
for findings and verification instructions. Download the [results, checksums,
and licenses](https://github.com/E3SM-Project/e3sm-ai-platform/releases/tag/eval-v0.1.0).
Use the
[benchmark report template](reports/TEMPLATE.md) to summarize a new experiment.

## Run the suite

From the repository root, run `make evaluation-test`. This is also the CI
command. It uses `curl`, `shasum`, and `tar` to download and verify the pinned
[v0.1.0 runtime archive][release] on each run. GitHub access is required.
The [publication record][publication] lists the archive checksum and reviewed
snapshot hash.
The backend adapter uses the staged corpus, lexical retrieval, and deterministic
answers, without reading `backend/.env` or falling back to the bundled corpus.

To run pytest with a different adapter, set `E3SM_ASSIST_EVALUATOR` and use
`uv run --all-packages pytest evaluation`. Without an adapter, the tests skip.
The previous `e3sm_ai_platform.evaluation:evaluate` adapter still serves the
bundled corpus, whose IDs no longer match these fixtures. Use `make evaluation-test`
for the release-backed suite.

For lint and type checks, run `make evaluation-lint` and `make evaluation-typecheck`.

Replace `E3SM_COMPASS_EVALUATOR` with `E3SM_ASSIST_EVALUATOR` in existing scripts.

## Adapter contract

Pytest imports the adapter once per session and calls it for each fixture
question. The adapter must be synchronous: `evaluate(question: str) ->
Mapping[str, object]`. Return a mapping with these fields:

```python
{
    "answer": "...",
    "route": "curated",
    "retrieved_evidence": [{"source_id": "E3SM.docs.user-guide.index.md", "text": "..."}],
    "citations": [{"source_id": "E3SM.docs.user-guide.index.md", "provenance": "..."}],
    "insufficient_evidence": False,
}
```

- `route` must be `curated`, `web`, `future_operational`, or `insufficient_evidence`.
- `retrieved_evidence` must be a flat list of records with `source_id`. Each
  citation must include `source_id` and `provenance`.
- For curated cases, retrieved evidence must include the source IDs expected by
  [the fixtures](fixtures/e3sm_questions.json). Translate backend IDs if needed.
- For unsupported cases, use the `insufficient_evidence` route, set the boolean
  `insufficient_evidence` to `True`, return no retrieved evidence, and state in
  the answer that evidence is insufficient.

The built-in release adapter (`e3sm_ai_platform.evaluation:evaluate_curated`)
uses the backend query service and requires `EVALUATION_CORPUS_PATH` to point
at the staged JSON. An HTTP adapter can call `POST /query` and normalize the
response; keep HTTP details out of the tests.

[release]: https://github.com/E3SM-Project/e3sm-ai-platform/releases/tag/corpus-v0.1.0
[publication]: https://github.com/E3SM-Project/e3sm-ai-platform/issues/44#issuecomment-7390447789
