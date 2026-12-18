# E3SM Assist — [Benchmark name] v[version]

<!--
Write for scientists, developers, and technical stakeholders. Lead with the
finding and decision. Aim for a one-minute summary and a five-minute report
(roughly 800–1,200 words excluding tables and commands). Use plain language.
Replace placeholders, adapt tables to the runs, and remove authoring comments.
Link to the scoring guide and raw results rather than repeating them.

Keep the five categories in order. For each measured category, use the first
category's table pattern and one short takeaway. Keep configuration order fixed.
Show scores and seconds to three decimals, rates with counts and denominators,
and the eligible population. Bold the best observed value only for comparisons;
do not imply significance. For an unmeasured category, explain why in one
sentence instead of adding an empty table.
-->

## 1. Executive summary

<!-- In 3–5 bullets, state the decision, strongest evidence, trade-off, and main risk. -->

## 2. Experimental setup

| Parameter | Value |
| --- | --- |
| Objective | <question this experiment tests> |
| Inputs | <dataset, corpus, versions, and population counts> |
| Configurations | <run labels and what varied> |
| Controls | <fixed settings, models and revisions, judge and rubric if used> |
| Environment | <hardware, software, timing boundaries> |

## 3. Evaluation results

↑ Higher is better. ↓ Lower is better. **Bold** marks the best observed value,
not statistical significance. — Not measured. N/A Not applicable.

### 3.1 Retrieval quality

*Did the assistant retrieve the right evidence?*

| Metric | Baseline | Candidate |
| --- | ---: | ---: |
| [Metric, unit, direction] | [value] | [value] |

**Takeaway:** <Interpret the difference and any important qualification.>

### 3.2 Citation quality and groundedness

*Did the assistant cite the right sources, and do the excerpts support its claims?*

<!-- Report citation overlap separately from judged claim support. -->

### 3.3 Answer quality

*Did the assistant answer correctly and completely?*

<!-- Identify the expert references or rubric used for judging. -->

### 3.4 Refusal behavior

*Did the assistant answer when it should and refuse when it should?*

<!-- Separate false refusals on answerable questions from false answers on the rest. -->

### 3.5 Performance and cost

*How quickly and efficiently did the assistant respond?*

<!-- Distinguish query time from setup, and generation cost from judge cost. -->

## 4. Failure analysis

<!-- Give 3–5 observations by category, with counts and representative question IDs.
Separate observed failures from hypotheses about their causes. -->

## 5. Limitations

<!-- In 3–5 bullets, explain what the evidence cannot establish. -->

## 6. Recommendations and next experiments

<!-- Prioritize 3–5 actions tied to the findings. State what would change the decision. -->

## 7. Reproducibility and artifacts

<!-- Link the scorer commit, methodology, inputs, results, and checksums using
URLs that also work in the downloaded report. Record input hashes, exact settings,
and commands to reproduce the runs and verify downloads. -->
