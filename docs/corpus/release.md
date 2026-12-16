# Corpus release workflow

The [Corpus release](../../.github/workflows/corpus-release.yml) GitHub Actions
workflow publishes a reviewed corpus build as a corpus-only GitHub release
tagged `corpus-v<version>`, with the full and runtime archives and their
`.sha256` files as assets. It replaces the manual packaging and upload steps
at the end of the [review checklist](review.md); the review itself is still
done by a person.

The workflow never runs on a schedule and never publishes without a reviewer
approving the exact candidate it built.

## How a release happens

```mermaid
flowchart LR
    Dispatch["Run workflow<br/>(version, commit)"] --> Build["Build candidate<br/>curate, validate, coverage"]
    Build --> Hold["Hold at corpus-release<br/>environment"]
    Hold -->|Reviewer approves| Publish["Approve same artifact<br/>package, verify, attest"]
    Publish --> Release["GitHub release<br/>corpus-v&lt;version&gt;"]
    Release --> Check["Download and verify<br/>public assets"]
```

1. **Build candidate.** An authorized person runs the workflow from the
   Actions tab with a `version` such as `0.2.0` and the full SHA of a commit on
   `main`. The job refuses commits that are not on `main` and versions whose
   tag already exists. It runs `make corpus-curate`, `make corpus-validate`,
   and `make corpus-coverage` at that commit, then uploads the build directory,
   the coverage report, and a `candidate.json` naming the commit, version,
   `snapshot_sha256`, and `acquisition_sha256` as the
   `corpus-candidate-<version>` workflow artifact. The job summary shows the
   same values and the coverage totals.
2. **Review.** The publish job waits for approval on the `corpus-release`
   environment. Before approving, the reviewer checks the job summary and,
   where the scope changed since the last release, the build itself: download
   the artifact and work through the [review checklist](review.md) against it,
   including the redistribution terms of every source. Approving the deployment
   is the approval decision; GitHub records who approved and when.
3. **Publish.** The publish job first confirms that the environment still
   requires reviewers, then downloads the same artifact and runs
   `make corpus-approve` with the candidate's `snapshot_sha256` and
   `acquisition_sha256`, so a build that differs from the one reviewed is
   refused. Nothing is rebuilt. It then runs `make corpus-validate`,
   `make corpus-package`, and `make corpus-verify-release`, which unpacks both
   archives, re-verifies the full build with approval required, and loads the
   runtime corpus with the backend's own loader. It attests build provenance
   for both archives and creates the release with `gh release create`,
   attaching the archives, their `.sha256` files, and
   `e3sm-docs-corpus-<version>-manifest.json`. It fails if the tag or release
   appeared in the meantime; published assets are never replaced.
4. **Verify.** The job downloads both archives, their `.sha256` files, and the
   manifest from the public release URLs, checks the archives with
   `shasum -a 256 -c`, and compares every file byte for byte with what it
   uploaded. The release notes and job summary record the source commit, both
   archive checksums, `snapshot_sha256`, `acquisition_sha256`, the runtime
   `snapshot_id` reported by `/health`, and the coverage totals. When a
   `tracking_issue` is given, the runtime URL, its SHA-256, and
   `snapshot_sha256` are posted there.

Consumers pin a release by its tagged runtime URL and archive SHA-256, as
`make evaluation-test` does in the [Makefile](../../Makefile). The manifest
asset carries the same values as JSON, plus `snapshot_sha256` and the runtime
`snapshot_id`, for index builds and deployments that record which corpus they
used. Provenance can be checked with
`gh attestation verify <archive> --repo E3SM-Project/e3sm-ai-platform`.

## Repository setup

The workflow needs a `corpus-release` environment, created by a repository
administrator under **Settings → Environments** before the first run:

- **Required reviewers:** the people authorized to approve corpus releases.
- **Prevent self-review:** on, so the person who started the run cannot
  approve it alone.
- **Deployment branches and tags:** restrict to `main`.

GitHub creates a missing environment automatically with no protection rules,
so the publish job checks for a required-reviewers rule and stops if there is
none. Enabling **immutable releases** for the repository (Settings → General →
Releases) makes GitHub itself refuse later changes to the tag and assets of a
published corpus release; the workflow already refuses to reuse a tag.

No secrets are required. The workflow uses the run's own `GITHUB_TOKEN` for
GitHub API reads during curation and for creating the release.

## Local commands

The same steps run locally for a build in `corpus/local/corpus`:

| Command | Result |
| --- | --- |
| `make corpus-approve` | Verifies the build and sets `approved` in `captured/review.json`. Pass `SNAPSHOT_SHA256=<hash>` and `ACQUISITION_SHA256=<hash>` to refuse any other build. |
| `make corpus-package VERSION=<version>` | Writes `e3sm-docs-corpus-<version>.tar.gz`, its `-runtime` companion, and `.sha256` files to `corpus/local/release/`. |
| `make corpus-verify-release VERSION=<version>` | Checks the checksums, unpacks both archives, verifies the full build with approval required, confirms the runtime archive matches it, and writes `release-manifest.json`. |

Publishing from a local machine is still possible with `gh release create`
after `make corpus-verify-release` passes, but the workflow is the expected
path because it ties the published bytes to a recorded approval.
