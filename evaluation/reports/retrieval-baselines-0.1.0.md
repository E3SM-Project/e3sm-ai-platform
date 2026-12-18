# E3SM Assist — Retrieval baselines v0.1.0

## 1. Executive summary

- **Keep lexical retrieval as the default for now.** All three modes answered
  the same 17 questions that should have been refused, out of 20 tested.
- Hybrid found the largest average share of required sources per question and
  cited the largest share. Semantic ranked the first required source highest.
- Lexical was fastest. Hybrid added about one second to the 95th-percentile
  query time on the test machine.
- Test when to refuse before choosing a new retrieval mode. Finding more
  relevant documents does not establish that an answer is correct.

## 2. Experimental setup

We changed how E3SM Assist searched the documentation and kept answer generation
fixed. Each mode answered the same questions against the same full corpus.

| Parameter | Value |
| --- | --- |
| Inputs | [Corpus v0.1.0][corpus]; [100 synthetic questions][questions]: 80 answerable, 20 to refuse |
| Retrieval | B1 lexical, B2 semantic, B3 hybrid (equal weights); no reranker |
| Chunking | Split at sentence boundaries, targeting 90 words with up to 15 words of overlap |
| Search and answer | Rank eight chunks; use up to four for deterministic generation, without an LLM |
| Minimum thresholds | Lexical coverage 0.18, lexical score 0.11, semantic score 0.70 |
| Semantic and hybrid model | [BAAI/bge-small-en-v1.5 at 5c38ec7][model] |
| Environment | Apple M2; [scorer revision 8033b92][scorer] with its locked dependencies |

## 3. Evaluation results

↑ Higher is better. ↓ Lower is better. **Bold** marks the best observed value,
not statistical significance. See the [scoring guide][scoring] for definitions.

### 3.1 Retrieval quality

*Did the assistant retrieve the right evidence?*

| Metric (80 answerable questions) | Lexical | Semantic | Hybrid |
| --- | ---: | ---: | ---: |
| Recall@4 ↑ | 0.567 | 0.665 | **0.685** |
| Recall@8 ↑ | 0.652 | 0.758 | **0.765** |
| MRR@4 ↑ | 0.469 | **0.621** | 0.606 |
| MRR@8 ↑ | 0.484 | **0.637** | 0.617 |
| Pooled top-8 coverage ↑ | 65/109 | **78/109** | 76/109 |

**Takeaway:** Hybrid led when each question counted equally. Semantic found
more required sources when each question–document pair counted equally. It also
placed the first required source closer to the top on average.

### 3.2 Citation quality and groundedness

*Did the assistant cite the right sources, and do the excerpts support its claims?*

| Metric (answerable questions) | Lexical | Semantic | Hybrid |
| --- | ---: | ---: | ---: |
| Citation recall ↑ | 0.567 | 0.615 | **0.654** |
| Citation precision ↑ | 0.336 | 0.407 | **0.443** |
| Questions without citations ↓ | 6/80 | 6/80 | 6/80 |

**Takeaway:** Hybrid cited the largest share of required sources, but fewer
than half of its cited documents per answer matched required or optional sources
on average. Precision excludes the six uncited responses per mode. We did not
judge whether individual claims were supported by the cited text.

### 3.3 Answer quality

*Did the assistant answer correctly and completely?*

