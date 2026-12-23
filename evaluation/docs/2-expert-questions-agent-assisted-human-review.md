# Expert questions: agent-assisted human review (#38)

Use the [expert submissions](1-expert-questions.md) for attribution, original
answers and caveats. The table records proposed findings, not approvals or
benchmark entries. Interpret the three zppy questions in their submitted tool
context. Confirm standalone wording before scoring.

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

### 1. Agent first pass — prompt

```text
In one pass, review all rows where Agent finding is blank, pending or explicitly
reopened. Preserve completed findings, even if human or expert sign-off is
pending. If no rows qualify, stop. Verify the snapshot as described above. Read the expert reference first. Search the
captured content directly, not retrieval results, live docs or linked discussions.
Try aliases and version names. Return one row per ID using the table columns.
Include source IDs, lines, short quotes, search terms for gaps, proposed scoring
fields and required answer points. Leave inaccessible evidence unverified,
not unsupported. Leave both human verdicts pending.
```

### 2. Human sign-off results

- **Version scope:** zppy v3.2.0 and CIME 6.1.173 bundled with E3SM v3.1.0.
  See individual rows for MPAS-Analysis and E3SM-Unified versions.
- **Agent finding:** Full support covers all required points; partial covers
  some; none means no direct support was found for the requested decision.
  For partial cases, refuse if a required point is missing. Otherwise explain
  why a narrower answer suffices. Never infer a negative answer from silence.
- **Human verdict** covers the evidence and scoring decision. **Expert sign-off**
  covers technical accuracy. Check off an **Action** only after completing it.
- **Evidence:** For an answer, map required and optional IDs to `expected_documents`
  and `optional_documents` with `should_refuse: false`. For a refusal, set
  `should_refuse: true` and leave both lists empty. Near misses are not citations.
- **Response guidance:** What E3SM Assist can say from the pinned evidence,
  distinct from the expert answer. A refusal must explicitly state that evidence
  is insufficient.

Source abbreviations for zppy:

- **Post:** `E3SM-Project.github.io.docs.running-e3sm-guide.guide-post-processing.md`
- **Plots:** `E3SM-Project.github.io.docs.running-e3sm-guide.guide-documenting.md`
- **Graph:** `zppy.docs.source.schematics.rst`

