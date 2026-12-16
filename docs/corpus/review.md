# Corpus review checklist

Use this checklist to approve a local corpus build before packaging it. A review
takes about an hour. Approval covers the exact build reviewed: rebuilding resets
it, so review again after any rebuild.

Work from the repository root. You need GitHub access to open the source links.

## 1. Build and check

```bash
make corpus-curate     # downloads pinned files; about 12 minutes
make corpus-validate   # must finish without errors
make corpus-coverage   # prints the per-question table
```

- [ ] `make corpus-validate` passes.
- [ ] Note the coverage totals for the review record.

Files to review:

- **Inventory:** [`corpus/sources.json`](../../corpus/sources.json), one line per
  document under each source.
- **Captured documents:** `corpus/local/corpus/captured/content/<id>.md`.
- **Raw license files:** `corpus/local/corpus/raw/<source>/<revision>/`.
- **Questions:** [`corpus/questions.json`](../../corpus/questions.json).
- **Refresh candidates:** `changes.md` and `changes.json` from the
  [refresh workflow](refresh.md) list every document that differs from the
  previous release and which ones need a second look.

## 2. Selection

For each source in `sources.json`:

- [ ] The repository and owner are the authoritative upstream project.
- [ ] `revision` matches `release`. For tagged releases,
      `git ls-remote --tags <repository_url> | grep <revision>` lists the tag.
      Snapshots, feedstock recipes, and the CIME submodule have no tag; confirm
      the `release` label explains the choice.
- [ ] Each source's `include` and `exclude` patterns select its user-facing
      documentation without unrelated content; explicit documents help answer
      at least one question in `questions.json`.
- [ ] Nothing important is missing for a question; list gaps in the review record
      instead of approving with silent gaps.

## 3. Licenses

- [ ] Each source has a `"role": "license"` document or a `license_url`.
- [ ] The source's `redistribution` text matches its raw license file.
- [ ] Known exceptions are acceptable for the intended use:
  - **NCO manual:** GFDL-1.3-or-later; its excerpt must keep the copyright and
    license notice (lines 14–21).
  - **E3SM Data Docs:** no license file; reuse within E3SM was approved on
    2026-11-10. Confirm before any external publication.

## 4. Caveats

Documents are verbatim and may contain outdated or unsafe advice. Caveats are
recorded as `notes` in `sources.json`, not in the captured files.

- [ ] Open every document that has `notes` and confirm the note is accurate.
- [ ] Skim the remaining documents for advice that should be flagged, such as:
  - disabling security checks (for example, TLS verification);
  - links to `master` or `latest` instead of a pinned version;
  - machine paths, accounts, modules, or queues presented as current.
- [ ] Add or correct `notes` in `sources.json` for anything found.

## 5. Spot-check content

`make corpus-validate` already proves each captured file matches its raw
download. Check presentation:

- [ ] Open three captured documents of different types (Markdown, RST, and a
      script or configuration file). The header link opens the same file at the
      same revision on GitHub, and the text matches.
- [ ] `nco-manual.md` contains only the license notice and the `ncclimo` and
      `ncremap` sections.
- [ ] `e3sm-eam-namelist-definitions.md` contains the attribute header and the
      history-output entries only.

## 6. Decide

**If changes are needed:** list them in the pull request or issue. After the
changes are merged, rebuild and review again.

**If approved:**

1. Record the approval on the build you reviewed. `make corpus-approve`
   verifies the build, sets `"approved": true` in
   `corpus/local/corpus/captured/review.json`, and changes nothing else. Pass
   the hashes you reviewed so any other build is refused:

   ```bash
   make corpus-approve SNAPSHOT_SHA256=<snapshot_sha256> ACQUISITION_SHA256=<acquisition_sha256>
   ```

2. Check that the build matches the current scope, package that same build,
   and verify the archives. The approval check verifies the capture and its
   [acquisition metadata](curation.md#what-validation-guarantees); release
   verification unpacks both archives, re-verifies the full build with approval
   required, and confirms the runtime archive carries the same content, the
   per-source licenses, and the NCO notice and full GFDL text:

   ```bash
   make corpus-validate
   make corpus-package VERSION=0.1.0
   make corpus-verify-release VERSION=0.1.0
   ```

3. Record the review in the issue or pull request: reviewer, date,
   `snapshot_sha256` from `review.json`, coverage totals, gaps, and the archive
   checksums from `corpus/local/release/release-manifest.json`.

Packaging creates local archives only. To publish, run the
[release workflow](release.md), which builds the candidate from a commit on
`main`, holds it for your approval, and publishes exactly that build as
`corpus-v<version>` with `e3sm-docs-corpus-<version>.tar.gz`, its `-runtime`
companion, and matching `.sha256` files that `make corpus-fetch` verifies.