Not measured. The [expert evaluation planned in #38][expert] needs reference
answers or rubrics to check scientific accuracy, missing steps, and caveats.

### 3.4 Refusal behavior

*Did the assistant answer when it should and refuse when it should?*

| Metric | Lexical | Semantic | Hybrid |
| --- | ---: | ---: | ---: |
| False refusal rate ↓ | 7.5% (6/80) | 7.5% (6/80) | 7.5% (6/80) |
| False answer rate ↓ | 90% (18/20) | **85% (17/20)** | 90% (18/20) |

**Takeaway:** Semantic avoided just one more unsupported answer than either
alternative. No mode reliably declined questions the corpus could not answer.

### 3.5 Performance and cost

*How quickly and efficiently did the assistant respond?*

| Query time (100 questions) | Lexical | Semantic | Hybrid |
| --- | ---: | ---: | ---: |
| Median (s) ↓ | **1.244** | 1.687 | 1.567 |
| 95th percentile (s) ↓ | **1.795** | 2.566 | 2.823 |

**Takeaway:** Lexical was fastest at both percentiles. Times include retrieval
and answer generation, not indexing or scoring. Paid inference cost was not
applicable; the benchmark used no paid models.

## 4. Failure analysis

- **Retrieval:** Lexical missed at least one required source in the top eight
  for 34/80 questions. Hybrid recovered all required sources for nine of those,
  including `syn-running-clone-case-newuser`, but lost full coverage on one
  question where lexical had it.
- **Citations:** On another 5/80 questions, lexical found all required sources
  but did not cite them all. Two were refusals. For example, all modes refused
  `syn-running-case-setup-files-newuser` despite finding the required evidence
  in the top four.
- **Refusals:** Lexical answered 18/20 questions marked for refusal. One shared
  failure, `syn-refuse-v3lr-sypd-researcher`, is a case to inspect for evidence
  that mentions the topic without answering the question.

## 5. Limitations

- Synthetic questions may not reflect the mix of tasks scientists bring to the assistant.
- Deterministic answers do not predict the quality of an LLM's generated claims.
- One question changes the false answer rate by five percentage points. We did
  not test statistical significance.
- These latency results describe one machine, not concurrent production traffic.

## 6. Recommendations and next experiments

1. Inspect the shared false answers. Test stricter evidence requirements and
   track whether they also cause more refusals on answerable questions.
2. Compare the sources gained and lost by hybrid before changing retrieval weights.
3. For missed citations, check which chunks were accepted and which were cut
   by the four-chunk answer limit before changing either setting.
4. Reconsider the default only after expert evaluation confirms better answers
   without worse refusal behavior or unacceptable latency.

## 7. Reproducibility and artifacts

Download the full archive and its `.sha256` file from the [corpus release][corpus].
In a clean checkout of [8033b92][scorer], put both under `corpus/local/` and
set `MODEL_DIR` to the absolute path of the [pinned model snapshot][model].
The later `make corpus-fetch` helper was not available at this revision.

```bash
(cd corpus/local && shasum -a 256 -c e3sm-docs-corpus-0.1.0.tar.gz.sha256) &&
tar -xzf corpus/local/e3sm-docs-corpus-0.1.0.tar.gz -C corpus/local
make corpus-coverage CORPUS_BUILD=corpus/local/e3sm-corpus-0.1.0 \
  COVERAGE_MODE=all COVERAGE_EMBEDDING_MODEL="${MODEL_DIR:?Set MODEL_DIR}" \
  COVERAGE_OUTPUT=corpus/local/retrieval-baselines-rerun.json
```

Check input SHA-256 values with `shasum -a 256`:

- `corpus/local/e3sm-corpus-0.1.0/captured/snapshot.json`: `fa6a9a2d514aeda9f60306ba46024354eb2d69a23b9006cd8a299b53f7d9d626`
- `corpus/questions.json`: `01f258b16c1c827aa86ea84e936a26b5251fb619eda2a9280d136769abbe60ff`

Download the [original results (schema 2 JSON)][results] and [SHA-256 checksum][checksum]
from [eval-v0.1.0][release]. Keep the accompanying licenses and notices with the
results. With the JSON and checksum in the same directory, run
`shasum -a 256 -c e3sm-assist-retrieval-baselines-0.1.0.json.sha256`.
Compare reruns by question ID, not file hash: run IDs and timings change.

[release]: https://github.com/E3SM-Project/e3sm-ai-platform/releases/tag/eval-v0.1.0
[results]: https://github.com/E3SM-Project/e3sm-ai-platform/releases/download/eval-v0.1.0/e3sm-assist-retrieval-baselines-0.1.0.json
[checksum]: https://github.com/E3SM-Project/e3sm-ai-platform/releases/download/eval-v0.1.0/e3sm-assist-retrieval-baselines-0.1.0.json.sha256
[corpus]: https://github.com/E3SM-Project/e3sm-ai-platform/releases/tag/corpus-v0.1.0
[questions]: https://github.com/E3SM-Project/e3sm-ai-platform/blob/8033b9281aa4cd81c82623b20fb795a195baebef/corpus/questions.json
[model]: https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a
[scorer]: https://github.com/E3SM-Project/e3sm-ai-platform/commit/8033b9281aa4cd81c82623b20fb795a195baebef
[scoring]: https://github.com/E3SM-Project/e3sm-ai-platform/blob/4f83265dfd11cd6cc9281f07dcd46680576c0923/evaluation/docs/3-scoring.md
[expert]: https://github.com/E3SM-Project/e3sm-ai-platform/issues/38
