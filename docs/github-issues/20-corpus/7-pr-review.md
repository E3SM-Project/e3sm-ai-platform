# Issue #20: Corpus review request

Review of the expanded corpus build from #34: agent pre-review, author checks,
and an independent final agent pass. The author waived the colleague review;
the final pass is not release approval.

- **Build reviewed:** current scope on `feature/20-corpus`; the snapshot is
  unchanged since `ee1ea40`. 565 files acquired, 539 documents captured, 26
  license files kept raw.
- **`snapshot_sha256`:**
  `fa6a9a2d514aeda9f60306ba46024354eb2d69a23b9006cd8a299b53f7d9d626`
- **Results:** [`6-corpus-build-coverage.md`](6-corpus-build-coverage.md),
  section "Expansion to documentation folders".

## Scope of PR #34

Done:

- Ingest all Markdown and RST documentation of the selected repositories
  through folder patterns.
- Add four sources: zstash, e3sm_to_cmip, mache, and MPAS-Tools.
- Add the `pm-cpu` and `chrysalis` machine and batch configuration and the NCO
  `ncremap` section.
- Replace 16 explicit entries already selected by patterns with pattern-derived
  IDs.
- State in the coverage report that coverage measures whether retrieval finds
  documents, not whether answers are complete; per-question evidence gaps are in
  the [source mapping](3-source-mapping.md).
- Add warning notes to pages that advise disabling SSL verification.

Deferred:

- Sources zppy-interfaces and chemdyg, and external projects such as
  pcmdi_metrics, LIVVkit, TempestRemap, ESMF, and MOAB.
- Content not in Git: NERSC Perlmutter and LCRC Chrysalis user documentation,
  E3SM papers, and campaign run scripts. These need new approval and a web
  acquisition method; no issue is open yet.
- Gaps documents cannot fill: user logs and data, generated output, and
  execution checks.

## 1. Agent pre-review (done 2026-11-10)

| Check | Result |
| --- | --- |
| Build | `verify-build` passes: raw hashes, verbatim content, and capture artifacts. `validate --require-approved` fails only because review is not approved. |
| Tags vs releases | All 13 tagged sources match their `release` label, including CIME `cime6.1.173`. The 8 untagged sources are the documentation-site and Data Docs snapshots and the six feedstock recipes; their labels say so. |
| License documents | All 21 sources have a `license` document, except E3SM Data Docs, which has no license file and uses `license_url`. |
| Redistribution vs license files | Consistent for all 21: BSD-3 (most E3SM projects, zstash, mache, feedstocks), MIT (e3sm_to_cmip), Apache-2.0 (xCDAT), UCAR/Sandia (CIME), BSD-style LANS/UCAR (MPAS-Tools), and NCO's BSD-3 software license with a GPL-3 `doc/LICENSE` notice and GFDL manual notice. |
| Header links | All 539 captured documents link to the pinned file URL and revision. |
| Trimmed files | `nco-manual` holds only the GFDL notice and the `ncclimo` and `ncremap` sections. `e3sm-eam-namelist-definitions` holds the attribute header and 82 history-output entries. `e3sm-machines` holds only `pm-cpu` and `chrysalis`; `e3sm-batch` holds the generic `slurm` and `nersc_slurm` sections plus those two machines. |
| Unresolved includes | 9: zppy `post.rrm_simulation.cfg`, `post.mpas_analysis_model_vs_model.cfg`, and `testing_e3sm_unified.cfg`; MPAS-Analysis generated observation tables (`ocean_obs_table.rst`, `seaice_obs_table.rst`, `all_obs.rst`); xCDAT `demos.txt`, `notebook-examples.txt`, and `../HISTORY.rst`. None added. |
| Coverage | 17 of 81 expected documents in the top 8; 10 of 18 questions cite one. No expected document retrieved for `tutorial-version-migration`, `tools-atmosphere-ocean`, `user-guide-compset`, `diagnostics-qbo-inputs`, or `cross-project-mpas-output`. |

**Caveat scan:** 846 hits in 120 documents for content that may be outdated or
apply only to specific sites; 20 documents already have notes, 100 do not. The
content is public, so the concern is answer accuracy; only the disabled-TLS
advice is unsafe and is noted. The other hits are accepted as-is: they are
pinned upstream documentation, answers cite them, and source refresh is tracked
in #31.

| Pattern | Hits | Unnoted documents | Examples needing a decision |
| --- | ---: | ---: | --- |
| Disabled TLS verification | 6 | 2 | `zppy.docs.source.getting_started.rst` lines 123–124 and `zstash.docs.source.getting_started.rst` lines 127–128 (`ssl_verify false`); already noted in `diags-install` |
| Accounts, queues, partitions | 36 | 15 | e3sm_diags `quickguides/quick-guide-*` (7 pages), `zppy-defaults`, `zppy-tutorial-config`, `mache.docs.users_guide.quick_start.md`, ELM `interpinic` and `surface_dataset`, EAMxx developer pages |
| `module` commands | 21 | 7 | `zstash.docs.source.tutorial.rst`, `zppy.docs.source.campaigns.rst`, `xcdat.docs.getting-started-guide.getting-started-hpc-jupyter.rst` |
| Machine paths | 504 | 52 | `E3SM.components.eam.docs.user-guide.aerosol_phys_prop.md`, e3sm_diags quick guides for Anvil, Chrysalis, and Compy |
| `master`, `main`, `load_latest` | 279 | 75 | `e3sm_data_docs.docs.source.v2.WaterCycle.reproducing_simulations.reproduction_table.rst` (66 links) |

