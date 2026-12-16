# Corpus curation

Curation builds a local E3SM knowledge corpus from documentation pinned in
[`corpus/sources.json`](../../corpus/sources.json). What the corpus contains is
summarized in [`corpus/README.md`](../../corpus/README.md).

Builds have no runtime effect unless you opt in with `CORPUS_PATH`.
`make corpus-curate` downloads source files. Validation and default lexical
coverage run offline. Semantic and hybrid coverage may download an embedding model.
Selecting a document in the scope approves acquisition only, not correctness or publication.

## Workflow

Run from the repository root.

| Step | Command | Result |
| --- | --- | --- |
| 1. Curate | `make corpus-curate` | Downloads every selected file at its pinned revision and builds `corpus/local/corpus/`. Set `GITHUB_TOKEN` to avoid GitHub API rate limits. |
| 2. Validate | `make corpus-validate` | Rechecks the scope and the build offline, and fails if the build is out of date with `sources.json`. |
| 3. Coverage | `make corpus-coverage` | Measures retrieval, citations, refusals, and query latency for the [representative questions](../../corpus/questions.json). |
| 4. Review | [Review checklist](review.md) | An authorized reviewer records `approved` in `captured/review.json` with `make corpus-approve`. Curation never approves. |
| 5. Package | `make corpus-package VERSION=<label>` | Writes deterministic full and runtime archives with separate SHA-256 files for an approved build. Never uploads. |
| 6. Verify | `make corpus-verify-release VERSION=<label>` | Checks the archives and checksums offline as a consumer would and writes `release-manifest.json`. |
| 7. Publish | [Release workflow](release.md) | Builds a candidate in GitHub Actions and publishes it as `corpus-v<label>` after reviewer approval. |
| 8. Refresh | [Refresh workflow](refresh.md) | A scheduled check proposes new pins per source policy, rebuilds with `CACHE_FROM`, and opens a pull request with `changes.json`. |

The full archive (`e3sm-docs-corpus-<label>.tar.gz`) contains raw files and captured
content and passes build validation after unpacking. The `-runtime.tar.gz`
companion contains `runtime-corpus.json` for `CORPUS_PATH` and the acquired
upstream license files under `licenses/upstream/`, but no raw content files.
Both archives include the notice and full GFDL text for the approved NCO manual
selection under `licenses/nco/`. Check each source's terms before publishing.