| No. | Tool | Question | Agent finding | Human verdict | Expert sign-off | Evidence | Action | Response guidance |
| ---: | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | zppy | How do I get the 'years' to line up across tasks?<br>`exp-zppy-years` | Full · Answer | Pending | Pending | **Required:** Post L76–103: “`years` should match the `[climo]` section `years`”; MPAS lists “must have the same lengths”.<br>Graph L32–37: years 1–20 covered by “years 1-10 and years 11-20”.<br>**Optional:** `zppy-tutorial-config` L15–18, 35–37, 83–87, 113–115. | ☐ Confirm MPAS caveat and tool context. | Match diagnostic years to climatologies and cover the same period with time series. Set ranges per task, not necessarily identical increments. Distinguish equal MPAS list lengths from equal ranges. Do not assert a zppy bug. |
| 2 | zppy | Why won't my task run? / What do I need enabled first?<br>`exp-zppy-prerequisites` | Full · Answer | Pending | Pending | **Required:** Graph L32–41 ties “diurnal cycle” to diurnal climatology and QBO to monthly series.<br>`zppy-tutorial-config` L15–18, 35–37, 83–95 shows `active = True` and time-series requirements.<br>`zppy-defaults` L29–31, 262–267 describes a “missing dependency” and configurable `sets`.<br>**Optional:** Post L108–119 explains waiting for `climo` and `ts`. | ☐ Confirm task example and tool context. | Ask which task and plots are enabled. Check prerequisites, enable producers or omit dependent sets. Do not diagnose every failure as a missing job. |
| 3 | zppy | Where did my output go, and how do I read it?<br>`exp-zppy-output` | Full · Answer | Pending | Pending | **Required:** Post L68–71, 112–123 gives `<output>/post`, `*.o<job ID>` and `*.status`.<br>Plots L79–100 gives paths such as `<www>/e3sm_diags/` and machine web portals.<br>**Optional:** `zppy-tutorial` L45–47, 91–100. | ☐ Check overlap with synthetic plot and job-status questions. | Distinguish data in `<output>/post`, scripts and logs in `post/scripts`, and plots under the machine-specific `www` root. Check status and job logs. The `*.settings` search is optional. Do not promise a fixed URL or assume a proposed directory change shipped. |
| 4 | MPAS-Analysis | How do I deal with the slowness of MPAS-Analysis (with --polar_regions) for v3.HR?<br>`exp-mpas-polar` | None · Refuse | Pending | Pending | Searched `polar_regions`, `v3.HR`, `slow`, `Perlmutter`, high resolution.<br>`MPAS-Analysis.docs.users_guide.tasks.climatologyMapWindStressCurl.rst` L53–54 describes “Arctic and Antarctic comparison grids”, not a remedy. | ☐ Approve a refusal rubric; no written fix was supplied. | The flag description does not address v3.HR performance. Do not prescribe an optimization or quote the machine timing as established. |
| 5 | MPAS-Analysis | How do I skip anomaly tasks when re-running a later period?<br>`exp-mpas-anomaly` | Full · Answer for MPAS-Analysis 1.15.0 | Pending | Pending | **Required:** `MPAS-Analysis.docs.users_guide.config.output.rst` L139–143: `generate = ['all_publicObs', 'no_anomaly']`.<br>**Optional:** `unified-recipe` L10, 52 pins `mpas-analysis ==1.15.0` for Unified 1.13.0. | ☐ Confirm whether the 1.14.0 introduction is contextual. Reopen as partial if required. | When the reference year is unavailable, add `no_anomaly` to `generate` to skip tasks that need it. State the verified version. Do not claim the first supporting release or guarantee this works in Unified 1.11.0. |
| 6 | E3SM-Unified | Should I have E3SM-Unified loaded when I set up or build E3SM?<br>`exp-unified-build` | Partial · Refuse | Pending | Pending | Searched `build E3SM`, `CIME`, `system Python`, `module load python` and unloading Unified.<br>`e3sm-unified.docs.introduction.md` L14–16 calls it a “curated analysis environment”. | ☐ Verify the gap in build guidance. | The analysis role does not establish build compatibility, the system Python recommendation for CIME or the reported Perlmutter version difference. |
| 7 | CIME | Do CIME testmods allow for post-setup commands?<br>`exp-cime-post-setup` | None · Refuse | Pending | Pending | Searched `testmods`, `shell_commands_post_setup`, `post-setup` and `shell_commands`.<br>`cime-case-create` L32–38 describes `shell_commands` for user mods. | ☐ Confirm the revision introducing the hook. | User-mod commands do not establish whether TestMods supports a hook that runs **after** setup. |
| 8 | CIME | Does CIME bless_test_results support component/case customization of how blesses happen?<br>`exp-cime-bless` | None · Refuse | Pending | Pending | Searched `bless_test_results`, `bless` and customization.<br>`cime.doc.source.system_testing.rst` L513–518 lists “namelist files, history files, and performance metrics”. | ☐ Verify the version scope of the expert's negative answer. | Selecting what to bless is not component/case customization. The feature list does not prove custom behavior is unavailable. |
| 9 | CIME | For E3SM's Jenkins workflow, supported by CIME’s jenkins_generic_job, can we turn off/on batched builds (builds that are submitted to a queue instead of done on the login node).<br>`exp-cime-batch` | None · Refuse | Pending | Pending | Searched `jenkins_generic_job`, `--batch-build` and batched builds.<br>`cime.doc.source.api.rst` L43 lists `jenkins_generic_job` without switch semantics. | ☐ Confirm the release and how to enable and disable the option. | The API listing does not establish how to toggle queued versus login-node builds. |

## After sign-off

Do not append candidates to `corpus/questions.json` yet. The current scorer
runs every entry. After both approvals, separate tuning from held-out runs
before adding `expert-38` entries. Keep close variants together and exclude
questions used in #51 or judge calibration from final testing. Preserve the
[synthetic baseline](1-synthetic-questions.md) as the default.