## 2. Author review (before handoff)

- [x] Add notes for the two TLS documents above.
- [x] Compared three captured documents with the pinned files in their GitHub
  headers. All matched after capture's whitespace normalization and removal of
  the wrapper: [E3SM-Unified introduction (Markdown)][spot-md],
  [zstash best practices (RST)][spot-rst], and [E3SM run template (shell)][spot-sh].
- [x] Fill in the review record below: snapshot, coverage, gaps.

The expanded 100-question synthetic evaluation set is reviewed separately in
[PR #41](https://github.com/E3SM-Project/e3sm-ai-platform/pull/41).

## 3. Colleague review (about 45 minutes)

Waived as a merge requirement. @rajeeja can use the separate
[follow-up checklist](8-colleague-review.md) to review the build after merge.

## 4. Final agent pass (2026-12-02)

- **Rebuild:** Matched all 565 cached raw files against live GitHub blob hashes
  at the pinned revisions, then rebuilt in a separate directory using those
  files and the upstream tree listings. The author snapshot matched, and
  `make corpus-validate` passed against the current scope.
- **Scope and coverage:** Reproduced 539 captures and 26 raw-only license files.
  All 81 expected question–document pairs point to captured files. Coverage
  matched the review record. The PR description should say **21 source entries
  across 20 repositories**: e3sm_diags is pinned at two versions.
- **Caveats and licenses:** The runtime export retained all three TLS warnings.
  The NCO excerpt retained the copyright and GFDL notice, `ncclimo`, and
  `ncremap`. E3SM Data Docs reuse is limited to E3SM.
- **Runtime and CI:** Exported and loaded all 539 entries via `CORPUS_PATH`;
  a lexical smoke query returned citations. Backend, evaluation (CI-default
  lexical mode), frontend, and pre-commit checks passed. The semantic-mode
  `user-guide-compset` miss also reproduced on the PR base.
- **Packaging:** The unapproved build was correctly rejected. Packaging checks
  integrity and approval, but not whether the build matches the current
  `sources.json`. Run `make corpus-validate` against the same build before
  packaging; make scope validation automatic as a follow-up.

## Review record

| Field | Value |
| --- | --- |
| Agent pre-review | Section 1, 2026-11-10 |
| Author / date | @tomvothecoder (PR author); agent-assisted checks completed 2026-12-02 |
| Colleague review | Not required for merge; [follow-up checklist](8-colleague-review.md) |
| Final agent pass / date | Section 4, 2026-12-02 |
| Release approval | Pending final artifact verification |
| NCO excerpt permission | The NCO author approved public distribution of the `ncclimo` and `ncremap` Markdown excerpts from the [pinned manual](https://github.com/nco/nco/blob/b0de4bb1a14d085bbba811a95435919501a974f2/doc/nco.texi), with the license and manual as needed. The written approval is kept privately. This record does not establish permission to quote excerpts in assistant answers. |
| `snapshot_sha256` (author / final pass) | Both: `fa6a9a2d514aeda9f60306ba46024354eb2d69a23b9006cd8a299b53f7d9d626` |
| Coverage totals | 17 of 81 expected question–document pairs retrieved in the top 8; 10 of 18 draft questions cite an expected document. These are retrieval diagnostics, not answer-quality scores. |
| Full archive SHA-256 | Pending release |
| Runtime archive SHA-256 | Pending release |
| Gaps or requested changes | Five draft questions retrieved no expected document (see section 1); all 18 have partial evidence (see the [source mapping](3-source-mapping.md)). Nine includes remain unresolved. Hosted HPC docs and campaign scripts are out of scope, and the Chrysalis and Perlmutter settings have not been tested on those machines. |

## Final decision

- **Merge PR #34.** The final agent pass found no blocker to the local curation
  workflow. @rajeeja’s follow-up review can happen after merge.
- **Use the verified snapshot as the internal baseline for PR #41.** Hold public
  release until the release owner verifies both archives and their per-source
  notices against the intended distribution, including the recorded E3SM Data
  Docs reuse terms. The NCO excerpt approval does not establish permission to
  quote those excerpts in public assistant answers. Record release approval and
  both artifact checksums separately from merge approval.

[spot-md]: https://github.com/E3SM-Project/e3sm-unified/blob/a07ba82ffb3860680161ead07ba7a06015b58716/docs/introduction.md
[spot-rst]: https://github.com/E3SM-Project/zstash/blob/f599015c0040a27e835adb1fd0ce8a8936360e23/docs/source/best_practices.rst
[spot-sh]: https://github.com/E3SM-Project/E3SM/blob/4d2e509b20d3189dcfd76631257b1240ae72bbea/run_e3sm.template.sh