Optional: `make corpus-export` writes just the JSON for
[local runtime use](#runtime-use), not a distribution bundle.

A failed build leaves the previous one unchanged; timeouts and server errors are
retried up to three times. `corpus/local/` is git-ignored and is not a backup.
The underlying CLI is `backend/scripts/corpus.py`; run it with `--help` for
subcommands, including `capture` and `refresh` for hand-prepared manifests.

## Source scope format

`sources.json` (`manifest_version` 3) sets a shared `request_interval_seconds`
and lists sources. Each source is one GitHub repository at one pinned commit:

| Field | Meaning |
| --- | --- |
| `id`, `identity`, `owner`, `repository_url`, `canonical_url` | Source identity; `canonical_url` is optional. |
| `maintainer` | Who reviews refreshes of this source for the corpus, such as a GitHub handle. `owner` names the upstream project. |
| `revision` | Full 40-character commit SHA; branch and tag names are rejected. Use a separate source for another revision. |
| `release` | Human-readable version label, such as `v3.1.0`. |
| `redistribution` | Terms recorded on every captured document. |
| `refresh` | How the [refresh check](refresh.md) finds the next revision: `track` (`release`, `branch`, `submodule`, or `pinned`) and `cadence` (`monthly`, `quarterly`, or `manual`). |
| `retention` | `replace` sources leave the corpus when a newer revision is adopted; `retain` sources are kept older versions with a `reason` and optional `review_by` date. |
| `include`, `exclude` | Optional glob patterns, such as `docs/**/*.md`; `**` spans folders. |
| `documents` | Explicit files: `id`, `path`, and optional `role`, `lines`, `notes`. |
| `license_url` | Only when the source has no `license` document. |

- **Pattern-selected files** get IDs `<source>.<path>` with `/` replaced by `.`,
  for example `cime.doc.source.ccs.timers.rst`. The file list comes from the
  GitHub tree API at the pinned commit, so selection is reproducible.
- **Explicit documents** add files outside the patterns, or attach `notes` to a
  pattern-selected path (the explicit ID wins).
- **`role: "license"`** keeps a file with the build without making it searchable.
- **`lines`** captures only inclusive 1-based ranges, such as
  `[[14, 21], [19685, 21956]]`, from very large files. Include any license
  notice the excerpt must carry.
- **`notes`** record caveats about misleading or unverified upstream content.
  Exported builds pass them to the model with each retrieved chunk.

Which questions use each document is recorded in `corpus/questions.json`, not
in the scope.

## How documents are captured

`make corpus-curate` looks up each source’s pinned GitHub tree once. It checks the
Git blob SHA-1 of every download, including explicit files and license files,
against that tree. A missing file or mismatch fails the build without replacing
an existing build.

Text stays verbatim; nothing is converted. Each captured document starts with a
title and a provenance line (pinned URL, revision, owner, license, any line
ranges), followed by the upstream text:

- Markdown is used as-is.
- Other formats (RST, XML, YAML, scripts, Texinfo) are wrapped in a code fence
  longer than any backtick run in the text.
- Includes are not resolved. `curate` reports RST includes that point outside
  the corpus, and `acquisition.json` records them as `unresolved_includes`.

Never run upstream examples, install environments, or submit HPC jobs during
curation.

## What validation guarantees

`make corpus-validate` checks, offline, that:

- the scope has full commit SHAs as revisions, safe IDs and paths, no
  duplicate IDs, and a license reference for every source;
- the build was curated from the current `sources.json`; any scope edit,
  including `notes`, requires `make corpus-curate`;
- every raw file matches the byte length and SHA-256 in `acquisition.json`;
- every captured document contains its raw text, or each selected line range,
  unchanged;
- `review.json` matches the snapshot, catalog, and captured content hashes;
- `acquisition.json` matches the `acquisition_sha256` in `review.json`.

Approval covers those captured artifacts and acquisition metadata, including
release labels and curator notes. The acquisition hash ignores JSON formatting
and `acquired_at`, which differs on every download. Approved validation, export,
and packaging reject changes to metadata covered by the hash. For standalone
captures, approval covers only the captured artifacts.

Validation does not check scientific accuracy or retrieval quality. Passing
`make corpus-validate` never approves a build. If an older build has no
acquisition fingerprint, rerun `make corpus-curate` and review the new build.

## Question coverage

`corpus/questions.json` maps each representative question to the documents that
should support it; tests check that each one is selected in the scope.
[Should-refuse questions](../../evaluation/docs/1-synthetic-questions.md)
list no expected documents. Coverage counts an answer to one of these as a
false answer and a refusal on an answerable question as a false refusal.

`make corpus-coverage` uses application chunking and deterministic generation
without an LLM. Set `COVERAGE_MODE` to `lexical` (default), `semantic`, `hybrid`,
or `all` to compare all three in one report. On answerable questions, it scores
ranked chunks at 4 and 8 and checks citations from the actual response.

The JSON report (`corpus/local/coverage.json` by default) is a baseline, not a
pass/fail check. Set `COVERAGE_OUTPUT` to preserve earlier runs. See the
[experiment instructions](../../evaluation/docs/4-running-experiments.md) for
local model settings and the [scoring guide](../../evaluation/docs/3-scoring.md)
for metric definitions.

## Runtime use

The backend serves the packaged `curated_corpus.json` unless `CORPUS_PATH` names
another corpus. To try a build in the API and UI:

```bash
make corpus-export   # writes corpus/local/runtime-corpus.json
```

Then set `CORPUS_PATH` to that file's absolute path in `backend/.env`. Exporting
does not approve anything. `/health` reports the loaded corpus's `snapshot_id`,
and query traces carry it as `rag.corpus_snapshot_id`.

The [response-contract suite](../../evaluation/README.md) uses a pinned corpus
release, independently of `CORPUS_PATH` and the bundled API default.
