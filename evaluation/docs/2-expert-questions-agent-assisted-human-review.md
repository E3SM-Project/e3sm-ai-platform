# Expert questions: agent-assisted human review (#38)

Use the IDs below to find the exact wording, contributor, original answer and
context in the [expert submissions](1-expert-questions.md). These are proposed
findings, not approvals or benchmark entries. Interpret the three zppy questions
in their submitted tool context. Confirm standalone wording before scoring.

## Review workflow

1. Verify the full `corpus-v0.1.0` release from the repository root:

   ```bash
   make corpus-validate CORPUS_BUILD=corpus/local/e3sm-corpus-0.1.0
   shasum -a 256 corpus/local/e3sm-corpus-0.1.0/captured/snapshot.json
   ```

   Expect `fa6a9a2d514aeda9f60306ba46024354eb2d69a23b9006cd8a299b53f7d9d626`.
   Stop on mismatch. Line numbers include the provenance header in
   `captured/content/<source ID>.md`. Check versions against `acquisition.json`.
2. Add new submissions only after receiving a reference answer or proposed
   rubric. Recheck existing findings only when the question, rubric or relevant
   evidence changes. Reset affected approvals to pending.
3. Have a human verify passages, search gaps and proposed labels. Separately,
   ask the domain expert to approve the wording, required points and version
   scope. Record reviewer, date and decision in each applicable column.

### Agent prompt for one batch

```text
Select the first batch with missing or explicitly reopened findings. Review
only those IDs. If none remain, stop. Verify the snapshot as described above.
Read the expert reference first. Search the captured content directly, not
retrieval results, live docs or linked discussions. Try aliases and version
names. Report required points, source IDs, lines, quotes, gaps, search terms,
support, expected response, proposed scoring fields and follow-up by ID.
Leave inaccessible evidence unverified, not unsupported. Do not sign off.
```

**Full** covers all required points; **partial** covers some; **none** means
no direct support was found for the requested decision. Related terminology
alone is not support. For partial cases, refuse if a required point is missing;
otherwise document why a narrower answer suffices. Never infer a negative
answer from silence.

For **answer**, use the listed required IDs as `expected_documents` and any
optional IDs as `optional_documents`, with `should_refuse: false`. For
**refuse**, explicitly state insufficient evidence, set `should_refuse: true`
and leave both lists empty. Near misses below are not acceptable citations.

## Batch 1 — zppy v3.2.0

Source shorthand for this batch:

- **Post:** `E3SM-Project.github.io.docs.running-e3sm-guide.guide-post-processing.md`
- **Plots:** `E3SM-Project.github.io.docs.running-e3sm-guide.guide-documenting.md`
- **Graph:** `zppy.docs.source.schematics.rst`

### `exp-zppy-years` — Full · answer

Match diagnostic years to climatologies and cover the same period with time
series. Set ranges per task; do not require identical increments. For MPAS,
distinguish equal list lengths from equal ranges. Do not assert a zppy bug.

- Required: Post L76–103, “`years` should match the `[climo]` section `years`”
  and MPAS lists “must have the same lengths”. Graph L32–37 shows years 1–20
  covered by “years 1-10 and years 11-20”.
- Optional: `zppy-tutorial-config` L15–18, 35–37, 83–87, 113–115.

### `exp-zppy-prerequisites` — Full · answer

Ask which task and plots are enabled. Check their prerequisites, enable the
producers or omit dependent sets. Do not diagnose every failure as a missing job.

- Required: Graph L32–41 ties “diurnal cycle” to diurnal climatology and QBO
  to monthly series. `zppy-tutorial-config` L15–18, 35–37, 83–95 shows
  `active = True` and time-series requirements. `zppy-defaults` L29–31,
  262–267 describes a “missing dependency” and the configurable `sets` list.
- Optional: Post L108–119 explains waiting for `climo` and `ts`.

### `exp-zppy-output` — Full · answer

Distinguish data under `<output>/post`, scripts and logs in `post/scripts`,
and plots under the machine-specific `www` root. Check status and job logs.
Do not promise a fixed URL or assume the proposed directory change shipped.

- Required: Post L68–71, 112–123 gives `<output>/post`, `*.o<job ID>` and
  `*.status`. Plots L79–100 gives task paths such as `<www>/e3sm_diags/`
  and refers to machine web portals.
