# Corpus follow-up review for @rajeeja

This is the original review checklist for [PR #34](https://github.com/E3SM-Project/e3sm-ai-platform/pull/34), adapted so you can run it after merge. It takes about 45 minutes, mostly build time. No GitHub approval or commit to the PR branch is needed. The expanded synthetic questions are reviewed separately in [PR #41](https://github.com/E3SM-Project/e3sm-ai-platform/pull/41).

## 1. Rebuild and check (about 15 minutes)

From the repository root, with no uncommitted changes you need to keep on this checkout:

```bash
gh pr checkout 34 --detach
uv sync --all-packages
export GITHUB_TOKEN=$(gh auth token)  # optional; avoids GitHub API rate limits
make corpus-curate                   # replaces any existing default local build
make corpus-validate                 # must finish without errors
make corpus-coverage
jq -r .snapshot_sha256 corpus/local/corpus/captured/review.json
```

- [ ] Compare the hash to the [author's snapshot](7-pr-review.md#review-record):
  `fa6a9a2d514aeda9f60306ba46024354eb2d69a23b9006cd8a299b53f7d9d626`.
  If it differs, stop and report the mismatch and the commit you tested.
- [ ] Record the coverage totals. The baseline is 17 of 81 expected pairs in the
  top 8 and 10 of 18 questions citing an expected document. These are retrieval
  diagnostics, not pass/fail thresholds.

## 2. Check sources and selection (about 20 minutes)

```bash
# Captured documents per source
jq -r '.documents | map(select(.captured)) | group_by(.source_id)[] | [.[0].source_id, length] | @tsv' corpus/local/corpus/acquisition.json

# Files selected for one source (replace cime)
jq -r --arg source cime '.documents[] | select(.source_id == $source) | .path' corpus/local/corpus/acquisition.json
```

- [ ] In [`corpus/sources.json`](../../../corpus/sources.json), check that the
  repositories are authoritative, their pinned versions make sense, and their
  include/exclude patterns select the right files.
- [ ] Spot-check whether the expected documents in
  [`corpus/questions.json`](../../../corpus/questions.json) are relevant. Report
  missing evidence; no need to review every question in depth.
- [ ] Compare the [corpus contents table](../../../corpus/README.md#contents) to
  the scope and build output. Expect 539 captured documents from 21 source
  entries across 20 repositories; E3SM Diagnostics is pinned at two versions.

## 3. Check caveats (about 5 minutes)

```bash
jq -r '.sources[].documents[] | select(.notes) | "\(.id): \(.notes)"' corpus/sources.json
```

- [ ] Check that the existing notes match the captured text. Flag any missing
  warnings or version- or site-specific guidance that may be misleading.

## 4. Check licenses (about 3 minutes)

- [ ] In `corpus/local/corpus/captured/content/nco-manual.md`, confirm the
  `ncclimo` and `ncremap` excerpts retain the copyright and GFDL notice.
- [ ] Check the E3SM Data Docs reuse terms recorded under `e3sm_data_docs` in
  [`corpus/sources.json`](../../../corpus/sources.json).

This review does not authorize release packaging or external distribution.

## 5. Report findings

Post a comment on [PR #34](https://github.com/E3SM-Project/e3sm-ai-platform/pull/34)
with the commit tested, snapshot hash, coverage totals, and any gaps or requested
changes. If the PR has already merged, fixes can go into a follow-up issue or PR.
