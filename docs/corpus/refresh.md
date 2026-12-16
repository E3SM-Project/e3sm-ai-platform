# Corpus refresh workflow

The [Corpus refresh](../../.github/workflows/corpus-refresh.yml) GitHub Actions
workflow keeps [`corpus/sources.json`](../../corpus/sources.json) current with
upstream. On the first of each month, and on demand, it asks GitHub where each
source's refresh policy points, builds a candidate from the proposed pins, and
opens a pull request that describes every document the refresh would add,
remove, or change. It never approves or publishes anything; releases still go
through the [release workflow](release.md) after a person reviews the
candidate.

## Per-source policy

Every source in `sources.json` records who looks after it and how it moves:

| Field | Values | Effect |
| --- | --- | --- |
| `maintainer` | A GitHub handle or team | The reviewer for refreshes of this source. `owner` is the upstream project. |
| `refresh.track` | `release` | Follow the repository's latest GitHub release; the proposal replaces the version in `release`, for example `v3.2.0, Unified 1.13.0 cohort` becomes `v3.3.0, Unified 1.13.0 cohort`. |
| | `branch` | Follow the head of `refresh.branch`. Proposed only when a selected or pattern-matched file changed; a moved head with identical files is held. |
| | `submodule` | Follow the gitlink at `refresh.path` in the `refresh.parent` source, at the parent's own proposed revision. |
| | `pinned` | Never proposed; moved by hand. |
| `refresh.cadence` | `monthly`, `quarterly`, `manual` | The review rhythm the maintainer commits to. `manual` is required for, and only for, `pinned` sources. The scheduled check runs monthly and reports everything that is behind regardless of cadence. |
| `retention.policy` | `replace` | Documents leave the corpus when the source moves on or is deselected; the removals appear in `changes.json`. |
| | `retain` | A deliberately kept older version, such as `e3sm_diags-v2`. Must be `pinned`, must give a `reason`, and may set `review_by`; after that date each check flags it for a keep-or-drop decision. |

Validation (`make corpus-validate`) rejects inconsistent combinations, such as
a retained source that is not pinned or a `branch` policy without a branch.

## How a refresh happens

```mermaid
flowchart LR
    Check["check-updates<br/>releases, branches, gitlinks"] --> Propose["Proposed sources.json<br/>revision and release only"]
    Propose --> Build["curate --cache-from<br/>latest release archive"]
    Build --> Diff["diff<br/>changes.json"]
    Diff --> PR["Pull request<br/>corpus-refresh/candidate"]
    PR -->|Maintainer review| Release["Release workflow"]
```

1. **Check.** `corpus check-updates` resolves each source's target from the
   GitHub API and, for sources that are behind, compares the pinned and target
   Git trees without downloading content. It reports which selected files
   changed, which pattern-matched files appear or disappear, and flags that
   need a person: a changed license file, line-ranged selections, release
   labels the proposal cannot rewrite (`branch` and `submodule` sources), and
   cohort labels that must be confirmed against the e3sm-unified recipe.
2. **Hold.** A source stays at its current pin when a selected file no longer
   exists at the target, when a release-tracked repository has no releases,
   when a parent tree is truncated, or when a branch head moved without
   touching any selected file. The report says why. Held sources need a
   maintainer to reselect documents or change the policy.
3. **Propose.** The workflow writes a candidate `sources.json` that changes
   only the `revision` and `release` lines of proposable sources, keeping the
   hand-formatted file otherwise identical.
4. **Build.** The latest `corpus-v*` release is downloaded, checksum-verified,
   and unpacked as the baseline. `corpus curate --cache-from` reuses every raw
   file whose Git blob the proposed tree still names, so only changed files
   are downloaded; reused files keep their original `acquired_at`. The build
   is validated and coverage is measured exactly as for a release candidate.
5. **Diff.** `corpus diff` compares the baseline and candidate builds document
   by document and writes `changes.json` (see below) and a Markdown summary.
6. **Pull request.** The proposal is pushed to the `corpus-refresh/candidate`
   branch and opened as a pull request whose body carries the check table,
   the change summary, coverage, and the candidate `snapshot_sha256`. The
   reports are also attached as the `corpus-refresh-<run>` artifact. If that
   pull request is already open, a later run comments on it with the fresh
   check instead of rewriting a branch a maintainer may have committed to;
   dispatching the workflow with `replace` rebuilds it from the current
   proposal.

Pull requests opened with the workflow token do not trigger CI; the
maintainer's follow-up commit does. Before merging, the maintainer resolves
held sources, updates release labels, re-reviews flagged line ranges, and
confirms redistribution terms for changed license files. The NCO manual
selection is also pinned in `backend/src/e3sm_ai_platform/knowledge/corpus_build.py`
(`_NCO_MANUAL_URL`, `_NCO_EXCERPT_LINES`); `make corpus-package` refuses a
build whose NCO selection differs, so moving `nco` means re-approving that
excerpt in both places.

Merging the pull request changes only `sources.json`. The corpus itself changes
when the [release workflow](release.md) publishes a candidate built from the
merged commit.

## Repository setup

The workflow opens pull requests with the run's own `GITHUB_TOKEN`, which
GitHub only permits when **Allow GitHub Actions to create and approve pull
requests** is enabled under **Settings → Actions → General → Workflow
permissions**. No secrets are required. The job asks for `contents: write`
(to push the `corpus-refresh/candidate` branch) and `pull-requests: write`;
everything else runs read-only.

## `changes.json`

`corpus diff <baseline> <candidate> --scope corpus/sources.json` is
deterministic and offline, so the same file can be regenerated from any two
release archives. It lets downstream indexes apply a refresh without fetching
upstream content or re-indexing everything:

| Field | Meaning |
| --- | --- |
| `baseline_snapshot_sha256`, `candidate_snapshot_sha256` | The builds compared; pin an index to the candidate hash. |
| `sources[]` | Per source: `status` (`unchanged`, `updated`, `new_version`, `added`, `removed`), baseline and candidate pins, retention policy, maintainer, and document counts. |
| `changes[]` | One entry per document that differs, in ID order, with `kind` and `review` flags. Unchanged documents are counted, not listed. |
| `changes[].kind` | `added` and `removed` documents are indexed or deleted. `new_version` means the source moved to another revision; `updated` means metadata changed at the same revision. |
| `changes[].content_changed` | Whether the captured text differs once the revision cited in the capture header is ignored. Re-index only when true; otherwise refresh metadata such as `release` or `notes`. |
| `changes[].changed_fields` | Which of `path`, `owner`, `release`, `redistribution`, `license_url`, `lines`, `notes`, `pattern`, `captured` differ. |
| `changes[].review` | Why a person must look: access terms changed, license text changed, a line selection needs re-review, notes changed, or a document was removed from a retained source. |
| `review_required` | IDs of every change with a `review` flag. |

A refresh of the published 0.1.0 corpus against upstream in December 2026,
for example, moved 494 documents to new source versions but changed the text
of 68; the rest need only metadata updates.

## Running locally

```bash
export GITHUB_TOKEN=...               # avoids API rate limits
make corpus-check-updates PROPOSE=corpus/local/proposed-sources.json
make corpus-curate CACHE_FROM=corpus/local/baseline   # baseline: an unpacked full archive or earlier build
make corpus-diff BASELINE=corpus/local/baseline
```

`corpus/local/updates.json` holds the check report, `corpus/local/changes.json`
and `changes.md` the diff. To use a published release as the baseline, download
its `e3sm-docs-corpus-<version>.tar.gz`, verify the `.sha256`, and unpack it with
`tar --strip-components=1` into `corpus/local/baseline`.