- Optional: `zppy-tutorial` L45–47, 91–100. Treat the submitted `*.settings`
  search as an extra tip, not a required step.

## Batch 2 — MPAS-Analysis and E3SM-Unified

### `exp-mpas-polar` — None · refuse

A solution must address v3.HR performance with `--polar_regions`, not just
explain the flag. Do not prescribe an optimization or quote the machine timing
as established. Confirm a refusal rubric because no written fix was supplied.

- Searched `polar_regions`, `v3.HR`, `slow`, `Perlmutter`, high resolution.
  `MPAS-Analysis.docs.users_guide.tasks.climatologyMapWindStressCurl.rst`
  L53–54 describes “Arctic and Antarctic comparison grids”, not a remedy.

### `exp-mpas-anomaly` — Full · answer for MPAS-Analysis 1.15.0

When the reference year is unavailable, add `no_anomaly` to `generate` to
skip tasks that need it. State the verified version. Do not claim the first
supporting release or guarantee this works in Unified 1.11.0.

- Required: `MPAS-Analysis.docs.users_guide.config.output.rst` L139–143,
  `generate = ['all_publicObs', 'no_anomaly']`.
- Optional: `unified-recipe` L10, 52 pins `mpas-analysis ==1.15.0` for
  Unified 1.13.0. If the 1.14.0 introduction is required, reopen as partial.

### `exp-unified-build` — Partial · refuse

The reference distinguishes analysis from E3SM setup/build and recommends
system Python for CIME. The analysis role is documented, but not the build
recommendation or the reported Perlmutter version difference.

- Searched `build E3SM`, `CIME`, `system Python`, `module load python` and
  unloading Unified. `e3sm-unified.docs.introduction.md` L14–16 calls it a
  “curated analysis environment”; this does not establish build compatibility.

## Batch 3 — CIME 6.1.173 bundled with E3SM v3.1.0

### `exp-cime-post-setup` — None · refuse

The answer needs a TestMods hook that runs **after** setup. Searches for
`testmods`, `shell_commands_post_setup`, `post-setup` and `shell_commands`
found `cime-case-create` L32–38 describing `shell_commands` for user mods,
not the requested hook. Confirm the introducing revision with the expert.

### `exp-cime-bless` — None · refuse

The requested distinction is component/case customization versus selecting
what to bless. Searches for `bless_test_results`, `bless` and customization
found `cime.doc.source.system_testing.rst` L513–518 listing “namelist files,
history files, and performance metrics”. That list does not prove that custom
behavior is unavailable. Confirm the scope of the expert's negative answer.

### `exp-cime-batch` — None · refuse

The answer needs a Jenkins control for queued versus login-node builds.
Searching `jenkins_generic_job`, `--batch-build` and batched builds found
`cime.doc.source.api.rst` L43 listing `jenkins_generic_job` without switch
semantics. Confirm the release and how to enable and disable the option.

## Sign-off and promotion

| ID | Evidence reviewer | Domain expert | Follow-up before inclusion |
| --- | --- | --- | --- |
| `exp-zppy-years` | Pending | Pending | Confirm MPAS caveat and tool context. |
| `exp-zppy-prerequisites` | Pending | Pending | Confirm task example and tool context. |
| `exp-zppy-output` | Pending | Pending | Check overlap with synthetic plot and job-status questions. |
| `exp-mpas-polar` | Pending | Pending | Approve missing-evidence rubric. |
| `exp-mpas-anomaly` | Pending | Pending | Confirm version boundary is contextual. |
| `exp-unified-build` | Pending | Pending | Verify missing build guidance. |
| `exp-cime-post-setup` | Pending | Pending | Date the hook change. |
| `exp-cime-bless` | Pending | Pending | Verify version scope. |
| `exp-cime-batch` | Pending | Pending | Confirm flag behavior and version. |

Do not append candidates to `corpus/questions.json` yet. The current scorer
runs every entry. After both approvals, separate tuning from held-out runs
before adding `expert-38` entries. Keep close variants together and exclude
questions used in #51 or judge calibration from final testing. Preserve the
[synthetic baseline](1-synthetic-questions.md) as the default.
