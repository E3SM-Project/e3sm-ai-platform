# Expert evaluation questions

The [#38 pilot](https://github.com/E3SM-Project/e3sm-ai-platform/issues/38)
tests whether E3SM Assist can answer real workflow questions from the curated
corpus. Unlike the [synthetic baseline](1-synthetic-questions.md), these
questions start with expert submissions, not corpus passages.

## Question design and collection

Experts were asked for three questions they have fielded and short answers
or grading criteria. The pilot targets 15 questions. Nine are ready for
evidence review: three on zppy troubleshooting, three on ocean analysis and
environment selection, and three on CIME testing. This small sample does not
measure user demand or represent all components.

Keep the submitted answers and caveats below separate from what the pinned
corpus supports. Submission is not sign-off. A missing written solution needs
an expert-approved rubric, not a guessed answer. IDs stay fixed across reviews.
See the [evidence and sign-off log](2-expert-questions-agent-assisted-human-review.md)
for proposed scoring decisions and next steps.

## Review candidates

### zppy

Provided by: Ryan Forsyth

1. `exp-zppy-years` — "How do I get the 'years' to line up across tasks?"
   Short answer: Tasks that consume other tasks' output need year ranges that are compatible. For example, e3sm_diags often needs climo and ts to have been generated for the years it is asked to analyze. Set years explicitly for each task and make sure each downstream range is covered by its upstream producers.
   NOTE: This is more complicated for mpas-analysis, and based on the slack thread I linked above, zppy may be too restrictive on allowed values.
2. `exp-zppy-prerequisites` — "Why won't my task run? / What do I need enabled first?"
   Short answer: Check each task's prerequisites in the docs, and enable the upstream tasks or turn off the plots that need them. The individual task pages list required parameters and dependencies for each task.
3. `exp-zppy-output` — "Where did my output go, and how do I read it?"
   Short answer: The `output` and `www` parameters control where results go. Non-visual data goes into `<output>/post`, with the scripts under `<output>/post/scripts`. Visual data goes into `<www>`, organized by task (although PR 884 seeks to change that organization). In `<output>`, you can debug with commands like `grep -in error <output_file>.o<number>` or `grep <parameter_name> *.settings`.
   NOTE: Discussion 573 also describes some debugging tips.
   Caveats: Paths and web-hosting locations of course vary by machine

### MPAS-Analysis and E3SM-Unified

Provided by: Xylar Asay-Davis

1. `exp-mpas-polar` — Ocean workflow: "How do I deal with the slowness of MPAS-Analysis (with --polar_regions) for v3.HR?" (Confluence, 2026-03-16 v3.HR notes plus comments). Never answered in writing, so it's a good test of "the docs don't say." Caveat: setup on Perlmutter compute nodes is about 4× slower than on Chrysalis (MPAS-Analysis#1163).
2. `exp-mpas-anomaly` — Ocean config: "How do I skip anomaly tasks when re-running a later period?" (MPAS-Analysis#1088). Fixed by adding the anomaly tag in MPAS-Analysis 1.14.0; failed on E3SM-Unified 1.11.0.
3. `exp-unified-build` — Environment: "Should I have E3SM-Unified loaded when I set up or build E3SM?" (e3sm-unified#110). No: Unified is for pre- and post-processing. On Perlmutter, create_test passed with 1.8.1 loaded but failed with 1.9.0. Use the system Python (module load python) for CIME.

### CIME

Provided by: Jim Foucar

1. `exp-cime-post-setup` — Do CIME testmods allow for post-setup commands?
   Yes, as of a recent PR, users can define a script shell_commands_post_setup
2. `exp-cime-bless` — Does CIME bless_test_results support component/case customization of how blesses happen?
   No, but this is a feature we want to add soon
3. `exp-cime-batch` — For E3SM's Jenkins workflow, supported by CIME’s jenkins_generic_job, can we turn off/on batched builds (builds that are submitted to a queue instead of done on the login node).
   Yes, the script now supports --batch-build

## Deferred submissions

Collect missing answers or rubrics and select three land/river questions with
the expert before review. Review only new or changed submissions in later batches.

### ELM and MOSART (no answers provided)

Provided by: Gautam Bisht

1. How do I create new datasets (ELM=surface dataset file; MOSART = parameter file) and/or initial condition for the two models, and how do I configure the model to use these new files?
2. What physics on turned on by default in v1, v2, and v3 WC campaign within ELM and MOSART, and what were the resolutions of the two models?
3. What is the difference between compsets for 1850, 20TR, 2010, and future scenario?
4. (General question) What is the list of all future scenarios that were run with v1-3 in the WC campaign?

### EAMxx (no questions provided yet)

Provided by: Luca Bertagna

TBD
